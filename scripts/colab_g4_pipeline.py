"""Drive-backed development, freeze, evaluation and independent export comparison."""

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


from patramguard.colab import setup_drive
from patramguard.integrity import (checked_split, reader_config, validate_frozen, validate_development,
                                   validate_split_inputs, put_new, runtime_hashes)


def _render_split_case(c: dict[str, Any], idx: int) -> tuple[Any, dict[str, Any]]:
    rng = random.Random(int(c["case_seed"]))
    conflict_kind = "none"
    if c["variant"] == "conflict":
        conflict_kind = "competing" if (idx % 3 == 0) else "arithmetic"
    cap_effects = ("blur", "skew", "photocopy", "handwriting", "prompt_injection")
    cap_eff = c.get("capture_effect", cap_effects[idx % 5] if c["variant"] == "capture_distraction" else "none")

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
    run: RunArchiver,
    *,
    batch_size: int = 1,
) -> list[dict[str, Any]]:
    if split_name not in ("fit", "threshold", "compare"):
        raise ValueError("Audit data is not a development input")
    split_data = checked_split(cfg, split_name)
    cases = split_data["cases"]
    direct_fmt = cfg["pilot"]["selected_direct_format"]
    rows_fmt = cfg["pilot"]["selected_rows_format"]
    run_sig = sha256_json(
        {
            "model": cfg["model"], "batch_size": batch_size, "source": runtime_hashes(),
            "gpu": reader._torch.cuda.get_device_name(0),
            "direct_fmt": direct_fmt,
            "rows_fmt": rows_fmt,
            "prompt_hashes": all_prompt_hashes(),
            "manifest_hash": split_data["manifest_hash"],
        }
    )

    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ckpt_file = ckpt_dir / f"{split_name}_{run_sig}.jsonl"

    completed: dict[str, dict[str, Any]] = {}
    if ckpt_file.exists():
        for ln in ckpt_file.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            rec = json.loads(ln)
            if rec.get("run_sig") == run_sig:
                if rec["case_id"] in completed:
                    raise ValueError("Duplicate checkpoint")
                completed[rec["case_id"]] = rec
        print(f"[{split_name}] Resumed {len(completed)}/{len(cases)} matching checkpointed cases from {ckpt_file}", flush=True)

    if not completed.keys() <= {c["case_id"] for c in cases}:
        raise ValueError("Foreign checkpoint")
    for idx, c in enumerate(cases):
        previous = completed.get(c["case_id"])
        if previous:
            img, ref = _render_split_case(c, idx)
            pix = project_pixel_only({"image": img}, "invoice_payable")
            if (previous["image_sha256"] != pix.image_hash or previous["reference"] != ref
                    or previous["task"] != pix.task or previous["run_sig"] != run_sig):
                raise ValueError("Cached split input changed")
            run.accounting.counts["cached_trace_reuses"] += 2
            run.checkpoint({"case_id": c["case_id"], "cached": True, "source_run": previous["run_id"]})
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
            for (idx, c), (_, ref), pix, trace in zip(chunk, rendered, pixes, traces, strict=True):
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
                    "run_sig": run_sig, "run_id": run.run_id, "reader": "patram",
                    "task": pix.task, "image_sha256": pix.image_hash, "manifest_hash": split_data["manifest_hash"],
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
                run.record_case(split_name, cid, trace, {"B3": b3}, reference=ref)
                f.write(json.dumps(rec, default=str) + "\n")
                f.flush()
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

    rows = [completed[c["case_id"]] for c in cases]
    validate_split_inputs(cfg, split_name, rows)
    return rows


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
                    for c in m["captures"]:
                        path = Path(c["image_path"])
                        if path.exists():
                            continue
                        if not path.resolve().is_relative_to((REPO_ROOT / "work").resolve()):
                            raise ValueError("Invalid photo destination")
                        info = zf.getinfo(path.as_posix())
                        if info.file_size > 25 * 1024 * 1024:
                            raise ValueError("Oversized photo")
                        data = zf.read(info)
                        from patramguard.archive import sha256_bytes
                        if sha256_bytes(data) != c["file_sha256"]:
                            raise ValueError("Unexpected photo bytes")
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with path.open("xb") as out:
                            out.write(data)
                break
        else:
            folder_cand = drive_root / "phone_sanitised"
            if folder_cand.is_dir():
                dst = REPO_ROOT / "work" / "phone_sanitised"
                dst.mkdir(parents=True, exist_ok=True)
                for p in folder_cand.glob("*.png"):
                    if not (dst / p.name).exists():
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

    with RunArchiver(stage="splits", tag="read_splits", reader="patram") as run:
        run.configure(cfg_path, cfg)
        validate_development(cfg)
        reader = PatramReader(reader_config(cfg))
        run.accounting.attach(reader)
        root = Path("work") / run.run_id
        root.mkdir(parents=True, exist_ok=False)
        rows = [_run_checkpointed_split(name, cfg, reader, ckpt_dir, run, batch_size=batch_size)
                for name in ("fit", "threshold", "compare")]
        fit_rows, thr_rows, cmp_rows = rows
        run.finalize(metrics={"counts": list(map(len, rows))}, log_milestone=True,
                     note="Completed development partitions. Cache uses recorded separately.")

    # 2. Fit B3R (both with token logprobs and non-token ablation for paper!)
    fit_acc = [r for r in fit_rows if r["b3_status"] == "accept"]
    fit_feats = [r["features"] for r in fit_acc]
    fit_labels = [int(r["is_wrong"]) for r in fit_acc]
    fit_m_hash = json.loads(Path(cfg["manifests"]["fit"]).read_text(encoding="utf-8"))["manifest_hash"]

    with RunArchiver(stage="fit", tag="b3r_fit", reader="patram", scientific_status="dev") as arch_fit:
        arch_fit.configure(cfg_path, cfg)
        art_tok = fit_risk_model(fit_feats, fit_labels, fit_manifest_hash=fit_m_hash, include_token_features=True)
        art_notok = fit_risk_model(fit_feats, fit_labels, fit_manifest_hash=fit_m_hash, include_token_features=False)
        model_path = root / "risk_model.json"
        art_tok.save(model_path)
        notok_path = root / "risk_model_notoken_ablation.json"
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
    with RunArchiver(stage="threshold", tag="b3r_sweep", reader="patram", scientific_status="dev") as arch_thr:
        arch_thr.configure(cfg_path, cfg)
        thr_acc = [r for r in thr_rows if r["b3_status"] == "accept"]
        thr_r = sum(1 for r in thr_rows if r["b3_status"] == "review")
        thr_u = sum(1 for r in thr_rows if r["b3_status"] == "abstain")
        b3_cov_thr = len(thr_acc) / len(thr_rows) if thr_rows else 0.0
        selected_thr_pt = None
        thr_payload: dict[str, Any] = {"available": False, "b3_coverage": b3_cov_thr}

        if art_tok.available and thr_acc:
            scores_tok = [art_tok.required_score(r["features"]) for r in thr_acc]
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

        thr_out_path = root / "risk_threshold.json"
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
    with RunArchiver(stage="select", tag="compare_200", reader="patram", scientific_status="dev") as arch_sel:
        arch_sel.configure(cfg_path, cfg)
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
                    sc = art_tok.required_score(r["features"])
                    if sc > cutoff:
                        dec["status"] = "review"
                        dec["answer"] = None
                        dec["reason_code"] = "RISK_THRESHOLD"
                cmp_b3r_recs.append({"case_id": r["case_id"], "decision": dec, "reference": r["reference"], "standalone_calls": 2, "standalone_latency_sec": r["standalone_latency_sec"]})
            b3r_cmp_stats = score_policy_records(cmp_b3r_recs, strict_role=True)
            summaries["B3R"] = {"available": True, **{k: v for k, v in b3r_cmp_stats.items() if k != "wrong_approvals_detail"}}
        else:
            summaries["B3R"] = {"available": False, "unavailable_reason": thr_payload.get("reason") or "No threshold met <=1% error and <=5pp coverage loss"}

        put_new(root / "comparison.json", {
            "split": "compare", "summaries": summaries,
            "cases": [{k: r[k] for k in ("case_id", "base_id", "split", "manifest_hash", "reader")} for r in cmp_rows],
        })
        sel_result = select_preferred_policy(summaries)
        sel_result["selection_hash"] = sha256_json(sel_result)
        sel_path = root / "selection.json"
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

    # Save a new candidate config without modifying the input.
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
    put_new(root / "candidate.json", cfg)
    print(f"Candidate config: {root}/candidate.json")

    print("\n=== STAGE SPLITS COMPLETE ===")
    print(json.dumps({"selected_policy": sel_result["selected_policy"], "reason": sel_result["reason"], "b3r_enabled": b3r_qualified}, indent=2))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PatramGuard Colab G4/L4 execution pipeline")
    parser.add_argument("--stage", required=True, choices=["splits", "freeze", "public", "all", "audit", "repro"])
    parser.add_argument("--config", default="config/dev.json")
    parser.add_argument("--frozen-config", default="work/v2.json")
    parser.add_argument("--baseline", type=Path, help="Prior successful v2 output for repro")
    parser.add_argument("--public", action="store_true", help="Freeze without the private photos")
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

    drive_root = setup_drive()
    cfg_path = Path(args.config)
    frozen_path = Path(args.frozen_config)
    if args.stage == "splits":
        return run_stage_splits(cfg_path, drive_root, batch_size=args.batch_size)
    if args.stage == "freeze":
        cfg = json.loads(cfg_path.read_text())
        if args.mark_audited:
            cfg["manifests_audited"] = True
        if args.photos_status is not None:
            cfg["photos"]["status"] = args.photos_status
        with RunArchiver(stage="select", tag="freeze", reader="patram") as run:
            candidate = run.local_trace_dir / "candidate.json"
            put_new(candidate, cfg)
            frozen = freeze_config(candidate, frozen_path, public=args.public)
            run.configure(frozen_path, frozen)
            run.copy_into_artifacts(frozen_path)
            run.finalize(metrics={"policy_hash": frozen["policy_hash"]}, log_milestone=True)
        return 0

    cfg = json.loads(frozen_path.read_text())
    validate_frozen(cfg)
    suite = args.stage
    if suite == "repro":
        from patramguard.repro import read_export
        if not args.baseline:
            parser.error("--baseline is required to reproduce a completed run")
        manifest, _, _ = read_export(args.baseline)
        if manifest["config_sha256"] != sha256_file(frozen_path) or manifest["batch_size"] != args.batch_size:
            raise ValueError("Baseline config or batch size differs")
        suite = manifest["suite"]
    if suite == "all":
        _ensure_phone_photos_present(frozen_path, drive_root)
    from uuid import uuid4
    out = Path("work") / f"{args.stage}_{uuid4().hex}"
    rc = subprocess.call([sys.executable, "evaluate.py", "--config", str(frozen_path),
                          "--suite", suite, "--fresh", "--batch-size", str(args.batch_size), "--out", str(out)])
    if rc:
        return rc
    print(f"Saved {suite} results to {out}")
    if args.stage == "repro":
        return subprocess.call([sys.executable, "-m", "patramguard.repro", str(args.baseline), str(out)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
