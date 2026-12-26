# ruff: noqa: E402
"""Run from a clean source release in a private Colab notebook. No data downloads except Patram."""

import os
from pathlib import Path
import sys
from importlib.metadata import version
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from patramguard.archive import RunArchiver
from patramguard.colab import setup_drive
from patramguard.expansion.settings import configure, settings, DEFAULT
from patramguard.expansion import REVISION
from patramguard.expand import main as expand


def recommended(gb):
    if gb < 20:
        raise RuntimeError("Insufficient VRAM for this BF16 profile")
    return 1 if gb < 30 else 2 if gb < 39 else 4 if gb < 70 else 8


def preflight():
    from huggingface_hub import HfApi
    import torch
    from PIL import features

    if (
        not features.check("raqm")
        or not torch.cuda.is_available()
        or not torch.cuda.is_bf16_supported()
    ):
        raise RuntimeError("Require RAQM and a BF16 GPU")
    for pin in Path("constraints-gpu.txt").read_text().splitlines():
        name, _, v = pin.partition("==")
        if (
            name
            in (
                "torch",
                "torchvision",
                "transformers",
                "pillow",
                "accelerate",
                "huggingface_hub",
                "tokenizers",
            )
            and version(name) != v
        ):
            raise ValueError("Dependency drift in " + name)
    if (
        HfApi()
        .model_info(
            settings()["model"]["model_id"],
            revision=REVISION,
            token=os.environ["HF_TOKEN"],
        )
        .sha
        != REVISION
    ):
        raise ValueError("Model revision mismatch")
    return recommended(torch.cuda.get_device_properties(0).total_memory / 1024**3)


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    os.chdir(ROOT)
    drive = setup_drive()
    with RunArchiver(stage="smoke", tag="expansion_preflight", reader="patram") as run:
        configure(run, DEFAULT, settings())
        size = preflight()
        print("Suggested maximum batch before parity test", size)
        run.finalize(
            metrics=dict(maximum=size),
            inspect_torch=True,
            log_milestone=True,
            note="Colab preflight only",
        )
    if not args or args[0] == "preflight":
        return 0
    if "--reader" in args or any(x.startswith("--reader=") for x in args):
        raise ValueError("This launcher is for Patram only")
    if args[0] in ("run", "parity"):
        if "--batch-size" not in args:
            args += ["--batch-size", str(size if args[0] == "parity" else 1)]
        if int(args[args.index("--batch-size") + 1]) > size:
            raise ValueError("Exceeds conservative batch ceiling")
    if "--out" not in args:
        args += ["--out", str(drive / "results/expansion" / uuid4().hex)]
    return expand([*args, "--reader", "patram"])


if __name__ == "__main__":
    raise SystemExit(main())
