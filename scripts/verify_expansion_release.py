# ruff: noqa: E402
"""Clean-room offline rebuild from an allowlisted source ZIP with archived tests."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from patramguard.archive import RunArchiver, sha256_file
from patramguard.expansion.settings import configure, settings, DEFAULT


def verify(archive, baseline=None):
    with RunArchiver(stage="repro", tag="expansion_install", reader="fixture") as run:
        configure(run, DEFAULT, settings())
        with TemporaryDirectory(dir=run.local_trace_dir) as tmp:
            with zipfile.ZipFile(archive) as bundle:
                if len(bundle.namelist()) != len(set(bundle.namelist())):
                    raise ValueError("Duplicate ZIP members")
                if any(
                    not p.startswith("PatramGuard/") or ".." in Path(p).parts
                    for p in bundle.namelist()
                ):
                    raise ValueError("Invalid member")
                bundle.extractall(tmp)
            src = Path(tmp) / "PatramGuard"
            entries = json.loads((src / "SOURCE_SHA256.json").read_text())
            observed = {
                str(p.relative_to(src)): sha256_file(p)
                for p in src.rglob("*")
                if p.is_file() and p.name != "SOURCE_SHA256.json"
            }
            if entries != observed:
                raise ValueError("Bad release digest")
            env = {
                **os.environ,
                "UV_CACHE_DIR": str(ROOT / ".uv-cache"),
                "UV_OFFLINE": "1",
                "MPLCONFIGDIR": str(Path(tmp) / "mpl"),
                "UV_NO_PROGRESS": "1",
            }
            for key in (
                "PYTHONPATH",
                "VIRTUAL_ENV",
                "HF_TOKEN",
                "PATRAMGUARD_DRIVE_MIRROR",
                "PATRAM_REVISION",
            ):
                env.pop(key, None)

            def uv(*args):
                print("uv", *args, flush=True)
                r = subprocess.run(
                    ["uv", *args],
                    cwd=src,
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                print(r.stdout)
                r.check_returncode()
                return r.stdout

            try:
                uv("venv", "--python", "3.11", ".venv")
                uv("pip", "install", "-r", "requirements.lock")
                uv("pip", "install", "--no-deps", ".")
                uv("pip", "check")
                uv(
                    "run",
                    "--no-sync",
                    "python",
                    "-I",
                    "-c",
                    'import patramguard.tasks, patramguard.benchmarks; from patramguard.expansion.render import font; font(22,"Malayalam"); font(22,"Devanagari")',
                )
                result = (
                    uv("run", "--no-sync", "python", "scripts/test_offline.py")
                    .strip()
                    .splitlines()[-1]
                )
                report = json.loads(
                    (src / "paper_artifacts/runs" / result / "metrics.json").read_text()
                )["pytest"]
                uv("run", "--no-sync", "python", "scripts/build_release.py")
                rebuilt = next((src / "work").glob("*/PatramGuard.zip"))
                if sha256_file(rebuilt) != sha256_file(archive):
                    raise ValueError("Non-repeatable release")
            finally:
                for directory in ("local_traces", "paper_artifacts"):
                    if (src / directory).is_dir():
                        shutil.copytree(
                            src / directory, run.local_trace_dir / "clean" / directory
                        )
            preserved = 0
            if baseline:
                for line in baseline.read_text().splitlines():
                    digest, name = line.split("  ", 1)
                    if sha256_file(Path(name)) != digest:
                        raise ValueError("Historical file changed")
                    preserved += 1
                run.copy_into_artifacts(baseline, "prior_checksums.sha256")
            run.write_artifact_json("clean_test.json", dict(reader="fixture", **report))
            run.model_info.update(
                expected_cases=report["tests"], actual_cases=report["passed"]
            )
            run.finalize(
                metrics=dict(
                    tests=report,
                    files=len(entries),
                    zip_sha256=sha256_file(archive),
                    identical_rebuild=True,
                    preserved_files=preserved,
                ),
                log_milestone=True,
                note="Fresh offline uv install, isolated wheel import, regression and ZIP rebuild.",
            )
            print("Verified", run.run_id)


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None)
