"""Single-image CLI for PatramGuard (prints one Decision JSON to stdout, diagnostics to stderr)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Sequence

from patramguard.contracts import DirectFormat, Policy, RowsFormat, Task
from patramguard.pipeline import evaluate_policies_for_image
from patramguard.readers.fixture import FixtureReader, build_default_smoke_fixtures
from patramguard.readers.image_io import ImageValidationError, load_sanitized_image
from patramguard.stress import build_smoke_specs, render_invoice


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PatramGuard single-page financial amount extractor")
    parser.add_argument("--image", required=True, help="Path to PNG or JPEG invoice/receipt image")
    parser.add_argument("--task", required=True, choices=["invoice_payable", "receipt_total"])
    parser.add_argument("--policy", default="B3", choices=["B0", "B1", "B2", "B3", "B4"])
    parser.add_argument("--reader", default="patram", choices=["patram", "fixture"])
    parser.add_argument("--config", default=None, help="Optional config JSON path (for Patram revision/formats)")
    parser.add_argument("--direct-format", default="json", choices=["json", "plain"])
    parser.add_argument("--rows-format", default="json", choices=["json", "table"])
    args = parser.parse_args(argv)

    try:
        image = load_sanitized_image(Path(args.image))
    except ImageValidationError as exc:
        print(f"Image validation error: {exc}", file=sys.stderr)
        return 2

    direct_fmt: DirectFormat = args.direct_format
    rows_fmt: RowsFormat = args.rows_format

    if args.reader == "fixture":
        print("WARNING: Running in fixture mode (Simulated readings · software test only).", file=sys.stderr)
        reader = FixtureReader(direct_format=direct_fmt, rows_format=rows_fmt)
        entries = build_default_smoke_fixtures()
        for spec in build_smoke_specs():
            img, _ = render_invoice(spec)
            reader.register(img, entries[spec.case_id])
    else:
        cfg_data = {}
        if args.config:
            cfg_path = Path(args.config)
            if not cfg_path.exists():
                print(f"Config not found: {cfg_path}", file=sys.stderr)
                return 2
            cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
        revision = os.environ.get("PATRAM_REVISION") or cfg_data.get("model", {}).get("revision", "")
        if not revision:
            print(
                "Missing PATRAM_REVISION (40-char Hugging Face commit SHA). "
                "Real inference is the default; no automatic fallback to fixtures.",
                file=sys.stderr,
            )
            return 2
        from patramguard.readers.patram import PatramConfig, PatramReader

        try:
            reader = PatramReader(
                PatramConfig(
                    model_id=cfg_data.get("model", {}).get("model_id", "bharatgenai/Patram1.5-7B"),
                    revision=revision,
                    direct_format=cfg_data.get("pilot", {}).get("selected_direct_format", direct_fmt),
                    rows_format=cfg_data.get("pilot", {}).get("selected_rows_format", rows_fmt),
                )
            )
        except Exception as exc:
            print(f"Failed to initialize PatramReader: {exc}", file=sys.stderr)
            return 2

    try:
        policy: Policy = args.policy  # type: ignore[assignment]
        task: Task = args.task  # type: ignore[assignment]
        decisions, trace, _, _ = evaluate_policies_for_image(
            image,
            task,
            reader,
            [policy],
            direct_format=direct_fmt,
            rows_format=rows_fmt,
        )
        dec = decisions[policy]
    except Exception as exc:
        print(f"Inference error: {exc}", file=sys.stderr)
        return 2

    print(
        f"[patramguard] reader={args.reader} policy={policy} status={dec.status} "
        f"reason={dec.reason_code} lat_a={trace.latency_direct_sec}s lat_b={trace.latency_rows_sec}s",
        file=sys.stderr,
    )
    print(json.dumps(dec.to_public_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
