"""Single-image CLI for PatramGuard (prints one Decision JSON to stdout, diagnostics to stderr)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from patramguard.archive import RunArchiver
from patramguard.integrity import reader_config, validate_frozen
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

    with RunArchiver(stage="smoke", tag="infer", reader=args.reader) as run:
        return _infer(args, run)


def _infer(args, run):
    try:
        image = load_sanitized_image(Path(args.image))
    except ImageValidationError as exc:
        print("Image validation failed", file=sys.stderr)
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
            run.configure(cfg_path, cfg_data)
        from patramguard.readers.patram import PatramReader
        try:
            if cfg_data.get("frozen"):
                validate_frozen(cfg_data)
            config = reader_config(cfg_data, direct_format=direct_fmt, rows_format=rows_fmt)
            direct_fmt, rows_fmt = config.direct_format, config.rows_format
            reader = PatramReader(config)
        except Exception as exc:
            print(f"Reader unavailable ({type(exc).__name__}). Check config, access and GPU.", file=sys.stderr)
            return 2

    run.accounting.attach(reader)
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
        print(f"Inference error ({type(exc).__name__})", file=sys.stderr)
        return 2

    print(
        f"[patramguard] reader={args.reader} policy={policy} status={dec.status} "
        f"reason={dec.reason_code} lat_a={trace.latency_direct_sec}s lat_b={trace.latency_rows_sec}s",
        file=sys.stderr,
    )
    run.record_case("infer", "request", trace, decisions)
    run.model_info.update(expected_cases=1, actual_cases=1)
    run.finalize(metrics=dec.to_publication_dict(), note="Single-page CLI request")
    # The caller receives the operational response. Never tee that response into a paper log.
    print(json.dumps(dec.to_public_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
