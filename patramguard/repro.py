"""Compare two complete, immutable, checksummed evaluator exports."""
import argparse
import json
from pathlib import Path

from patramguard.archive import RunArchiver, sha256_file, sha256_json
from patramguard.integrity import COUNTS, check_keys


def read_export(directory):
    manifest = json.loads((directory / "run_manifest.json").read_text())
    run_id = manifest["run_id"]
    if Path(run_id).name != run_id or run_id in ("", ".", ".."):
        raise ValueError("Invalid run identifier")
    run = Path("paper_artifacts/runs") / run_id
    meta = json.loads((run / "run_meta.json").read_text())
    if (meta["run_id"] != run_id or meta["reader"] != "patram" or meta["stage"] != "benchmark"
            or meta["exit_code"] != 0 or meta["run_status"] != "complete" or manifest["reader"] != "patram"):
        raise ValueError("Only successful Patram benchmarks can be compared")
    pins = {r["path"]: r["sha256"] for r in meta["output_manifest"]}
    for name in ("run_manifest.json", "decisions.jsonl"):
        if sha256_file(directory / name) != pins.get("artifacts/" + name):
            raise ValueError("Export is incomplete or modified")
    records = [json.loads(line) for line in (directory / "decisions.jsonl").read_text().splitlines()]
    suites = manifest["target_suites"]
    if manifest["suite"] not in ("public", "all") or suites != list(COUNTS) + (
            ["photos"] if manifest["suite"] == "all" else []):
        raise ValueError("Only full public or all exports may be compared")
    expected = set()
    for suite in suites:
        ids = {d["case_id"] for d in records if d["suite"] == suite}
        expected_n = COUNTS[suite] if suite in COUNTS else manifest["expected_counts"].get(suite)
        if not expected_n or len(ids) != expected_n or not manifest["policies"][suite]:
            raise ValueError("Incomplete suite")
        expected.update((suite, cid, pol) for cid in ids for pol in manifest["policies"][suite])
    mapped = check_keys(records, expected)
    if (len(mapped) != manifest["decision_count"] or sha256_json(sorted(expected)) != manifest["keys_sha256"]
            or sha256_file(directory / "decisions.jsonl") != manifest["decisions_sha256"]):
        raise ValueError("Invalid export digest")
    return manifest, mapped, meta["hardware"]["gpu_name"]


def compare_exports(first: Path, second: Path):
    a, left, hardware_a = read_export(first)
    b, right, hardware_b = read_export(second)
    if a["run_id"] == b["run_id"]:
        raise ValueError("A run cannot reproduce itself")
    if left.keys() != right.keys() or any(a[k] != b[k] for k in (
            "suite", "config_sha256", "batch_size", "policy_hash", "suite_metas", "policies")):
        raise ValueError("Configurations, source pixels or decision keys differ")
    diffs = [key for key in sorted(left) if left[key] != right[key]]
    return {"source_runs": [a["run_id"], b["run_id"]], "total_pairs": len(left),
            "n_differences": len(diffs), "different_keys": diffs, "exact_reproduction": not diffs,
            "cross_hardware": hardware_a != hardware_b, "gpu_names": [hardware_a, hardware_b]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args(argv)
    with RunArchiver(stage="repro", tag="compare", reader="patram",
                     scientific_status="exploratory_post_hoc") as run:
        result = compare_exports(args.first, args.second)
        rc = int(not result["exact_reproduction"])
        print(json.dumps(result, indent=2))
        run.write_artifact_json("comparison.json", result)
        run.finalize(exit_code=rc, run_status="failed" if rc else "complete", metrics=result,
                     note="Checked two saved v2 exports. No new inference.", log_milestone=True)
        return rc


if __name__ == "__main__":
    raise SystemExit(main())
