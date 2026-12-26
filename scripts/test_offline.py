"""Run pytest inside an immutable fixture archive. Run from the repository root."""
import json
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from patramguard.archive import RunArchiver


def main():
    with RunArchiver(stage="test", tag="offline", reader="fixture", scientific_status="exploratory_post_hoc") as run:
        cfg = Path("config/dev.json")
        run.configure(cfg, json.loads(cfg.read_text()))
        run.model_info.update(live_inference=False)
        report = run.local_trace_dir / "pytest.xml"
        command = [sys.executable, "-m", "pytest", "-o", "addopts=", "-q", "--tb=short",
                   "--basetemp", str(run.local_trace_dir / "pytest-temp"),
                   "--junitxml", str(report), *sys.argv[1:]]
        proc = subprocess.run(command, stderr=subprocess.STDOUT, stdout=subprocess.PIPE, text=True)
        print(proc.stdout)
        stats = {}
        if report.exists():
            suite = ElementTree.parse(report).find("testsuite")
            stats = {k: int(suite.get(k)) for k in ("tests", "errors", "failures", "skipped")}
            stats["passed"] = stats["tests"] - stats["errors"] - stats["failures"] - stats["skipped"]
            stats["cases"] = [t.get("name") for t in suite.findall("testcase")]
        run.model_info.update(actual_cases=stats.get("tests"))
        run.finalize(exit_code=proc.returncode, run_status="complete" if not proc.returncode else "failed",
                     metrics={"pytest": stats}, log_milestone=True,
                     note="Offline fixture and software tests only. No Patram generation.")
        print(run.run_id)
        return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
