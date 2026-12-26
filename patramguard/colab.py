"""Colab entry points share one verified Drive location and environment snapshot."""
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from patramguard.archive import scrub_secrets


def setup_drive():
    mount = Path("/content/drive")
    if not (mount / "MyDrive").is_dir():
        from google.colab import drive
        drive.mount(str(mount))
    if not (mount / "MyDrive").is_dir():
        raise RuntimeError("Mount Google Drive before starting inference")
    root = mount / "MyDrive/PatramGuard_Artifacts"
    root.mkdir(exist_ok=True)
    env = Path("paper_artifacts/env")
    env.mkdir(parents=True, exist_ok=True)
    name = f"colab_{uuid4().hex}.txt"
    snapshot = subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True)
    safe = scrub_secrets("\n".join(line for line in snapshot.splitlines()
                                   if "==" in line and "@" not in line and "://" not in line))
    (root / "paper_artifacts/env").mkdir(exist_ok=True, parents=True)
    for directory in (root / "paper_artifacts/env", env):
        with (directory / name).open("x") as out:
            out.write(safe + "\n")
    os.environ["PATRAMGUARD_DRIVE_MIRROR"] = str(root)
    os.environ.setdefault("HF_HOME", str(root / "hf_cache"))
    if not os.environ.get("HF_TOKEN"):
        from google.colab import userdata
        os.environ["HF_TOKEN"] = userdata.get("HF_TOKEN")
    return root
