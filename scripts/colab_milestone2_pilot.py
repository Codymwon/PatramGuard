"""Colab L4/G4 helper for Milestone 2: pin SHAs, inspect Patram 1.5, run 40-call pilot, mirror to Drive."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from patramguard.archive import RunArchiver
    from patramguard.colab import setup_drive
    setup_drive()
    with RunArchiver(stage="pilot", tag="pin_revisions", reader="patram") as run:
        return _pin(run)


def _pin(run):
    token = os.environ["HF_TOKEN"]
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

    env_dir = run.local_trace_dir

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
        print("Downloaded the pinned example for private inspection.")
        (env_dir / "patram_hf_examples_snapshot.py").write_text(
            Path(ex_path).read_text(encoding="utf-8"), encoding="utf-8"
        )
    except Exception as exc:
        raise RuntimeError("Cannot inspect the pinned model adapter") from exc

    # 6. Update config/dev.json with resolved SHAs
    dev_cfg_path = Path("config/dev.json")
    cfg = json.loads(dev_cfg_path.read_text(encoding="utf-8"))
    cfg["model"]["revision"] = model_sha
    cfg["datasets"]["hyperbots"]["revision"] = hb_sha
    cfg["datasets"]["sroie"]["revision"] = sroie_sha
    dev_cfg_path = Path("work") / run.run_id / "candidate.json"
    dev_cfg_path.parent.mkdir(parents=True)
    cfg["manifests_audited"] = False
    dev_cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.environ["PATRAM_REVISION"] = model_sha
    print(f"\nUpdated {dev_cfg_path} with pinned SHAs.")

    run.configure(dev_cfg_path, cfg)
    run.copy_into_artifacts(dev_cfg_path)
    run.finalize(metrics={"model": model_sha, "hyperbots": hb_sha, "sroie": sroie_sha},
                 log_milestone=True, note="New development pins. Existing settings preserved.")
    # 7. Run 4-way Format Pilot (10 dev pages x 4 prompts = 40 calls)
    print("\nRunning Milestone 2 Format Pilot (40 calls)...")
    rc = subprocess.call(
        [
            sys.executable,
            "evaluate.py",
            "--config",
            str(dev_cfg_path),
            "--suite",
            "pilot",
            "--reader",
            "patram",
        ]
    )
    print(f"Pilot finished with exit code {rc}.")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
