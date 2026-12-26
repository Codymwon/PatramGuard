"""Prediction checkpoints are private. Gold is joined only after the predictions are sealed."""

from collections import defaultdict
import importlib.util
import json
from time import perf_counter
from patramguard.archive import sha256_json
from patramguard.integrity import put_new
from patramguard.readers.image_io import load_sanitized_image
from patramguard.risk import compute_sharpness
from patramguard.tasks import TASKS, decide
from patramguard.tasks.core import review
from patramguard.tasks.finance import ABLATIONS, translate, ADJUST, classify_label
from .reader import Live, Fixture, call
from .settings import policy_hash
from . import VERSION

COMMON = {"direct", "transcript", "agreement", "B3", "evidence", "quality", "random"}
FINANCE = {
    "guided",
    "original",
    "amount",
    *ABLATIONS,
    "B4",
    "short",
    "margin",
    "recovery",
    "constrained",
}


def policies(task, cfg, selected):
    names = selected or cfg["policies"] + (cfg["financial"] if task.financial else [])
    if (
        not names
        or set(names) - COMMON - FINANCE - {"risk"}
        or len(set(names)) != len(names)
    ):
        raise ValueError("Invalid policy selection")
    if not task.financial and set(names) & FINANCE:
        raise ValueError("Invoice policy incompatible with task")
    if task.name == "invoice_total":
        if selected and "original" in names:
            raise ValueError("No historical total policy")
        names = [p for p in names if p != "original"]
    return names


def passes(task, names):
    stages = set()
    for p in names:
        if p != "transcript":
            stages.add("A")
        if p in ("short", "margin", "constrained"):
            stages.add(p)
        elif p != "direct":
            stages.add("B")
        if p == "guided":
            stages.add("capture")
        if p in ("evidence", "recovery"):
            stages.add("margin" if task.financial else "evidence")
    return sorted(stages)


def combine(task, query, reads, policy, scope):
    a, b = reads.get("A", []), reads.get("B", [])
    if policy in ("short", "margin", "constrained"):
        return decide(task, query, a, reads[policy], "B3", scope)
    if policy == "guided":
        base = decide(task, query, a, b, "B3", scope)
        if base.answer:
            return base
        capture = reads["capture"][0]
        if capture is None:
            return review("READ_FAILURE")
        return base.model_copy(
            update={"retake": capture.issue if capture.issue != "none" else None}
        )
    if policy not in ("recovery", "evidence"):
        return decide(task, query, a, b, policy, scope)
    base = decide(task, query, a, b, "B3", scope)
    if policy == "evidence" and not base.answer:
        return base
    if policy == "recovery" and base.reason not in (
        "INCOMPLETE_EVIDENCE",
        "MISSING_ADJUSTMENT",
    ):
        return base
    other = reads["margin" if task.financial else "evidence"]
    checked = decide(task, query, a, other, "B3", scope)
    if policy == "recovery":
        # Recovery requires a complete replacement transcript containing all original
        # legible facts. Refuse any missing, changed or duplicate financial evidence.
        from collections import Counter

        def facts(read):
            return Counter((r.label, r.value_text) for r in read.rows if r.legible)

        if (
            checked.answer
            and checked.checks.get("arithmetic") == "pass"
            and b[0]
            and not b[0].summary_cut_off
            and facts(b[0]) <= facts(other[0])
        ):
            return checked
        return base
    if checked.answer == base.answer:
        return base
    return review(
        "READ_FAILURE" if checked.reason == "READ_FAILURE" else "EVIDENCE_CONFLICT"
    )


def predict(task, query, reads, names, scope, timings):
    decisions = {}
    durations = {}
    for policy in names:
        t = perf_counter()
        d = combine(task, query, reads, policy, scope)
        durations[policy] = perf_counter() - t
        decisions[policy] = d.model_dump()
    costs = {}
    for p, d in decisions.items():
        stages = passes(task, [p])
        if p == "guided" and d["answer"]:
            stages = ["A", "B"]
        if p in ("evidence", "recovery"):
            base = (
                decisions.get("B3")
                or combine(task, query, reads, "B3", scope).model_dump()
            )
            if (p == "evidence" and not base["answer"]) or (
                p == "recovery"
                and base["reason"] not in ("INCOMPLETE_EVIDENCE", "MISSING_ADJUSTMENT")
            ):
                stages = ["A", "B"]
        costs[p] = dict(
            calls=scope * len(stages),
            latency=sum(timings[k] for k in stages) + durations[p],
            verification=durations[p],
            passes=stages,
        )
    return decisions, costs


def load_checkpoint(path, seal, request_ids):
    if path is None:
        return {}
    saved = {}
    if (path / "case_traces.jsonl").exists():
        raise ValueError("Resume only interrupted predictions")
    lines = (path / "predictions.jsonl").read_bytes().splitlines(keepends=True)
    for line in lines:
        if not line.endswith(b"\n") and line is lines[-1]:
            break
        data = json.loads(line)
        checksum = data.pop("digest")
        if (
            sha256_json(data) != checksum
            or data["seal"] != seal
            or data["id"] not in request_ids
            or data["id"] in saved
        ):
            raise ValueError("Checkpoint mismatch")
        saved[data["id"]] = data
    return saved


def save_checkpoint(run, data):
    checksum = sha256_json(data)
    run.append_local_trace("predictions.jsonl", {**data, "digest": checksum})
    run.checkpoint(dict(request_id=data["id"], digest=checksum, stage="prediction"))


def batch_predictions(run, reader, task, query, pages, ids, names, parity=False):
    scope = len(pages[0])
    columns = [defaultdict(list) for _ in ids]
    diagnostics = [[] for _ in ids]
    walls = [defaultdict(float) for _ in ids]
    parity_ok = True
    for i in range(scope):
        for stage in passes(task, names):
            items = [(cid, i + 1) for cid in ids]
            images = [group[i] for group in pages]
            observations = call(run, reader, images, task, query, stage, items)
            if parity:
                for j, im in enumerate(images):
                    one = call(run, reader, [im], task, query, stage, [items[j]])[0]
                    parity_ok &= (
                        one[1] is not None
                        and one[1] == observations[j][1]
                        and (
                            run.reader == "fixture"
                            or observations[j][0]["metrics"].get("batch_size")
                            == len(ids)
                        )
                    )
            for j, (record, value, issue) in enumerate(observations):
                columns[j][stage].append(value)
                walls[j][stage] += record["wall"]
                diagnostics[j].append(
                    dict(
                        page=i + 1,
                        stage=stage,
                        issue=issue,
                        complete=value is not None and issue != "cut_off",
                    )
                )
    for j, cid in enumerate(ids):
        reads = columns[j]
        decisions, costs = predict(task, query, reads, names, scope, walls[j])
        run.accounting.stages["Verifier"].extend(
            x["verification"] for x in costs.values()
        )
        run.accounting.counts["cached_trace_reuses"] += max(
            0, sum(x["calls"] for x in costs.values()) - scope * len(reads)
        )
        adjusted = {}
        if task.financial:
            for label, seq in reads.items():
                if label in ("A", "capture") or not seq[0]:
                    continue
                try:
                    adjusted[label] = any(
                        classify_label(translate(r.label)).role in ADJUST
                        for r in seq[0].rows
                    )
                except ValueError:
                    adjusted[label] = None
        t = perf_counter()
        sharpness = min(compute_sharpness(im) for im in pages[j])
        features = {
            "image_sharpness": sharpness,
            "num_rows": sum(len(r.rows) for r in reads.get("B", []) if r),
            "has_arithmetic_support": float(
                decisions.get("B3", {}).get("checks", {}).get("arithmetic") == "pass"
            ),
        }
        elapsed = perf_counter() - t
        run.accounting.stages["Risk Scorer"].append(elapsed)
        data = dict(
            id=cid,
            decisions=decisions,
            costs=costs,
            search=diagnostics[j],
            adjusted=adjusted,
            features=features,
            feature_time=elapsed,
            parity=parity_ok,
        )
        yield data, reads


def selected_dataset(selector, name):
    if selector == "workflows":
        return name in {"forms", "passages", "documents"}
    return selector in (None, "all", name)


def evaluate(args, run, out, cfg, root, inputs, gold):
    from .reporting import score, controls

    if args.resume and args.fresh:
        raise ValueError("Choose fresh or resume")
    if args.batch_size < 1 or args.batch_size > 32:
        raise ValueError("Invalid batch size")
    if any(x["split"] == "reserved" or x["dataset"] == "study" for x in gold.values()):
        raise NotImplementedError("STUDY_DISABLED_PENDING_PILOT_REVIEW")
    inputs = [
        r
        for r in inputs
        if (not cfg.get("task") or cfg["task"] == r["task"])
        and (not cfg.get("lang") or cfg["lang"] == gold[r["id"]]["lang"])
        and selected_dataset(cfg.get("dataset"), gold[r["id"]]["dataset"])
    ]
    if not inputs:
        raise ValueError("Empty selection")
    if args.stage in ("benchmark", "reproduction", "validation"):
        required = "validation" if args.stage == "validation" else "benchmark"
        if any(gold[r["id"]]["split"] != required for r in inputs) or not (
            args.pack and args.seal
        ):
            raise NotImplementedError("REVIEWED_SEALED_SPLIT_REQUIRED")
    elif any(gold[r["id"]]["split"] != "dev" for r in inputs):
        raise ValueError("Wrong stage")
    if args.reader == "fixture" and any(
        g["kind"] != "synthetic" for g in gold.values()
    ):
        raise NotImplementedError("NO_MOCK_READS_FOR_EXTERNAL_OR_CAMERA_DATA")
    matrix = {
        t: policies(TASKS[t], cfg, args.policy)
        for t in sorted({r["task"] for r in inputs})
    }
    if any("constrained" in ps for ps in matrix.values()):
        if args.reader != "patram" or not importlib.util.find_spec("lmformatenforcer"):
            raise NotImplementedError("CONSTRAINED_DECODER_UNAVAILABLE")
        run.policies["unavailable"].pop("constrained", None)
    ranker = None
    if any("risk" in ps for ps in matrix.values()):
        from .reporting import load_risk

        ranker = load_risk(args.risk, inputs, gold, args.reader)
    seal = policy_hash(cfg, matrix, args.batch_size)
    run.policies["enabled"] = sorted({p for ps in matrix.values() for p in ps})
    manifest = json.loads((root / "manifest.json").read_text())
    fingerprint = sha256_json([seal, args.reader, inputs, manifest["files"], ranker])
    run.config_info.update(policy_hash=seal, experiment_version=VERSION)
    run.config_info["policy_versions"] = {
        p: VERSION for ps in matrix.values() for p in ps
    }
    if ranker:
        run.config_info["ranker_sha256"] = sha256_json(ranker)
    run.policies.update(matrix=matrix)
    run.model_info.update(
        expected_cases=len(inputs),
        actual_cases=0,
        batch_size=args.batch_size,
        experiment_stage=args.stage,
        resumed=bool(args.resume),
    )
    saved = load_checkpoint(args.resume, fingerprint, {q["id"] for q in inputs})
    if args.reader == "fixture":
        reader = Fixture(json.loads((root / "fixture.json").read_text())["responses"])
    else:
        reader = Live(cfg)
        run.accounting.attach(reader.reader)
    groups = defaultdict(list)
    for q in inputs:
        groups[
            q["task"], json.dumps(q["query"], sort_keys=True), len(q["pixels"])
        ].append(q)
    predictions = {}
    for (name, query, _), group in groups.items():
        task = TASKS[name]
        wanted = matrix[name]
        names = [p for p in wanted if p not in ("quality", "random", "risk")]
        if set(wanted) & {"quality", "random", "risk"}:
            names = list(dict.fromkeys(names + ["direct", "B3"]))
        pending = []
        for q in group:
            cid = q["id"]
            if cid in saved:
                save_checkpoint(run, saved[cid])
                predictions[cid] = saved[cid]
                run.accounting.counts["cached_trace_reuses"] += len(
                    saved[cid]["search"]
                )
            else:
                pending.append(q)
        for start in range(0, len(pending), args.batch_size):
            chunk = pending[start : start + args.batch_size]
            pages = [
                [
                    load_sanitized_image(root / "pixels" / (digest + ".png"))
                    for digest in q["pixels"]
                ]
                for q in chunk
            ]
            for data, _ in batch_predictions(
                run,
                reader,
                task,
                json.loads(query),
                pages,
                [q["id"] for q in chunk],
                names,
                parity=args.action == "parity",
            ):
                data["seal"] = fingerprint
                save_checkpoint(run, data)
                predictions[data["id"]] = data
                run.model_info["actual_cases"] = len(predictions)
    if len(predictions) != len(inputs):
        raise ValueError("Incomplete prediction set")
    run.model_info.update(actual_cases=len(predictions))
    if run.reader == "patram":
        run.accounting.counts["raw_model_calls"] = reader.reader.generation_attempts
    if args.action == "parity":
        if (
            args.batch_size == 1
            or not any(len(g) > 1 for g in groups.values())
            or args.resume
        ):
            raise ValueError("Need at least two batch-compatible requests")
        return dict(
            parity=all(x["parity"] for x in predictions.values()), N=len(inputs)
        )
    controls(predictions, inputs, gold, matrix, ranker)
    run.checkpoint(dict(stage="sealed", sha256=sha256_json(predictions)))
    run.accounting.counts["cached_trace_reuses"] += sum(
        pred["costs"][p]["calls"]
        for pred in predictions.values()
        for p in ("random", "quality", "risk")
        if p in pred["costs"]
    )
    private = root / "comparison.key"
    metrics, rows = score(
        run,
        inputs,
        gold,
        predictions,
        matrix,
        seal,
        out,
        private.read_bytes().hex() if private.exists() else "",
    )
    put_new(
        out / "result.json",
        dict(
            run_id=run.run_id,
            version=VERSION,
            reader=run.reader,
            seal=fingerprint,
            policy_hash=seal,
            policies=matrix,
            stage=args.stage,
            resumed=bool(args.resume),
            keys=len(rows),
        ),
    )
    return metrics
