"""Validate the local v2 delivery without inference, scoring or decoding any real receipt."""
import json
from pathlib import Path
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path.cwd()))
from patramguard.archive import RunArchiver, sha256_bytes, sha256_file
from patramguard.integrity import validate_cases
from scripts.build_release import build, pack

release_id = '20261226_100410_repro_source_release'
release = Path("work") / release_id
checkout = release / "reinstalled/PatramGuard"
runs = Path("paper_artifacts/runs")
wheel = Path("work/packaging-final/patramguard-0.2.0-py3-none-any.whl")
frozen = ["20261224_105317_benchmark_all", "20261224_112314_benchmark_all", "20261224_095457_audit_audit"]


def check_archive(folder):
    meta = json.loads((folder / 'run_meta.json').read_text())
    assert meta["run_id"] == folder.name and meta["run_status"] == "complete"
    for entry in meta["output_manifest"]:
        assert sha256_file(folder / entry["path"]) == entry["sha256"], entry["path"]
    return len(meta["output_manifest"])


with RunArchiver("repro", "release_integrity", "fixture", scientific_status="exploratory_post_hoc") as run:
    run.copy_into_artifacts(Path(__file__))
    run.configure(Path("config/dev.json"), json.loads(Path("config/dev.json").read_text()))
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "config/frozen.json", "config/risk_model.json",
                    "results", "data/manifests/photos.json", "data/manifests/roles.json",
                    "data/manifests/split*", "paper_artifacts/runs"], check=True)
    stats = {"historical_output_checksums": {n: check_archive(runs / n) for n in frozen},
             "frozen_tracked_files_unchanged": True}
    print("Original archives and tracked files checked.")
    destination = Path("work") / run.run_id / "repeat"
    entries = build(destination)
    repeat = pack(destination, entries)
    expected = json.loads((runs / release_id / 'metrics.json').read_text())["zip_sha256"]
    assert sha256_file(repeat) == sha256_file(release / "PatramGuard.zip") == expected
    assert all(sha256_file(checkout / name) == digest for name,digest in entries.items())
    stats.update(release=release_id, verified_source_files=len(entries), zip_sha256=expected)
    for file in destination.rglob("*.py"):
        compile(file.read_text(), file.name, "exec")
    with zipfile.ZipFile(wheel) as z:
        assert z.testzip() is None
        wanted = {name.replace("prompts/", "patramguard/bundled_prompts/", 1):value for name,value in entries.items()
                  if name.startswith(("prompts/","patramguard/"))}
        for name, value in wanted.items():
            assert sha256_bytes(z.read(name)) == value, name
        stats.update(wheel_sha256=sha256_file(wheel), verified_wheel_members=len(wanted))
    print("Rebuilt ZIP, unpacked sources, Python syntax and wheel contents checked.")
    clean_ids = ["20261226_100431_test_offline", "20261226_100425_select_freeze_v2", "20261226_100428_smoke_smoke"]
    stats["clean_archives"] = {n:check_archive(checkout / runs / n) for n in clean_ids}
    for root, rid in ((Path("."),"20261226_100405_test_offline"), (checkout, clean_ids[0])):
        scores = json.loads((root / runs / rid / "metrics.json").read_text())["pytest"]
        assert scores["tests"] == scores["passed"] == 110
        stats[rid] = scores["passed"]
    smoke = json.loads((checkout / runs / clean_ids[2] / "metrics.json").read_text())["suites"]["smoke"]["B3"]
    assert [smoke[k] for k in ("N", "C", "W", "R", "U")] == [5,3,0,1,1]
    stats["smoke_fixture_B3"] = smoke
    for rid in clean_ids:
        for name in ("run_meta.json", "metrics.json", "command.txt", "console.log"):
            run.copy_into_artifacts(checkout / runs / rid / name, f"clean_install/{rid}/{name}")
    from evaluate import _load_suite_cases
    import os
    root = Path.cwd()
    try:
        os.chdir(checkout)
        cfg = json.loads(Path("work/public-v2.json").read_text())
        cases, summary = _load_suite_cases("roles", cfg)
        validate_cases("roles", cases, 80)
        assert len(summary["pairs"]) == 40
    finally:
        os.chdir(root)
    for c in cases:
        run.checkpoint({"case_id": c["case_id"], "pixel_hash_match": True})
    stats["regenerated_role_images_verified"] = len(cases)
    run.model_info.update(expected_cases=80, actual_cases=len(cases))
    print("All 80 regenerated role images matched. No Patram generation.")
    print(run.run_id)
    run.finalize(metrics=stats, note="Rebuilt the source ZIP, checked wheel, clean offline tests, role pixels and original archive pins.", log_milestone=True)
