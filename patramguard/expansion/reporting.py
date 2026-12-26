"""Scorer-only joins and public allowlisted exports for X1."""

from collections import defaultdict, Counter
import json
import csv
from pathlib import Path
import numpy as np
from patramguard.archive import sha256_json, sha256_file, save_dual_figure
from patramguard.audit import exact_mcnemar
from patramguard.integrity import put_new
from patramguard.metrics import compute_counts_and_rates
from patramguard.telemetry import summarize
from patramguard.tasks import TASKS
from patramguard.tasks.core import Result, review
from .pack import opaque
from . import SEED, VERSION

GROUP = ["dataset", "kind", "task", "lang", "split", "policy"]


def group(rows, keys):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in keys)].append(r)
    return groups


def controls(predictions, inputs, gold, matrix, ranker):
    """No reference answers. Match counts within each source, task, language and capture cohort."""
    cohorts = defaultdict(list)
    for q in inputs:
        g = gold[q["id"]]
        cohorts[
            q["task"],
            g["dataset"],
            g["lang"],
            g["condition"] if g["kind"] == "photo" else "",
        ].append(predictions[q["id"]])
    for (task, _, _, _), cases in cohorts.items():
        for policy in set(matrix[task]) & {"random", "quality", "risk"}:
            source = "B3" if policy == "risk" else "direct"
            eligible = [r for r in cases if r["decisions"][source]["answer"]]
            k = sum(bool(r["decisions"]["B3"]["answer"]) for r in cases)
            if policy == "risk":
                retain = {
                    r["id"]
                    for r in eligible
                    if risk_score(ranker, r["features"]) <= ranker["threshold"]
                }
            else:

                def order(r):
                    return (
                        0 if policy == "random" else -r["features"]["image_sharpness"],
                        opaque(SEED, r["id"]),
                    )

                retain = {r["id"] for r in sorted(eligible, key=order)[:k]}
            for r in cases:
                base = r["decisions"][source]
                r["decisions"][policy] = (
                    base
                    if not base["answer"] or r["id"] in retain
                    else review("WITHHELD_" + policy.upper()).model_dump()
                )
                r["costs"][policy] = {**r["costs"][source]}
                if policy != "random":
                    r["costs"][policy]["latency"] += r["feature_time"]
                r["costs"][policy]["matched"] = policy != "risk" and len(retain) == k


def counts(rows, numeric=False):
    nanswer = sum(r["expected"] == "accept" for r in rows)
    accepted = [r for r in rows if r["status"] == "accept"]
    c = sum(r["numeric"] if numeric else r["correct"] for r in accepted)
    metrics = compute_counts_and_rates(
        c,
        len(accepted) - c,
        sum(r["status"] == "review" for r in rows),
        sum(r["status"] == "abstain" for r in rows),
        technical_failures=sum(r["technical"] for r in rows),
    )
    assert metrics["N"] == len(rows)
    eligible = sum(r["expected"] == "accept" for r in accepted)
    return dict(
        **metrics,
        answerable=nanswer,
        answerable_accepted=eligible,
        answerable_coverage=eligible / nanswer if nanswer else None,
        correct_per_answerable=c / nanswer if nanswer else None,
        route_correct=sum(
            r["status"] == r["expected"] and not r["technical"] for r in rows
        ),
        families=len({r["family"] for r in rows}),
    )


def paired(left, right):
    lhs = {r["id"]: r for r in left}
    rhs = {r["id"]: r for r in right}
    if lhs.keys() != rhs.keys() or len(lhs) != len(left) or len(rhs) != len(right):
        raise ValueError("Invalid paired population")
    clusters = defaultdict(list)
    for k, item in lhs.items():
        clusters[item["family"]].append((item, rhs[k]))
    b = c = lost = blocked = added = 0
    vectors = []
    for pairs in clusters.values():
        w1 = any(x["wrong"] for x, y in pairs)
        w2 = any(y["wrong"] for x, y in pairs)
        b += w1 and not w2
        c += w2 and not w1
        lost += sum(x["correct"] and not y["correct"] for x, y in pairs)
        blocked += sum(x["wrong"] and not y["wrong"] for x, y in pairs)
        added += sum(y["wrong"] and not x["wrong"] for x, y in pairs)
        vectors.append(
            [
                len(pairs),
                *[
                    sum(int(y[k]) - int(x[k]) for x, y in pairs)
                    for k in ("wrong", "correct", "approved")
                ],
            ]
        )
    arr = np.array(vectors)
    draws = np.random.default_rng(SEED).integers(0, len(arr), (2000, len(arr)))
    sums = arr[draws].sum(axis=1)
    ci = np.percentile(sums[:, 1:] / sums[:, :1], [2.5, 97.5], axis=0)
    return dict(
        families=len(arr),
        N=len(left),
        mcnemar_any_wrong=exact_mcnemar(b, c),
        seed=SEED,
        repetitions=2000,
        bootstrap_95=dict(
            zip(("wrong_per_request", "yield", "coverage"), ci.T.tolist())
        ),
        correct_lost=lost,
        wrong_blocked=blocked,
        wrong_added=added,
        added_reviews=sum(
            (y["status"] == "review") - (x["status"] == "review")
            for x, y in zip(
                (lhs[k] for k in sorted(lhs)), (rhs[k] for k in sorted(lhs))
            )
        ),
    )


def financial_pairs(rows):
    result = []
    items = [r for r in rows if r["dataset"] == "financial"]
    for (family, policy), pair in group(items, ["family", "policy"]).items():
        if len(pair) != 2:
            continue
        a, b = pair
        result.append(
            dict(
                reader=a["reader"],
                family=family,
                policy=policy,
                condition=a["condition"],
                both_correct=a["correct"] and b["correct"],
                same_amount_both=a["approved"] and a["value_hash"] == b["value_hash"],
                any_wrong_approval=a["wrong"] or b["wrong"],
                withheld=not (a["approved"] and b["approved"]),
            )
        )
    return result


def diagnostics(rows):
    transitions = []
    for key, items in group(rows, ["dataset", "task", "policy", "family"]).items():
        for left in items:
            for right in items:
                if left == right:
                    continue
                pair = None
                if left["lang"] == right["lang"]:
                    if (left["condition"], right["condition"]) in [
                        ("intact", "swap"),
                        ("single", "moved"),
                        ("A1", "A2"),
                        ("supported", "removed"),
                        ("difficult", "guided"),
                    ]:
                        pair = left["condition"] + "-" + right["condition"]
                    if (
                        left["kind"] == "photo"
                        and left["condition"] == "clear"
                        and right["condition"] != "clear"
                    ):
                        pair = "clear-" + right["condition"]
                elif left["lang"] == "en" and right["condition"] == left["condition"]:
                    pair = "en-" + right["lang"]
                if pair:
                    transitions.append(
                        dict(zip(("dataset", "task", "policy", "family"), key))
                        | dict(
                            reader=left["reader"],
                            pair=pair,
                            lang=right["lang"],
                            condition=left["condition"],
                            both_correct=left["correct"] and right["correct"],
                            same_amount_both=left["approved"]
                            and left["value_hash"] == right["value_hash"],
                            any_wrong_approval=left["wrong"] or right["wrong"],
                            withheld=not (left["approved"] and right["approved"]),
                            correct_to_wrong=left["correct"] and right["wrong"],
                            wrong_to_correct=left["wrong"] and right["correct"],
                            retake_requested=left["retake"] is not None,
                            rescued=bool(left["retake"]) and right["correct"],
                            new_unsafe=bool(left["retake"]) and right["wrong"],
                        )
                    )
    return transitions


def write_rows(path, items):
    if not items:
        return
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(items[0]))
        writer.writeheader()
        writer.writerows(
            {k: ("N/A" if v is None else v) for k, v in row.items()} for row in items
        )


def taxonomy(task, decision, gold, correct, numeric):
    if decision.answer and not correct:
        if gold["route"] != "accept":
            return (
                "unsupported_payment"
                if task.startswith("invoice")
                else "unsupported_accept"
            )
        if not numeric:
            return "wrong_amount" if task.startswith("invoice") else "wrong_value"
        return "wrong_role_unit_or_source"
    if decision.status != gold["route"]:
        return "false_" + decision.status
    if decision.reason == "READ_FAILURE":
        return "technical_review"
    return "ok"


def score(run, inputs, gold, predictions, matrix, seal, out, private_key=""):
    rows = []
    for q in inputs:
        cid = q["id"]
        task = TASKS[q["task"]]
        g = gold[cid]
        pred = predictions[cid]
        run.append_local_trace(
            "case_traces.jsonl",
            dict(reader=run.reader, id=cid, reference=g, prediction=pred),
        )
        for p in matrix[task.name]:
            d = Result.model_validate(pred["decisions"][p])
            cost = pred["costs"][p]
            correct = task.score(d, g)
            approved = bool(d.answer)
            numeric = bool(
                approved and g["answer"] and d.answer.value == g["answer"]["value"]
            )
            category = taxonomy(task.name, d, g, correct, numeric)
            extra = g["extra"]
            key = extra.get("key")
            differs = bool(key and g["answer"] and key != g["answer"]["value"])
            substitute = bool(differs and approved and d.answer.value == key)
            adjusted = extra.get("adjusted")
            stage = next(
                (
                    s
                    for s in ("margin", "short", "constrained", "B")
                    if s in cost["passes"] and s in pred["adjusted"]
                ),
                None,
            )
            detected = pred["adjusted"].get(stage)
            record = dict(
                answer_digest=sha256_json([private_key, cid, d.model_dump()["answer"]]),
                reader=run.reader,
                id=cid,
                task=task.name,
                policy=p,
                policy_hash=seal,
                dataset=g["dataset"],
                kind=g["kind"],
                lang=g["lang"],
                layout=g["layout"],
                family=opaque(g["family"]),
                condition=g["condition"],
                target_script_required=extra.get("native_required"),
                split=g["split"],
                status=d.status,
                reason=d.reason,
                expected=g["route"],
                approved=approved,
                correct=correct,
                wrong=approved and not correct,
                numeric=numeric,
                category=category,
                secondary_reasons=sorted(
                    {
                        s["issue"]
                        for s in pred["search"]
                        if s["stage"] in cost["passes"] and s["issue"] != "ok"
                    }
                ),
                technical=d.reason in ("READ_FAILURE", "TECHNICAL_FAILURE"),
                retake=d.retake,
                checks=d.checks,
                search=[s for s in pred["search"] if s["stage"] in cost["passes"]],
                calls=cost["calls"],
                latency=cost["latency"],
                matched=cost.get("matched"),
                value_hash=sha256_json([private_key, g["family"], d.answer.value])
                if approved
                else None,
                differs=differs,
                key_substitution=substitute,
                missed_payment=adjusted is True and detected is False,
                false_deduction=adjusted is False and detected is True,
                features=pred["features"],
                shared_error=False,
            )
            if g["kind"] == "synthetic" and approved:
                record["value_hash"] = sha256_json(d.answer.value)
            if task.name == "passage_span" and g["answer"]:
                from patramguard.benchmarks.native import span_scores

                record["span"] = span_scores(
                    d.answer.value if approved else "", [g["answer"]["value"]]
                )
            if task.name == "ocr_block":
                from patramguard.benchmarks import ocr_scores

                record["ocr"] = ocr_scores(
                    g["answer"]["value"],
                    d.answer.value if approved else "",
                    extra.get("numbers", []),
                )
            if "direct" in pred["decisions"] and "transcript" in pred["decisions"]:
                a = pred["decisions"]["direct"]["answer"]
                b = pred["decisions"]["transcript"]["answer"]
                record["shared_error"] = bool(a and a == b and a != g["answer"])
            rows.append(record)
    if len(rows) != sum(len(matrix[q["task"]]) for q in inputs):
        raise ValueError("Incomplete matrix")
    with (out / "decisions.jsonl").open("x") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    failures = [
        r for r in rows if r["category"] != "ok" or r["shared_error"] or r["technical"]
    ]
    write_rows(
        out / "failures.csv",
        [
            {
                k: r[k]
                for k in (
                    "reader",
                    "id",
                    "policy",
                    "task",
                    "status",
                    "expected",
                    "reason",
                    "category",
                    "secondary_reasons",
                    "shared_error",
                    "checks",
                    "technical",
                )
            }
            for r in failures
        ],
    )
    transitions = diagnostics(rows)
    write_rows(out / "transitions.csv", transitions)
    metrics = dict(
        requests=len(inputs),
        decision_rows=len(rows),
        policy_hash=seal,
        disclaimer="Descriptive bounds only. Dependent views. McNemar uses any error per family.",
        review_time_sec=None,
        groups=[],
        paired=[],
        transitions=[],
        unavailable=run.policies["unavailable"],
    )
    slices = []
    for key, items in group(rows, GROUP).items():
        head = dict(zip(GROUP, key), reader=run.reader)
        summary = dict(
            **head,
            **counts(items),
            latency_sec=summarize([r["latency"] for r in items]),
            standalone_logical_calls=sum(r["calls"] for r in items),
            error_types=dict(Counter(r["category"] for r in items)),
            key_substitution=sum(r["key_substitution"] for r in items),
            wrong_marks=sum(r["differs"] for r in items),
            substitution_rate=(
                sum(r["key_substitution"] for r in items)
                / sum(r["differs"] for r in items)
            )
            if any(r["differs"] for r in items)
            else None,
            pass_diagnostics=dict(
                Counter(
                    s["stage"] + "." + s["issue"] for r in items for s in r["search"]
                )
            ),
            false_deductions=sum(r["false_deduction"] for r in items),
            missed_payments=sum(r["missed_payment"] for r in items),
            retake_requests=sum(bool(r["retake"]) for r in items),
            shared_errors=sum(r["shared_error"] for r in items),
            standalone_calls_per_request=sum(r["calls"] for r in items) / len(items),
            throughput_rps=len(items) / max(1e-12, sum(r["latency"] for r in items)),
            matched_control=all(r["matched"] for r in items)
            if head["policy"] in ("random", "quality")
            else None,
            policy_hash=seal,
        )
        if head["task"].startswith("invoice"):
            summary["amount_only"] = counts(items, True)
        if head["task"] == "passage_span":
            spans = [r["span"] for r in items if "span" in r]
            summary["supported_spans"] = {
                "N": len(spans),
                "exact": sum(s["exact"] for s in spans),
                "mean_token_f1": sum(s["token_f1"] for s in spans) / len(spans)
                if spans
                else None,
            }
        if head["task"] == "ocr_block":
            summary["ocr"] = {
                k: sum(r["ocr"][k] for r in items) for k in items[0]["ocr"]
            }
            for k in ("cer", "wer"):
                summary["ocr"][k] /= len(items)
        metrics["groups"].append(summary)
        dims = ["condition", "layout", "expected", "family"]
        if head["dataset"] == "bilingual":
            dims.append("target_script_required")
        for dimension in dims:
            for (label,), chunk in group(items, [dimension]).items():
                slices.append(
                    dict(
                        **head,
                        policy_hash=seal,
                        dimension=dimension,
                        label=label,
                        **counts(chunk),
                    )
                )
    write_rows(out / "slices.csv", slices)
    write_rows(
        out / "invoice_numeric.csv",
        [
            dict(**{k: m[k] for k in GROUP}, reader=run.reader, **m["amount_only"])
            for m in metrics["groups"]
            if "amount_only" in m
        ],
    )
    write_rows(out / "invoice_pairs.csv", financial_pairs(rows))
    for key, items in group(rows, GROUP[:-1]).items():
        ps = group(items, ["policy"])
        for base in ("direct", "B3"):
            if (base,) not in ps:
                continue
            for (p,), chunk in ps.items():
                if p == base:
                    continue
                metrics["paired"].append(
                    dict(
                        zip(GROUP[:-1], key),
                        base=base,
                        policy=p,
                        **paired(ps[base,], chunk),
                    )
                )
    names = ["dataset", "task", "lang", "policy", "pair"]
    for key, items in group(transitions, names).items():
        metrics["transitions"].append(
            dict(
                zip(names, key),
                N=len(items),
                **{
                    k: sum(x[k] for x in items)
                    for k, v in items[0].items()
                    if isinstance(v, bool)
                },
            )
        )
    write_rows(
        out / "policy_delta.csv",
        [
            dict(
                **{k: v for k, v in row.items() if not isinstance(v, dict)},
                **row["mcnemar_any_wrong"],
                reader=run.reader,
            )
            for row in metrics["paired"]
        ],
    )
    write_rows(
        out / "totals.csv",
        [
            {k: v for k, v in m.items() if not isinstance(v, dict)}
            for m in metrics["groups"]
        ],
    )
    return metrics, rows


def read_run(folder):
    result = json.loads((folder / "result.json").read_text())
    ident = result["run_id"]
    if not ident.replace("_", "").isalnum():
        raise ValueError("Invalid run identifier")
    meta = json.loads(
        (Path("paper_artifacts/runs") / ident / "run_meta.json").read_text()
    )
    if (
        meta["run_status"] != "complete"
        or meta["reader"] != result["reader"]
        or result["version"] != VERSION
    ):
        raise ValueError("Not a completed expansion archive")
    hashes = {
        Path(f["path"]).name: f["sha256"]
        for f in meta["output_manifest"]
        if f["path"].startswith("artifacts/export/")
    }
    for name in ("result.json", "decisions.jsonl", "summary.json"):
        if hashes[name] != sha256_file(folder / name):
            raise ValueError("Modified export")
    rows = [
        json.loads(line)
        for line in (folder / "decisions.jsonl").read_text().splitlines()
    ]
    if result["keys"] != len(rows) or len(
        {(r["id"], r["policy"]) for r in rows}
    ) != len(rows):
        raise ValueError("Duplicate or incomplete result")
    return result, rows, meta


def compare(folder, baseline):
    a, x, ma = read_run(folder)
    b, y, mb = read_run(baseline)
    if (
        a["run_id"] == b["run_id"]
        or a["resumed"]
        or b["resumed"]
        or a["seal"] != b["seal"]
    ):
        raise ValueError("Require independent, identical design")

    def outcomes(rows):
        return {
            (r["id"], r["policy"]): [
                r[k]
                for k in (
                    "status",
                    "value_hash",
                    "reason",
                    "checks",
                    "correct",
                    "answer_digest",
                )
            ]
            for r in rows
        }

    first, second = outcomes(x), outcomes(y)
    if first.keys() != second.keys():
        raise ValueError("Mismatched keys")
    diff = [k for k in first if first[k] != second[k]]
    return dict(
        keys=len(x),
        different=diff,
        exact_reproduction=not diff,
        cross_hardware=ma["hardware"].get("gpu_name") != mb["hardware"].get("gpu_name"),
        runs=[a["run_id"], b["run_id"]],
    )


def report(folder, out):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    from matplotlib.ticker import PercentFormatter

    design, _, _ = read_run(folder)
    groups = json.loads((folder / "summary.json").read_text())["groups"]
    cols = [
        "policy",
        "N",
        "C",
        "W",
        "A",
        "R",
        "U",
        "accepted_accuracy",
        "coverage",
        "answerable_coverage",
        "upper_error_95",
    ]
    head = [
        "reader",
        "dataset",
        "task",
        "lang",
        *cols,
        "accepted_error",
        "review_share",
        "abstention_share",
        "correct_yield",
        "technical_failures",
    ]

    def latex(v):
        if v is None:
            return "N/A"
        if isinstance(v, float):
            return f"{v:.4f}"
        return str(v).replace("_", r"\_")

    # A small tabular per cohort can be included in a paper independently.
    with (out / "summary.tex").open("x") as tex:
        tex.write(
            "% Acc = C/A, Cov = A/N, Ans = answerable coverage, Upper = descriptive 95 percent bound\n"
        )
        for key, subset in group(groups, ["reader", "dataset", "task", "lang"]).items():
            tex.write(
                r"\par\medskip\noindent\textbf{"
                + " / ".join(map(latex, key))
                + "}\\par\n"
            )
            tex.write(
                r"{\scriptsize\setlength{\tabcolsep}{3pt}\begin{tabular}{lrrrrrrrrrr}"
                + "\n"
            )
            tex.write(
                r"Policy & N & C & W & A & R & U & Acc & Cov & Ans & Upper \\ \hline"
                + "\n"
            )
            for row in subset:
                tex.write(" & ".join(latex(row[k]) for k in cols) + r" \\" + "\n")
            tex.write(r"\end{tabular}}" + "\n")
    palette = {
        "C": ("#007769", "Correct approval"),
        "W": ("#b53344", "Unsafe approval"),
        "R": ("#e5ad4d", "Review"),
        "U": ("#c9d4df", "Abstention"),
    }
    for (task,), items in group(groups, ["task"]).items():
        cohorts = group(items, ["dataset", "lang"])
        height = sum(1.1 + len(sub) * 0.20 for sub in cohorts.values()) + 1.2
        fig, axes = plt.subplots(
            len(cohorts),
            2,
            figsize=(10, height),
            squeeze=False,
            width_ratios=[3, 2],
            layout="constrained",
        )
        data = []
        for (ax, bx), ((ds, lang), subset) in zip(axes, cohorts.items()):
            y = np.arange(len(subset))
            ax.set_title(
                f"{ds}   /   {lang}     ·     {subset[0]['N']} requests",
                loc="left",
                fontsize=10,
            )
            bx.set_title("Accepted error   ·   W / A", loc="left", fontsize=10)
            for axis in (ax, bx):
                axis.set(xlim=(0, 1), ylim=(len(subset) - 0.45, -0.55))
                axis.set_xticks(np.arange(0, 1.01, 0.25))
                axis.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
                axis.set_axisbelow(True)
                axis.tick_params(length=0, labelsize=8, pad=4)
                axis.grid(axis="x", alpha=0.27)
                axis.spines[:].set_visible(False)
            ax.set_yticks(y, [m["policy"] for m in subset])
            left = np.zeros(len(y))
            for k, (color, _) in palette.items():
                width = np.array([m[k] / m["N"] for m in subset])
                ax.barh(y, width, left=left, height=0.68, color=color)
                left += width
            bx.set_yticks([])
            for j, m in enumerate(subset):
                data.append({k: "N/A" if m[k] is None else m[k] for k in head})
                if m["A"]:
                    bx.plot([0, m["accepted_error"]], [j, j], color="#ce8a94", lw=1.5)
                    bx.scatter(
                        m["accepted_error"],
                        j,
                        s=19,
                        color="#ab273a" if m["W"] else "#007769",
                        clip_on=False,
                    )
                bx.text(
                    1.05,
                    j,
                    f"{m['W']} / {m['A']}" if m["A"] else "N/A",
                    va="center",
                    fontsize=8,
                )
        fig.suptitle(
            task.replace("_", " ").title().replace("Dob", "DOB").replace("Qa", "QA")
            + "    /    "
            + design["reader"]
            + "    ·    descriptive only",
            fontweight="bold",
        )
        fig.legend(
            handles=[Patch(color=c, label=label) for c, label in palette.values()],
            loc="outside lower center",
            ncol=4,
            fontsize=9,
            frameon=False,
        )
        save_dual_figure(fig, out / task, data)
        plt.close(fig)
    return dict(source=design["run_id"], groups=len(groups))


def risk_score(model, features):
    from scipy.special import expit

    z = (np.array([features[k] for k in model["columns"]]) - model["mean"]) / model[
        "scale"
    ]
    return float(expit(z @ model["coef"] + model["intercept"]))


def fit(folder, validation, out, run_id):
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    design, rows, _ = read_run(folder)
    base = [r for r in rows if r["policy"] == "B3" and r["approved"]]
    if (
        design["reader"] != "patram"
        or design["stage"] != "development"
        or any(r["split"] != "dev" for r in rows)
    ):
        raise NotImplementedError("FIT_REQUIRES_PATRAM_DEVELOPMENT")
    if (
        len({(r["task"], r["lang"]) for r in rows}) != 1
        or min(Counter(r["wrong"] for r in base).get(x, 0) for x in (True, False)) < 30
    ):
        raise NotImplementedError("NEED_ONE_TASK_LANGUAGE_AND_30_PER_CLASS")
    val, other, _ = read_run(validation)
    if (
        val["reader"] != "patram"
        or val["stage"] != "validation"
        or val["policy_hash"] != design["policy_hash"]
    ):
        raise ValueError("Bad validation data")
    if any(r["kind"] in ("native_subset", "derived") for r in rows + other):
        raise ValueError("Provider evaluation data cannot enter fitting or selection")
    if {(r["task"], r["lang"]) for r in other} != {
        (r["task"], r["lang"]) for r in rows
    }:
        raise ValueError("Validation scope mismatch")
    for key in ("family", "layout"):
        if {r[key] for r in rows} & {r[key] for r in other}:
            raise ValueError("Leakage")
    cols = sorted(base[0]["features"])
    x = np.array([[r["features"][k] for k in cols] for r in base])
    scaler = StandardScaler().fit(x)
    lr = LogisticRegression(random_state=SEED).fit(
        scaler.transform(x), [r["wrong"] for r in base]
    )
    model = dict(
        columns=cols,
        mean=scaler.mean_.tolist(),
        scale=scaler.scale_.tolist(),
        coef=lr.coef_[0].tolist(),
        intercept=float(lr.intercept_[0]),
        task=base[0]["task"],
        lang=base[0]["lang"],
        reader="patram",
        families=sorted({r["family"] for r in rows + other}),
        layouts=sorted({r["layout"] for r in rows + other}),
        sources=[design["seal"], val["seal"]],
    )
    v = [r for r in other if r["policy"] == "B3"]
    scored = [(risk_score(model, r["features"]), r) for r in v if r["approved"]]
    curve = []
    for t in [-1.0, *sorted({s for s, _ in scored})]:
        kept = [r for s, r in scored if s <= t]
        w = sum(r["wrong"] for r in kept)
        curve.append(
            dict(
                reader="patram",
                threshold=t,
                **compute_counts_and_rates(
                    len(kept) - w,
                    w,
                    sum(r["status"] == "review" for r in v) + len(scored) - len(kept),
                    sum(r["status"] == "abstain" for r in v),
                ),
            )
        )
    write_rows(out / "risk_curve.csv", curve)
    choices = [
        p
        for p in curve
        if p["A"]
        and p["accepted_error"] <= 0.01
        and p["coverage"] >= len(scored) / len(v) - 0.05
    ]
    if not choices:
        raise NotImplementedError("NO_QUALIFYING_THRESHOLD")
    model.update(threshold=choices[-1]["threshold"])
    put_new(
        out / "ranker.json",
        dict(reader="patram", run_id=run_id, model=model, digest=sha256_json(model)),
    )
    return dict(available=True, threshold=model["threshold"])


def load_risk(path, inputs, gold, reader):
    if not path or reader != "patram":
        raise NotImplementedError("NO_QUALIFIED_RANKER")
    data = json.loads(path.read_text())
    model = data["model"]
    archive_id = data.get("run_id", "")
    if not archive_id.replace("_", "").isalnum():
        raise ValueError("Missing fit provenance")
    meta = json.loads(
        (Path("paper_artifacts/runs") / archive_id / "run_meta.json").read_text()
    )
    if (
        meta["stage"] != "fit"
        or meta["reader"] != "patram"
        or meta["run_status"] != "complete"
        or not any(
            f["path"] == "artifacts/export/ranker.json"
            and f["sha256"] == sha256_file(path)
            for f in meta["output_manifest"]
        )
    ):
        raise ValueError("Unverified fit")
    if sha256_json(model) != data["digest"]:
        raise ValueError("Ranker hash")
    for q in inputs:
        g = gold[q["id"]]
        if (
            opaque(g["family"]) in model["families"]
            or g["layout"] in model["layouts"]
            or (q["task"], g["lang"]) != (model["task"], model["lang"])
        ):
            raise ValueError("Incompatible ranker")
    return model


def postprocess(args, run, out):
    if not args.run:
        raise ValueError("Provide --run")
    if args.action == "report":
        return report(args.run, out)
    if args.action == "fit":
        return fit(args.run, args.baseline, out, run.run_id)
    if not args.baseline:
        read_run(args.run)
        return json.loads((args.run / "summary.json").read_text())
    return compare(args.run, args.baseline)
