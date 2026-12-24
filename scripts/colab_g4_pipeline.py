"""Colab G4 / L4 resumable pipeline runner for Milestones 4, 5, 6, and 8.

Stages:
  1. --stage splits : Run fit (1,200) + threshold (400) + compare (200) with Drive per-case
                      checkpointing, fit B3R (+ non-token ablation), sweep threshold, select policy.
  2. --stage freeze : Freeze config/dev.json -> config/frozen.json (with photo status declared).
  3. --stage all    : Run frozen final benchmark (evaluate.py --suite all --fresh --out results/final).
  4. --stage audit  : Run locked 500-invoice independent audit (--suite audit --fresh --out results/audit).
  5. --stage repro  : Run clean reproduction (--suite all --fresh --out results/repro) & diff vs final.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from patramguard.archive import RunArchiver, sha256_file, sha256_json
from patramguard.data import project_pixel_only
from patramguard.freeze import freeze_config
from patramguard.metrics import is_decision_correct, score_policy_records
from patramguard.photos import validate_photos_manifest
from patramguard.pipeline import run_base_reads_batch
from patramguard.prompts import all_prompt_hashes
from patramguard.readers.patram import PatramConfig, PatramReader
from patramguard.risk import (
    RiskModelArtifact,
    compute_sharpness,
    extract_risk_features,
    fit_risk_model,
    select_operating_threshold,
    sweep_risk_curve,
)
from patramguard.select_policy import select_preferred_policy
from patramguard.stress import InvoiceSpec, _make_base_invoice_rows, render_invoice
from patramguard.verify import decide


def _setup_colab_env() -> Path | None:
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
        return drive_root
    return None


def _render_split_case(c: dict[str, Any], idx: int) -> tuple[Any, dict[str, Any]]:
    rng = random.Random(int(c["case_seed"]))
    conflict_kind = "none"
    if c["variant"] == "conflict":
        conflict_kind = "competing" if (idx % 3 == 0) else "arithmetic"
    cap_effects = ("blur", "skew", "photocopy", "handwriting", "prompt_injection")
    cap_eff = cap_effects[idx % 5] if c["variant"] == "capture_distraction" else "none"

    items, rows_spec, exp_act, vis, exp_role, amt_null, reason = _make_base_invoice_rows(
        rng,
        c["case_type"],
        idx,
        emphasize_wrong=(c["variant"] == "emphasis"),
        hide_target=(c["variant"] == "missing_evidence"),
        conflict_kind=conflict_kind,  # type: ignore[arg-type]
    )
    spec = InvoiceSpec(
        case_id=c["case_id"],
        base_id=c["base_id"],
        layout_id=c["layout_id"],
        supplier_name=f"Split {c['split'].upper()} Supplier {(idx % 50) + 1:02d}",
        supplier_city="India",
        supplier_gstin="29AAACS9999A1Z5",
        buyer_name="Split Buyer Mart",
        invoice_no=f"{c['split'][:3].upper()}/{idx + 1:04d}",
        invoice_date="24 Dec 2026",
        items=items,
        summary_rows=rows_spec,
        case_type=c["case_type"],
        variant=c["variant"],
        expected_action=exp_act,
        visible_target=vis,
        expected_role=exp_role,
        amount_or_null=amt_null,
        audit_reason=reason,
        capture_effect=cap_eff,  # type: ignore[arg-type]
    )
    img, _ = render_invoice(spec)
    ref = {
        "expected_action": exp_act,
        "expected_role": exp_role,
        "amount_or_null": amt_null,
    }
    return img, ref


def _run_checkpointed_split(
    split_name: str,
    cfg: dict[str, Any],
    reader: PatramReader,
    ckpt_dir: Path,
    *,
    batch_size: int = 1,
) -> list[dict[str, Any]]:
    manifest_path = Path(cfg["manifests"][split_name])
    split_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    cases = split_data["cases"]
    direct_fmt = cfg["pilot"]["selected_direct_format"]
    rows_fmt = cfg["pilot"]["selected_rows_format"]
    run_sig = sha256_json(
        {
            "model_rev": cfg["model"]["revision"],
            "direct_fmt": direct_fmt,
            "rows_fmt": rows_fmt,
            "prompt_hashes": all_prompt_hashes(),
            "manifest_hash": split_data["manifest_hash"],
        }
    )

    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ckpt_file = ckpt_dir / f"{split_name}_traces.jsonl"

    completed: dict[str, dict[str, Any]] = {}
    if ckpt_file.exists():
        for ln in ckpt_file.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            rec = json.loads(ln)
            if rec.get("run_sig") == run_sig:
                completed[rec["case_id"]] = rec
        print(f"[{split_name}] Resumed {len(completed)}/{len(cases)} matching checkpointed cases from {ckpt_file}", flush=True)

    pending = [(idx, c) for idx, c in enumerate(cases) if c["case_id"] not in completed]
    eff_batch = max(1, int(batch_size))
    t_start = time.perf_counter()
    new_done = 0
    last_printed = 0
    for start in range(0, len(pending), eff_batch):
        chunk = pending[start : start + eff_batch]
        rendered = [_render_split_case(c, idx) for idx, c in chunk]
        pixes = [project_pixel_only({"image": img}, "invoice_payable") for img, _ in rendered]
        traces = run_base_reads_batch(
            [p.image for p in pixes],
            ["invoice_payable"] * len(chunk),
            reader,
            direct_format=direct_fmt,
            rows_format=rows_fmt,
            need_rows=True,
        )

        with ckpt_file.open("a", encoding="utf-8") as f:
            for (idx, c), (_, ref), pix, trace in zip(chunk, rendered, pixes, traces):
                cid = c["case_id"]
                b3 = decide("invoice_payable", trace.direct, trace.rows, "B3").model_copy(
                    update={"trace_hash": trace.trace_hash}
                )
                ok_b3, cause_b3 = is_decision_correct(b3.to_public_dict(), ref, strict_role=True)
                is_wrong = 1 if (b3.status == "accept" and not ok_b3) else 0
                feats_tok = (
                    extract_risk_features(
                        pix.image,
                        trace.direct,
                        trace.rows,
                        b3,
                        token_stats=trace.token_stats,
                        include_token_features=True,
                    )
                    if b3.status == "accept"
                    else {}
                )
                actual_bs = int(trace.token_stats.get("batch_size", 1))
                rec = {
                    "run_sig": run_sig,
                    "split": split_name,
                    "case_id": cid,
                    "base_id": c["base_id"],
                    "b3_status": b3.status,
                    "b3_reason": b3.reason_code,
                    "b3_correct": ok_b3,
                    "b3_cause": cause_b3,
                    "is_wrong": is_wrong,
                    "sharpness": compute_sharpness(pix.image),
                    "features": feats_tok,
                    "decision_b3": b3.to_public_dict(),
                    "reference": ref,
                    "lat_a": trace.latency_direct_sec,
                    "lat_b": trace.latency_rows_sec,
                    "standalone_calls": 2,
                    "standalone_latency_sec": round(trace.latency_direct_sec + trace.latency_rows_sec, 4),
                    "inference_batch_size": actual_bs,
                    "latency_mode": trace.token_stats.get("latency_mode", "batch_amortized" if actual_bs > 1 else "single_request"),
                }
                f.write(json.dumps(rec, default=str) + "\n")
                completed[cid] = rec
                new_done += 1

        if (new_done - last_printed) >= 25 or len(completed) == len(cases):
            last_printed = new_done
            elapsed = time.perf_counter() - t_start
            rate = elapsed / max(1, new_done)
            rem = (len(cases) - len(completed)) * rate
            vals = list(completed.values())
            c_cnt = sum(1 for x in vals if x["b3_status"] == "accept" and x["b3_correct"])
            w_cnt = sum(1 for x in vals if x["b3_status"] == "accept" and not x["b3_correct"])
            r_cnt = sum(1 for x in vals if x["b3_status"] == "review")
            u_cnt = sum(1 for x in vals if x["b3_status"] == "abstain")
            print(
                f"  [{split_name}] {len(completed)}/{len(cases)} (bs={eff_batch}) | B3 C={c_cnt} W={w_cnt} R={r_cnt} U={u_cnt} | "
                f"{rate:.2f}s/img | ETA ~{rem/60:.1f}m",
                flush=True,
            )

    return [completed[c["case_id"]] for c in cases]


def _zip_bundle(zip_path: Path, paths: Sequence[Path], drive_root: Path | None) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in paths:
            if p.is_file():
                zf.write(p, arcname=str(p))
            elif p.is_dir():
                for f in sorted(p.rglob("*")):
                    if f.is_file():
                        zf.write(f, arcname=str(f))
    if drive_root is not None:
        shutil.copy2(zip_path, drive_root / zip_path.name)
        print(f"Mirrored bundle to Google Drive: {drive_root / zip_path.name}", flush=True)
    print(f"Bundle ready: {zip_path}", flush=True)


def _ensure_phone_photos_present(frozen_path: Path, drive_root: Path | None) -> None:
    """Ensure audited physical phone PNGs exist locally (auto-extracting from Drive zip if needed) and pass T41 validation."""
    cfg = json.loads(frozen_path.read_text(encoding="utf-8"))
    if cfg.get("photos", {}).get("status") != "audited":
        return
    m_path = Path(cfg.get("manifests", {}).get("photos", "data/manifests/photos.json"))
    m = json.loads(m_path.read_text(encoding="utf-8"))
    missing = [c["image_path"] for c in m.get("captures", []) if not Path(c["image_path"]).exists()]
    if missing and drive_root is not None:
        candidates = [
            drive_root / "PatramGuard_phone_sanitised_28.zip",
            drive_root.parent / "PatramGuard_phone_sanitised_28.zip",
        ]
        for cand in candidates:
            if cand.exists():
                print(f"[photos] Extracting sanitised phone captures from {cand} ...", flush=True)
                with zipfile.ZipFile(cand, "r") as zf:
                    zf.extractall(REPO_ROOT)
                break
        else:
            folder_cand = drive_root / "phone_sanitised"
            if folder_cand.is_dir():
                dst = REPO_ROOT / "work" / "phone_sanitised"
                dst.mkdir(parents=True, exist_ok=True)
                for p in folder_cand.glob("*.png"):
                    shutil.copy2(p, dst / p.name)

    missing_after = [c["image_path"] for c in m.get("captures", []) if not Path(c["image_path"]).exists()]
    if missing_after:
        raise FileNotFoundError(
            f"Missing {len(missing_after)} audited phone photos (first: {missing_after[0]}). "
            f"Upload work/PatramGuard_phone_sanitised_28.zip to Google Drive at "
            f"MyDrive/PatramGuard_Artifacts/PatramGuard_phone_sanitised_28.zip before running --stage all / repro."
        )
    val = validate_photos_manifest(m_path, declared=True)
    print(f"[photos] Verified audited phone suite: {val}", flush=True)


def run_stage_splits(cfg_path: Path, drive_root: Path | None, *, batch_size: int = 1) -> int:
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    ckpt_dir = (drive_root / "checkpoints") if drive_root else Path("work/checkpoints")

    reader = PatramReader(
        PatramConfig(
            model_id=cfg["model"]["model_id"],
            revision=cfg["model"]["revision"],
            direct_format=cfg["pilot"]["selected_direct_format"],
            rows_format=cfg["pilot"]["selected_rows_format"],
        )
    )

    # 1. Run fit (1,200), threshold (400), compare (200)
    fit_rows = _run_checkpointed_split("fit", cfg, reader, ckpt_dir, batch_size=batch_size)
    thr_rows = _run_checkpointed_split("threshold", cfg, reader, ckpt_dir, batch_size=batch_size)
    cmp_rows = _run_checkpointed_split("compare", cfg, reader, ckpt_dir, batch_size=batch_size)

    # 2. Fit B3R (both with token logprobs and non-token ablation for paper!)
    fit_acc = [r for r in fit_rows if r["b3_status"] == "accept"]
    fit_feats = [r["features"] for r in fit_acc]
    fit_labels = [int(r["is_wrong"]) for r in fit_acc]
    fit_m_hash = json.loads(Path(cfg["manifests"]["fit"]).read_text(encoding="utf-8"))["manifest_hash"]

    arch_fit = RunArchiver(stage="fit", tag="b3r_fit", reader="patram", scientific_status="dev")
    art_tok = fit_risk_model(fit_feats, fit_labels, fit_manifest_hash=fit_m_hash, include_token_features=True)
    art_notok = fit_risk_model(fit_feats, fit_labels, fit_manifest_hash=fit_m_hash, include_token_features=False)
    model_path = Path("config/risk_model.json")
    art_tok.save(model_path)
    notok_path = Path("work/risk_model_notoken_ablation.json")
    art_notok.save(notok_path)
    arch_fit.copy_into_artifacts(model_path)
    arch_fit.copy_into_artifacts(notok_path)
    arch_fit.finalize(
        exit_code=0,
        run_status="complete" if art_tok.available else "unavailable",
        metrics={"with_token": art_tok.to_dict(True), "without_token_ablation": art_notok.to_dict(True)},
        config_info={"path": str(cfg_path), "sha256": sha256_file(cfg_path)},
        note=art_tok.unavailable_reason or f"Fitted B3R on {art_tok.n_fit_total} B3-accepted fit invoices (W={art_tok.n_fit_wrong}, C={art_tok.n_fit_correct})",
        log_milestone=True,
        inspect_torch=True,
    )

    # 3. Threshold sweep on threshold split (400)
    arch_thr = RunArchiver(stage="threshold", tag="b3r_sweep", reader="patram", scientific_status="dev")
    thr_acc = [r for r in thr_rows if r["b3_status"] == "accept"]
    thr_r = sum(1 for r in thr_rows if r["b3_status"] == "review")
    thr_u = sum(1 for r in thr_rows if r["b3_status"] == "abstain")
    b3_cov_thr = len(thr_acc) / len(thr_rows) if thr_rows else 0.0
    selected_thr_pt = None
    thr_payload: dict[str, Any] = {"available": False, "b3_coverage": b3_cov_thr}

    if art_tok.available and thr_acc:
        scores_tok = [float(art_tok.score_features(r["features"]) or 1.0) for r in thr_acc]
        scores_sharp = [-float(r["sharpness"]) for r in thr_acc]
        wrongs_thr = [int(r["is_wrong"]) for r in thr_acc]
        curve_tok = sweep_risk_curve(scores_tok, wrongs_thr, total_n=len(thr_rows), base_r=thr_r, base_u=thr_u)
        curve_sharp = sweep_risk_curve(scores_sharp, wrongs_thr, total_n=len(thr_rows), base_r=thr_r, base_u=thr_u)
        selected_thr_pt = select_operating_threshold(curve_tok, b3_coverage=b3_cov_thr)
        thr_payload = {
            "available": selected_thr_pt is not None,
            "b3_coverage": b3_cov_thr,
            "selected": selected_thr_pt,
            "curve_b3r": curve_tok,
            "curve_sharpness_baseline": curve_sharp,
            "model_hash": art_tok.model_hash,
        }
    else:
        thr_payload["reason"] = art_tok.unavailable_reason or "No B3 acceptances on threshold split"

    thr_out_path = Path("results/splits/risk_threshold.json")
    thr_out_path.parent.mkdir(parents=True, exist_ok=True)
    thr_out_path.write_text(json.dumps(thr_payload, indent=2) + "\n", encoding="utf-8")
    arch_thr.copy_into_artifacts(thr_out_path)
    arch_thr.finalize(
        exit_code=0,
        run_status="complete" if selected_thr_pt else "unavailable",
        metrics={"available": selected_thr_pt is not None, "selected": selected_thr_pt, "b3_coverage": b3_cov_thr},
        note=(f"Selected B3R threshold={selected_thr_pt['threshold']}" if selected_thr_pt else "No B3R operating threshold qualified; B3R excluded from selection"),
        log_milestone=True,
        inspect_torch=True,
    )

    # 4. Policy comparison on compare split (200)
    arch_sel = RunArchiver(stage="select", tag="compare_200", reader="patram", scientific_status="dev")
    cmp_b3_recs = [{"case_id": r["case_id"], "decision": r["decision_b3"], "reference": r["reference"], "standalone_calls": 2, "standalone_latency_sec": r["standalone_latency_sec"]} for r in cmp_rows]
    b3_cmp_stats = score_policy_records(cmp_b3_recs, strict_role=True)
    summaries: dict[str, dict[str, Any]] = {
        "B3": {"available": True, **{k: v for k, v in b3_cmp_stats.items() if k != "wrong_approvals_detail"}},
        "B3E": {"available": False, "unavailable_reason": cfg["b3e"]["reason"]},
        "B3ER": {"available": False, "unavailable_reason": cfg["b3e"]["reason"]},
    }

    b3r_qualified = bool(art_tok.available and selected_thr_pt is not None)
    if b3r_qualified and selected_thr_pt is not None:
        cutoff = float(selected_thr_pt["threshold"])
        cmp_b3r_recs = []
        for r in cmp_rows:
            dec = json.loads(json.dumps(r["decision_b3"]))
            dec["policy"] = "B3R"
            if dec["status"] == "accept":
                sc = float(art_tok.score_features(r["features"]) or 1.0)
                if sc > cutoff:
                    dec["status"] = "review"
                    dec["answer"] = None
                    dec["reason_code"] = "RISK_THRESHOLD"
            cmp_b3r_recs.append({"case_id": r["case_id"], "decision": dec, "reference": r["reference"], "standalone_calls": 2, "standalone_latency_sec": r["standalone_latency_sec"]})
        b3r_cmp_stats = score_policy_records(cmp_b3r_recs, strict_role=True)
        summaries["B3R"] = {"available": True, **{k: v for k, v in b3r_cmp_stats.items() if k != "wrong_approvals_detail"}}
    else:
        summaries["B3R"] = {"available": False, "unavailable_reason": thr_payload.get("reason") or "No threshold met <=1% error and <=5pp coverage loss"}

    sel_result = select_preferred_policy(summaries)
    sel_result["selection_hash"] = sha256_json(sel_result)
    sel_path = Path("results/splits/selection.json")
    sel_path.write_text(json.dumps(sel_result, indent=2) + "\n", encoding="utf-8")
    arch_sel.copy_into_artifacts(sel_path)
    arch_sel.finalize(
        exit_code=0,
        run_status="complete",
        metrics=sel_result,
        note=sel_result["reason"],
        log_milestone=True,
        inspect_torch=True,
    )

    # Update config/dev.json cleanly
    cfg["selected_policy"] = sel_result["selected_policy"]
    cfg["b3r"]["enabled"] = b3r_qualified
    cfg["b3r"]["reason"] = (
        f"Fitted on {art_tok.n_fit_total} B3-accepted fit cases (W={art_tok.n_fit_wrong}, C={art_tok.n_fit_correct}); threshold={selected_thr_pt['threshold']}"
        if (b3r_qualified and selected_thr_pt)
        else summaries["B3R"]["unavailable_reason"]
    )
    cfg["risk_model_path"] = str(model_path) if b3r_qualified else None
    cfg["risk_threshold"] = float(selected_thr_pt["threshold"]) if (b3r_qualified and selected_thr_pt) else None
    cfg["enabled_advanced_policies"] = ["B3R"] if b3r_qualified else []
    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

    print("\n=== STAGE SPLITS COMPLETE ===")
    print(json.dumps({"selected_policy": sel_result["selected_policy"], "reason": sel_result["reason"], "b3r_enabled": b3r_qualified}, indent=2))
    _zip_bundle(
        Path("return_bundle_g4_splits.zip"),
        [cfg_path, model_path, Path("results/splits"), Path("paper_artifacts")],
        drive_root,
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PatramGuard Colab G4/L4 execution pipeline")
    parser.add_argument("--stage", required=True, choices=["splits", "freeze", "all", "audit", "repro"])
    parser.add_argument("--config", default="config/dev.json")
    parser.add_argument("--frozen-config", default="config/frozen.json")
    parser.add_argument("--mark-audited", action="store_true", help="Confirm manifests audited before freeze")
    parser.add_argument("--photos-status", choices=["pending", "audited"], default=None)
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1,
        help="Images per isolated Pass A / Pass B batch (use 8 on A100-80GB/G4 after running verify_batch_parity.py)",
    )
    args = parser.parse_args(argv)
    if args.batch_size < 1:
        raise ValueError("--batch-size must be >= 1")

    drive_root = _setup_colab_env()
    cfg_path = Path(args.config)
    frozen_path = Path(args.frozen_config)

    if args.stage == "splits":
        return run_stage_splits(cfg_path, drive_root, batch_size=args.batch_size)

    if args.stage == "freeze":
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        if args.mark_audited:
            cfg["manifests_audited"] = True
        if args.photos_status is not None:
            cfg["photos"]["status"] = args.photos_status
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        frozen = freeze_config(cfg_path, frozen_path)
        print(json.dumps({"frozen": True, "selected_policy": frozen["selected_policy"], "policy_hash": frozen["policy_hash"]}, indent=2))
        return 0

    if args.stage == "all":
        _ensure_phone_photos_present(frozen_path, drive_root)
        rc = subprocess.call(
            [
                sys.executable,
                "evaluate.py",
                "--config",
                str(frozen_path),
                "--suite",
                "all",
                "--fresh",
                "--batch-size",
                str(args.batch_size),
                "--out",
                "results/final",
            ]
        )
        _zip_bundle(
            Path("return_bundle_g4_final.zip"),
            [frozen_path, Path("results/final"), Path("paper_artifacts")],
            drive_root,
        )
        return rc

    if args.stage == "audit":
        rc = subprocess.call(
            [
                sys.executable,
                "evaluate.py",
                "--config",
                str(frozen_path),
                "--suite",
                "audit",
                "--fresh",
                "--batch-size",
                str(args.batch_size),
                "--out",
                "results/audit",
            ]
        )
        _zip_bundle(
            Path("return_bundle_g4_audit.zip"),
            [frozen_path, Path("results/audit"), Path("paper_artifacts")],
            drive_root,
        )
        return rc

    if args.stage == "repro":
        _ensure_phone_photos_present(frozen_path, drive_root)
        rc = subprocess.call(
            [
                sys.executable,
                "evaluate.py",
                "--config",
                str(frozen_path),
                "--suite",
                "all",
                "--fresh",
                "--batch-size",
                str(args.batch_size),
                "--out",
                "results/repro",
            ]
        )
        # Automatic case-by-case diff between results/final and results/repro
        final_dec = Path("results/final/decisions.jsonl")
        repro_dec = Path("results/repro/decisions.jsonl")
        diff_report: dict[str, Any] = {"compared": False}
        if final_dec.exists() and repro_dec.exists():
            f_map = {(d["suite"], d["case_id"], d["policy"]): d for d in (json.loads(ln) for ln in final_dec.read_text().splitlines() if ln.strip())}
            r_map = {(d["suite"], d["case_id"], d["policy"]): d for d in (json.loads(ln) for ln in repro_dec.read_text().splitlines() if ln.strip())}
            diffs = []
            for k in sorted(set(f_map.keys()) | set(r_map.keys())):
                if f_map.get(k) != r_map.get(k):
                    diffs.append({"key": list(k), "final": f_map.get(k), "repro": r_map.get(k)})
            diff_report = {
                "compared": True,
                "total_pairs": len(f_map),
                "n_differences": len(diffs),
                "exact_reproduction": (len(diffs) == 0),
                "sample_diffs": diffs[:20],
            }
            Path("results/repro/repro_diff_report.json").write_text(json.dumps(diff_report, indent=2) + "\n", encoding="utf-8")
            print("\n=== REPRODUCTION DIFF REPORT ===")
            print(json.dumps(diff_report, indent=2))
        _zip_bundle(
            Path("return_bundle_g4_repro.zip"),
            [frozen_path, Path("results/repro"), Path("paper_artifacts")],
            drive_root,
        )
        return rc

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
