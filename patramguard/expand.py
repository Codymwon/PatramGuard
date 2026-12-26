"""Archived entry point for opt-in development and comparison."""

import argparse
import json
import shutil
from pathlib import Path
from patramguard.archive import RunArchiver, sha256_file
from patramguard.expansion import VERSION
from patramguard.expansion.settings import DEFAULT, settings, configure
from patramguard.expansion.pack import generate, materialize, validate
from patramguard.tasks import TASKS
from patramguard.integrity import put_new

STAGES = dict(
    inspect="smoke",
    generate="splits",
    validate="test",
    run="ablation",
    compare="repro",
    report="repro",
    intake="splits",
    capture="splits",
    parity="test",
    fit="fit",
)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=STAGES)
    p.add_argument("--config", type=Path, default=DEFAULT)
    p.add_argument("--task", choices=TASKS)
    p.add_argument("--dataset", "--source", dest="dataset")
    p.add_argument("--language", "--lang", dest="lang")
    p.add_argument("--policy", action="append")
    p.add_argument("--reader", choices=["fixture", "patram"], default="fixture")
    p.add_argument("--batch-size", type=int, default=1)
    p.add_argument(
        "--stage",
        choices=["development", "validation", "benchmark", "reproduction"],
        default="development",
    )
    p.add_argument("--fresh", action="store_true")
    for name in (
        "out",
        "pack",
        "run",
        "baseline",
        "resume",
        "intake",
        "risk",
        "previous",
    ):
        p.add_argument("--" + name, type=Path)
    p.add_argument("--seal")
    return p


def load_pack(args, run, cfg):
    if args.pack:
        root = args.pack
        expected = args.seal
        if not expected:
            digest = sha256_file(root / "manifest.json")
            parent = json.loads((root / "manifest.json").read_text())["run_id"]
            if not parent.replace("_", "").isalnum():
                raise ValueError("Invalid pack archive")
            anchor = Path("paper_artifacts/runs") / parent / "artifacts/pack_seal.json"
            expected = json.loads(anchor.read_text())["sha256"]
            if digest != expected:
                raise ValueError("Manifest seal mismatch")
    else:
        root = run.local_trace_dir / "pack"
        if args.action == "intake" and cfg["dataset"] == "authored":
            from patramguard.expansion.capture import authored

            examples = authored(args.intake, run)
        elif args.action == "intake":
            from patramguard.benchmarks import intake

            examples = intake(cfg["dataset"], args.intake, run)
        elif args.action == "capture":
            from patramguard.expansion.capture import ingest

            examples = ingest(args.intake, run)
        else:
            examples = generate(cfg["dataset"], cfg.get("task"), cfg.get("lang"))
        manifest = materialize(root, examples, run)
        expected = sha256_file(root / "manifest.json")
        run.write_artifact_json(
            "pack_seal.json",
            dict(
                reader=run.reader,
                sha256=expected,
                requests=manifest["requests"],
                routes=manifest["routes"],
                shaping=manifest["shaping"],
            ),
        )
    run.model_info.update(manifest_hashes={"pack": expected})
    inputs, gold = validate(root, expected)
    manifest = json.loads((root / "manifest.json").read_text())
    run.model_info["datasets"] = manifest.get("lineage") or {
        "synthetic": {"name": "PatramGuard X1", "revision": VERSION}
    }
    run.config_info["shaping"] = manifest["shaping"]
    run.write_artifact_json(
        "validated_manifest.json",
        dict(
            reader=run.reader,
            sha256=expected,
            requests=manifest["requests"],
            files=manifest["files"],
        ),
    )
    if args.previous:
        from patramguard.expansion.pack import validate_partitions

        prior, pg = validate(args.previous)
        validate_partitions(
            [
                {**q, **g[q["id"]]}
                for rows, g in ((inputs, gold), (prior, pg))
                for q in rows
            ]
        )
    run.model_info.update(expected_cases=len(inputs), actual_cases=len(inputs))
    return root, inputs, gold


def execute(args, run, out, cfg):
    if args.action == "inspect":
        from patramguard.benchmarks import catalogue

        return dict(tasks=list(TASKS), sources=catalogue(args.dataset))
    if args.action in ("compare", "report", "fit"):
        from patramguard.expansion.reporting import postprocess

        return postprocess(args, run, out)
    root, inputs, gold = load_pack(args, run, cfg)
    if args.action in ("run", "parity"):
        from patramguard.expansion.runner import evaluate

        return evaluate(args, run, out, cfg, root, inputs, gold)
    if args.action in ("intake", "capture"):
        print("Private pack SHA-256", run.model_info["manifest_hashes"]["pack"])
    if args.action == "generate":
        if any(g["kind"] != "synthetic" for g in gold.values()):
            raise ValueError("Private pack cannot be exported")
        shutil.copytree(root, out / "pack")
    print("Pack", root)
    return dict(
        requests=len(inputs),
        **{
            k: v
            for k, v in json.loads((root / "manifest.json").read_text()).items()
            if k in ("routes", "shaping")
        },
    )


def main(argv=None):
    args = parser().parse_args(argv)
    stage = STAGES[args.action]
    if args.action == "run" and args.stage in ("benchmark", "reproduction"):
        stage = "benchmark" if args.stage == "benchmark" else "repro"
    if (
        args.action in ("compare", "report", "fit")
        and args.run
        and (args.run / "result.json").is_file()
    ):
        try:
            if json.loads((args.run / "result.json").read_text())["reader"] == "patram":
                args.reader = "patram"
        except (OSError, ValueError, KeyError, TypeError):
            # Let read_run reject the broken export inside the archive context.
            pass
    run = RunArchiver(stage=stage, tag="expand_" + args.action, reader=args.reader)
    try:
        with run:
            cfg = settings(args.config)
            for key in ("dataset", "task", "lang"):
                if getattr(args, key):
                    cfg[key] = getattr(args, key)
            configure(run, args.config, cfg)
            print(run.run_id, args.reader, flush=True)
            out = args.out or Path("results/expansion") / VERSION / run.run_id
            out.mkdir(exist_ok=False, parents=True)
            try:
                if args.action in ("intake", "capture") and args.pack:
                    raise ValueError("Intake requires a review descriptor, not a pack")
                metrics = execute(args, run, out, cfg)
            except NotImplementedError as e:
                for file in out.iterdir():
                    if file.is_file():
                        run.copy_into_artifacts(file, "export/" + file.name)
                print("Unavailable", str(e))
                run.finalize(
                    exit_code=3,
                    run_status="unavailable",
                    metrics={"unavailable": str(e)},
                    log_milestone=True,
                    note="Expansion gate unavailable",
                )
                return 3
            metrics["reader"] = args.reader
            put_new(out / "summary.json", metrics)
            for f in out.iterdir():
                if f.is_file():
                    run.copy_into_artifacts(f, "export/" + f.name)
            print("Output", out)
            if args.action in ("inspect", "generate", "validate", "compare"):
                print(json.dumps(metrics, ensure_ascii=False)[:8000])
            code = (
                1
                if metrics.get("exact_reproduction") is False
                or metrics.get("parity") is False
                else 0
            )
            run.finalize(
                metrics=metrics,
                exit_code=code,
                run_status="failed" if code else "complete",
                note="Research expansion "
                + VERSION
                + " "
                + args.action
                + " / "
                + args.reader,
                log_milestone=True,
                inspect_torch=args.reader == "patram",
            )
            return code
    except Exception as exc:
        print("Stopped:", type(exc).__name__, "See private diagnostic for", run.run_id)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
