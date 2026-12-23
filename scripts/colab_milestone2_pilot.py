"""Colab L4/G4 helper for Milestone 2: pin SHAs, inspect Patram 1.5, run 40-call pilot, mirror to Drive."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    # 1. Resolve HF_TOKEN from env or Colab Secrets (never print it!)
    token = os.environ.get("HF_TOKEN")
    if not token:
        try:
            from google.colab import userdata  # type: ignore

            token = userdata.get("HF_TOKEN")
            if token:
                os.environ["HF_TOKEN"] = token
        except Exception:
            pass
    if not token:
        print("ERROR: Set HF_TOKEN in Colab Secrets (named 'HF_TOKEN') or environment.", file=sys.stderr)
        return 2

    # 2. Verify Drive mirror & HF cache on Drive if mounted
    drive_root = Path("/content/drive/MyDrive/PatramGuard_Artifacts")
    if Path("/content/drive/MyDrive").exists():
        drive_root.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("PATRAMGUARD_DRIVE_MIRROR", str(drive_root))
        hf_home = drive_root / "hf_cache"
        hf_home.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("HF_HOME", str(hf_home))
        print(f"Google Drive mirror active: {drive_root}")
        print(f"HF_HOME cache on Drive:     {hf_home}")

    # 3. Print GPU / CUDA / PyTorch diagnostics and snapshot env
    import torch  # type: ignore

    print(f"Python: {sys.version.split()[0]} | PyTorch: {torch.__version__} | CUDA: {torch.version.cuda}")
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        print(
            f"GPU: {props.name} | sm_{props.major}{props.minor} | "
            f"VRAM: {props.total_memory / (1024**3):.2f} GB | BF16: {torch.cuda.is_bf16_supported()}"
        )
    else:
        print("ERROR: No CUDA GPU attached in Colab runtime.", file=sys.stderr)
        return 2

    env_dir = Path("paper_artifacts/env")
    env_dir.mkdir(parents=True, exist_ok=True)
    freeze_out = subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True)
    (env_dir / "colab_pip_freeze.txt").write_text(freeze_out, encoding="utf-8")

    # 4. Resolve exact 40-char commit SHAs for Patram 1.5 and both public datasets
    from huggingface_hub import HfApi, hf_hub_download  # type: ignore

    api = HfApi(token=token)
    model_sha = api.model_info("bharatgenai/Patram1.5-7B").sha
    hb_sha = api.dataset_info("hyperbots-inc/synthetic-invoice-totals").sha
    sroie_sha = api.dataset_info("jsdnrs/ICDAR2019-SROIE").sha

    print("\nPinned 40-char Commit SHAs:")
    print(f"  PATRAM_REVISION = {model_sha}")
    print(f"  HYPERBOTS_SHA   = {hb_sha}")
    print(f"  SROIE_SHA       = {sroie_sha}")

    # 5. Inspect examples/hf_examples.py from pinned commit before enabling remote code
    try:
        ex_path = hf_hub_download(
            repo_id="bharatgenai/Patram1.5-7B",
            filename="examples/hf_examples.py",
            revision=model_sha,
            token=token,
        )
        print(f"\nDownloaded examples/hf_examples.py to: {ex_path}")
        (env_dir / "patram_hf_examples_snapshot.py").write_text(
            Path(ex_path).read_text(encoding="utf-8"), encoding="utf-8"
        )
    except Exception as exc:
        print(f"Note: Could not fetch examples/hf_examples.py directly ({exc}); inspect repo files via HfApi.")

    # 6. Update config/dev.json with resolved SHAs
    dev_cfg_path = Path("config/dev.json")
    cfg = json.loads(dev_cfg_path.read_text(encoding="utf-8"))
    cfg["model"]["revision"] = model_sha
    cfg["datasets"]["hyperbots"]["revision"] = hb_sha
    cfg["datasets"]["sroie"]["revision"] = sroie_sha
    dev_cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.environ["PATRAM_REVISION"] = model_sha
    print(f"\nUpdated {dev_cfg_path} with pinned SHAs.")

    # 7. Run 4-way Format Pilot (10 dev pages x 4 prompts = 40 calls)
    print("\nRunning Milestone 2 Format Pilot (40 calls)...")
    rc = subprocess.call(
        [
            sys.executable,
            "evaluate.py",
            "--config",
            "config/dev.json",
            "--suite",
            "pilot",
            "--reader",
            "patram",
            "--out",
            "results/pilot",
        ]
    )
    print(f"Pilot finished with exit code {rc}.")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
