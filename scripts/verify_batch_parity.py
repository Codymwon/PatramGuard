"""Live GPU parity & speedup verifier comparing batch_size=1 vs batch_size=N on 8 dev pages.

Run this (~30-45 seconds on A100-80GB) BEFORE launching a long batched Stage 1 / final run:
  python scripts/verify_batch_parity.py --batch-size 8
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from patramguard.archive import RunArchiver, sha256_file
from patramguard.data import project_pixel_only
from patramguard.pipeline import run_base_reads, run_base_reads_batch
from patramguard.readers.patram import PatramConfig, PatramReader
from patramguard.stress import generate_dev_and_pilot_specs, render_invoice
from patramguard.verify import decide


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify batched Patram inference parity and speedup against batch_size=1")
    parser.add_argument("--config", default="config/dev.json")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--n-pages", type=int, default=8)
    args = parser.parse_args()

    if args.batch_size < 2:
        raise ValueError("--batch-size must be >= 2 for parity comparison")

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
        raise RuntimeError("HF_TOKEN missing from env / Colab Secrets.")

    drive_root = Path("/content/drive/MyDrive/PatramGuard_Artifacts")
    if Path("/content/drive/MyDrive").exists():
        drive_root.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("PATRAMGUARD_DRIVE_MIRROR", str(drive_root))
        hf_home = drive_root / "hf_cache"
        hf_home.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("HF_HOME", str(hf_home))

    cfg_path = Path(args.config)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    direct_fmt = cfg["pilot"]["selected_direct_format"]
    rows_fmt = cfg["pilot"]["selected_rows_format"]

    reader = PatramReader(
        PatramConfig(
            model_id=cfg["model"]["model_id"],
            revision=cfg["model"]["revision"],
            direct_format=direct_fmt,
            rows_format=rows_fmt,
        )
    )

    specs = generate_dev_and_pilot_specs()[: args.n_pages]
    images = []
    case_ids = []
    for idx, spec in enumerate(specs):
        img, _ = render_invoice(spec)
        # Intentionally vary resolution on every 3rd page to test mixed-size batching (like Hyperbots/SROIE)
        if idx % 3 == 1:
            img = img.resize((int(img.width * 0.85), int(img.height * 0.85)))
        images.append(project_pixel_only({"image": img}, "invoice_payable").image)
        case_ids.append(spec.case_id)

    # Warmup 1 call so CUDA compilation doesn't distort batch=1 timing
    _ = run_base_reads(images[0], "invoice_payable", reader, direct_format=direct_fmt, rows_format=rows_fmt, need_rows=True)

    print(f"\n[parity] Running {len(images)} pages with batch_size=1...", flush=True)
    t0 = time.perf_counter()
    traces_b1 = [
        run_base_reads(img, "invoice_payable", reader, direct_format=direct_fmt, rows_format=rows_fmt, need_rows=True)
        for img in images
    ]
    sec_b1 = time.perf_counter() - t0

    print(f"[parity] Running {len(images)} pages with batch_size={args.batch_size}...", flush=True)
    t1 = time.perf_counter()
    traces_bn = []
    for start in range(0, len(images), args.batch_size):
        chunk = images[start : start + args.batch_size]
        traces_bn.extend(
            run_base_reads_batch(
                chunk,
                ["invoice_payable"] * len(chunk),
                reader,
                direct_format=direct_fmt,
                rows_format=rows_fmt,
                need_rows=True,
            )
        )
    sec_bn = time.perf_counter() - t1

    n = len(images)
    raw_a_match = 0
    parsed_a_match = 0
    parsed_b_match = 0
    b3_exact_match = 0
    fallback_count = 0
    lp_diffs: list[float] = []
    per_case: list[dict[str, Any]] = []

    for cid, t_1, t_n in zip(case_ids, traces_b1, traces_bn):
        d1 = decide("invoice_payable", t_1.direct, t_1.rows, "B3").to_public_dict()
        dn = decide("invoice_payable", t_n.direct, t_n.rows, "B3").to_public_dict()
        # Compare semantic decision fields (excluding trace_hash if raw wording had minor diff)
        d1_cmp = {k: v for k, v in d1.items() if k != "trace_hash"}
        dn_cmp = {k: v for k, v in dn.items() if k != "trace_hash"}

        a_raw_eq = t_1.direct_raw == t_n.direct_raw
        a_parsed_eq = t_1.direct.model_dump() == t_n.direct.model_dump()
        b_parsed_eq = (t_1.rows.model_dump() if t_1.rows else None) == (t_n.rows.model_dump() if t_n.rows else None)
        b3_eq = d1_cmp == dn_cmp

        raw_a_match += int(a_raw_eq)
        parsed_a_match += int(a_parsed_eq)
        parsed_b_match += int(b_parsed_eq)
        b3_exact_match += int(b3_eq)
        actual_bs = int(t_n.token_stats.get("batch_size", 1))
        if actual_bs <= 1 and len(images) > 1:
            fallback_count += 1

        lp1 = (t_1.token_stats.get("direct") or {}).get("aligned_amount_logprob_mean")
        lpn = (t_n.token_stats.get("direct") or {}).get("aligned_amount_logprob_mean")
        lp_diff = abs(float(lp1) - float(lpn)) if (lp1 is not None and lpn is not None) else None
        if lp_diff is not None:
            lp_diffs.append(lp_diff)

        per_case.append(
            {
                "case_id": cid,
                "actual_batch_size": actual_bs,
                "a_raw_eq": a_raw_eq,
                "a_parsed_eq": a_parsed_eq,
                "b_parsed_eq": b_parsed_eq,
                "b3_eq": b3_eq,
                "lp_mean_b1": lp1,
                "lp_mean_bn": lpn,
                "lp_abs_diff": round(lp_diff, 6) if lp_diff is not None else None,
                "b3_b1": {"status": d1["status"], "answer": d1["answer"], "reason_code": d1["reason_code"]},
                "b3_bn": {"status": dn["status"], "answer": dn["answer"], "reason_code": dn["reason_code"]},
            }
        )

    import torch  # type: ignore

    peak_vram_gb = round(torch.cuda.max_memory_allocated(0) / (1024**3), 3)
    speedup = round(sec_b1 / max(sec_bn, 1e-6), 2)
    passed = (fallback_count == 0) and (b3_exact_match == n) and (speedup > 1.2)

    report = {
        "n_pages": n,
        "requested_batch_size": args.batch_size,
        "fallback_count": fallback_count,
        "raw_a_exact_match": f"{raw_a_match}/{n}",
        "parsed_a_exact_match": f"{parsed_a_match}/{n}",
        "parsed_b_exact_match": f"{parsed_b_match}/{n}",
        "b3_decision_exact_match": f"{b3_exact_match}/{n}",
        "logprob_aligned_pairs": len(lp_diffs),
        "logprob_max_abs_diff": round(max(lp_diffs), 6) if lp_diffs else None,
        "sec_batch1_total": round(sec_b1, 2),
        "sec_batch1_per_img": round(sec_b1 / n, 3),
        "sec_batchN_total": round(sec_bn, 2),
        "sec_batchN_per_img": round(sec_bn / n, 3),
        "speedup_x": speedup,
        "peak_vram_allocated_gb": peak_vram_gb,
        "passed": passed,
        "per_case": per_case,
    }

    arch = RunArchiver(stage="test", tag=f"batch_parity_bs{args.batch_size}", reader="patram", scientific_status="dev")
    out_path = Path("results/batch_parity_report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    arch.copy_into_artifacts(out_path)
    arch.finalize(
        exit_code=0 if passed else 1,
        run_status="complete" if passed else "failed",
        metrics=report,
        config_info={"path": str(cfg_path), "sha256": sha256_file(cfg_path)},
        note=f"Batch parity bs={args.batch_size}: B3={b3_exact_match}/{n}, speedup={speedup}x, peak_vram={peak_vram_gb}GB, fallback={fallback_count}",
        log_milestone=True,
        inspect_torch=True,
    )

    print("\n=== BATCH PARITY SUMMARY ===")
    print(json.dumps({k: v for k, v in report.items() if k != "per_case"}, indent=2))
    if not passed:
        print("\nPer-case diffs:")
        for row in per_case:
            if not row["b3_eq"] or row["actual_batch_size"] <= 1:
                print(" ", json.dumps(row))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
