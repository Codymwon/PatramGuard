"""One-command reproducible evaluator for PatramGuard (smoke, pilot, core, roles, photos, all, audit)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from patramguard.archive import RunArchiver, sha256_file, sha256_json
from patramguard.audit import evaluate_locked_audit
from patramguard.contracts import DirectFormat, Policy, RowsFormat, Task, parse_direct_response, parse_rows_response
from patramguard.data import (
    BLUR_RADIUS,
    load_hyperbots_invoices,
    load_sroie_receipts,
    make_paired_blur_copy,
    project_pixel_only,
)
from patramguard.evidence import EvidenceSpec
from patramguard.metrics import (
    compute_paired_policy_comparison,
    generate_tradeoff_and_risk_plots,
    is_decision_correct,
    score_policy_records,
    score_role_swap_pairs,
    write_csv_rows,
)
from patramguard.photos import validate_photos_manifest
from patramguard.pipeline import evaluate_policies_for_image
from patramguard.readers.fixture import FixtureReader, build_default_smoke_fixtures
from patramguard.readers.image_io import image_sha256, load_sanitized_image
from patramguard.risk import RiskModelArtifact
from patramguard.stress import (
    build_smoke_specs,
    generate_dev_and_pilot_specs,
    generate_stress_specs,
    render_invoice,
)


def _run_smoke_suite(out_dir: Path, archiver: RunArchiver) -> tuple[dict[str, Any], int]:
    """Run zero-network deterministic T01–T05 smoke evaluation (3 accept, 1 review, 1 abstain on B3)."""
    reader = FixtureReader(direct_format="json", rows_format="json")
    entries = build_default_smoke_fixtures()
    specs = build_smoke_specs()

    policies: list[Policy] = ["B0", "B1", "B2", "B3"]
    all_records_by_pol: dict[Policy, list[dict[str, Any]]] = {p: [] for p in policies}
    decisions_jsonl: list[dict[str, Any]] = []

    for spec in specs:
        img, _ = render_invoice(spec)
        reader.register(img, entries[spec.case_id])
        # Enforce pixel-only allowlist even on smoke suite
        pix = project_pixel_only({"image": img, "labels": "SENTINEL", "expected_action": spec.expected_action}, "invoice_payable")
        decs, trace, _, _ = evaluate_policies_for_image(pix.image, pix.task, reader, policies)
        ref = {
            "expected_action": spec.expected_action,
            "expected_role": spec.expected_role,
            "amount_or_null": spec.amount_or_null,
        }
        for p in policies:
            dec_dict = decs[p].to_public_dict()
            st_calls = 1 if p == "B0" else 2
            st_lat = trace.latency_direct_sec if p == "B0" else (trace.latency_direct_sec + trace.latency_rows_sec)
            rec = {
                "suite": "smoke",
                "case_id": spec.case_id,
                "policy": p,
                "decision": dec_dict,
                "reference": ref,
                "standalone_calls": st_calls,
                "standalone_latency_sec": st_lat,
            }
            all_records_by_pol[p].append(rec)
            decisions_jsonl.append({"suite": "smoke", "case_id": spec.case_id, **dec_dict})

    metrics_by_pol = {p: score_policy_records(all_records_by_pol[p], strict_role=True) for p in policies}
    b3_m = metrics_by_pol["B3"]
    assert b3_m["C"] == 3 and b3_m["W"] == 0 and b3_m["R"] == 1 and b3_m["U"] == 1, (
        f"Smoke B3 expected C=3, W=0, R=1, U=1; got {b3_m}"
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    summary_rows = [
        {"suite": "smoke", "policy": p, **{k: v for k, v in m.items() if k not in ("wrong_approvals_detail", "amount_only")}}
        for p, m in metrics_by_pol.items()
    ]
    paired_b0_b3 = compute_paired_policy_comparison(all_records_by_pol["B0"], all_records_by_pol["B3"])
    metrics_payload = {
        "reader": "fixture",
        "disclaimer": "Simulated readings · software test only",
        "suites": {"smoke": metrics_by_pol},
        "paired_b0_vs_b3": {"smoke": paired_b0_b3},
    }

    (out_dir / "metrics.json").write_text(json.dumps(metrics_payload, indent=2) + "\n", encoding="utf-8")
    (out_dir / "decisions.jsonl").write_text(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in decisions_jsonl) + "\n", encoding="utf-8"
    )
    write_csv_rows(out_dir / "policy_delta.csv", summary_rows)
    write_csv_rows(out_dir / "failures.csv", [f for m in metrics_by_pol.values() for f in m["wrong_approvals_detail"]])
    write_csv_rows(
        out_dir / "paired_transitions.csv",
        [{"suite": "smoke", "transition": k, "count": v} for k, v in paired_b0_b3["transitions"].items()],
    )
    plots = generate_tradeoff_and_risk_plots(summary_rows, out_dir, title_suffix=" [FIXTURE]")

    manifest = {
        "suite": "smoke",
        "reader": "fixture",
        "run_id": archiver.run_id,
        "expected_cases": 5,
        "actual_cases": len(specs),
        "policies": policies,
        "plots": plots,
    }
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Copy all outputs into paper_artifacts archive
    for p_file in sorted(out_dir.glob("*")):
        if p_file.is_file():
            archiver.copy_into_artifacts(p_file)

    return metrics_payload, 0


def _compare_ordered_rows(
    pred_rows: Sequence[Any],
    gold_rows: Sequence[Any],
) -> dict[str, Any]:
    """Compare ordered Pass B transcript rows against synthetic dev ground truth."""
    from patramguard.money import parse_money
    from patramguard.roles import classify_label

    dropped = 0
    lost_signs = 0
    exact_matches = 0
    used_pred: set[int] = set()

    for gr in gold_rows:
        g_role = classify_label(gr.label).role
        g_pm = None if gr.obscured else parse_money(gr.value_text)
        g_neg = bool(g_pm and g_pm.is_explicitly_negative)
        found_idx = None
        for idx, pr in enumerate(pred_rows):
            if idx in used_pred:
                continue
            p_role = classify_label(pr.label).role
            if p_role != g_role:
                continue
            if gr.obscured:
                if not pr.legible or pr.value_text is None:
                    found_idx = idx
                    exact_matches += 1
                    break
            else:
                p_pm = parse_money(pr.value_text) if (pr.legible and pr.value_text) else None
                if p_pm and g_pm and p_pm.magnitude == g_pm.magnitude:
                    found_idx = idx
                    if g_neg and not p_pm.is_explicitly_negative:
                        lost_signs += 1
                    else:
                        exact_matches += 1
                    break
        if found_idx is not None:
            used_pred.add(found_idx)
        else:
            dropped += 1

    invented = max(0, len(pred_rows) - len(used_pred))
    exact_seq = (
        dropped == 0
        and invented == 0
        and lost_signs == 0
        and exact_matches == len(gold_rows)
    )
    return {
        "exact_row_matches": exact_matches,
        "exact_sequence_match": exact_seq,
        "dropped_rows": dropped,
        "invented_rows": invented,
        "lost_signs": lost_signs,
    }


def _run_pilot_suite(
    cfg: dict[str, Any],
    out_dir: Path,
    archiver: RunArchiver,
    reader: Any | None = None,
) -> tuple[dict[str, Any], int]:
    """Run 4-way output-format pilot on 10 development-only pages (40 Patram calls)."""
    from patramguard.readers.patram import PatramConfig, PatramReader
    from patramguard.verify import decide

    revision = os.environ.get("PATRAM_REVISION") or cfg.get("model", {}).get("revision", "")
    model_id = cfg.get("model", {}).get("model_id", "bharatgenai/Patram1.5-7B")
    pilot_specs = [s for s in generate_dev_and_pilot_specs() if s.metadata.get("in_format_pilot")]
    assert len(pilot_specs) == 10

    if reader is None:
        reader = PatramReader(PatramConfig(model_id=model_id, revision=revision, direct_format="plain", rows_format="table"))
    results_a: dict[str, list[dict[str, Any]]] = {"plain": [], "json": []}
    results_b: dict[str, list[dict[str, Any]]] = {"table": [], "json": []}
    parsed_a_cache: dict[tuple[str, str], Any] = {}
    parsed_b_cache: dict[tuple[str, str], Any] = {}

    for spec in pilot_specs:
        img, _ = render_invoice(spec)
        pix = project_pixel_only({"image": img}, "invoice_payable")
        ref = {
            "expected_action": spec.expected_action,
            "expected_role": spec.expected_role,
            "amount_or_null": spec.amount_or_null,
        }

        for fmt_a in ("plain", "json"):
            reader.config.direct_format = fmt_a  # type: ignore[assignment]
            raw = reader.direct(pix.image, "invoice_payable")
            parsed = parse_direct_response(raw, "invoice_payable", fmt=fmt_a)  # type: ignore[arg-type]
            lp_mean, lp_min = (None, None)
            if parsed.state == "found" and parsed.value_text:
                lp_mean, lp_min = reader.align_last_direct_substring(parsed.value_text)
            cm = reader.last_call_metrics
            parsed_a_cache[(spec.case_id, fmt_a)] = parsed
            dec = decide("invoice_payable", parsed, None, "B0")
            ok, cause = is_decision_correct(dec.to_public_dict(), ref, strict_role=True)
            rec = {
                "case_id": spec.case_id,
                "expected_action": spec.expected_action,
                "expected_amount": spec.amount_or_null,
                "format": fmt_a,
                "raw_output": raw,
                "status": dec.status,
                "predicted_amount": dec.answer.amount if dec.answer else None,
                "predicted_role": dec.answer.role if dec.answer else None,
                "correct": ok,
                "cause": cause,
                "parse_error": parsed.parse_error,
                "latency_sec": cm.latency_sec if cm else None,
                "output_tokens": cm.output_tokens if cm else None,
                "token_scores_available": cm.token_scores_available if cm else False,
                "aligned_amount_logprob_mean": lp_mean,
                "aligned_amount_logprob_min": lp_min,
                "confidence": parsed.confidence,
                "reason": parsed.reason,
            }
            results_a[fmt_a].append(rec)
            archiver.append_local_trace("pilot_raw_a.jsonl", {"case_id": spec.case_id, "format": fmt_a, "raw": raw, "parsed": parsed.model_dump()})

        for fmt_b in ("table", "json"):
            reader.config.rows_format = fmt_b  # type: ignore[assignment]
            raw_b = reader.rows(pix.image, "invoice_payable")
            cm_b = reader.last_call_metrics
            parsed_b = parse_rows_response(raw_b, fmt=fmt_b)  # type: ignore[arg-type]
            parsed_b_cache[(spec.case_id, fmt_b)] = parsed_b
            expected_n = len(spec.summary_rows)
            row_cmp = (
                _compare_ordered_rows(parsed_b.rows, spec.summary_rows)
                if parsed_b.parse_error is None
                else {
                    "exact_row_matches": 0,
                    "exact_sequence_match": False,
                    "dropped_rows": expected_n,
                    "invented_rows": 0,
                    "lost_signs": 0,
                }
            )
            rec_b = {
                "case_id": spec.case_id,
                "format": fmt_b,
                "raw_output": raw_b,
                "parse_error": parsed_b.parse_error,
                "n_rows_pred": len(parsed_b.rows),
                "n_rows_gold": expected_n,
                "row_count_match": (parsed_b.parse_error is None and len(parsed_b.rows) == expected_n),
                **row_cmp,
                "latency_sec": cm_b.latency_sec if cm_b else None,
                "output_tokens": cm_b.output_tokens if cm_b else None,
            }
            results_b[fmt_b].append(rec_b)
            archiver.append_local_trace("pilot_raw_b.jsonl", {"case_id": spec.case_id, "format": fmt_b, "raw": raw_b, "parsed": parsed_b.model_dump()})

    def _score_a(lst: list[dict[str, Any]]) -> tuple[int, int, int, int]:
        correct = sum(1 for x in lst if x["correct"])
        wrong_app = sum(1 for x in lst if x["status"] == "accept" and not x["correct"])
        parse_err = sum(1 for x in lst if x["parse_error"] is not None)
        pref_plain = 1 if (lst and lst[0]["format"] == "plain") else 0
        return (correct, -wrong_app, -parse_err, pref_plain)

    def _score_b(lst: list[dict[str, Any]]) -> tuple[int, int, int, int, int]:
        exact_seq = sum(1 for x in lst if x["exact_sequence_match"])
        exact_rows = sum(int(x["exact_row_matches"]) for x in lst)
        parse_err = sum(1 for x in lst if x["parse_error"] is not None)
        invented = sum(int(x["invented_rows"]) for x in lst)
        pref_table = 1 if (lst and lst[0]["format"] == "table") else 0
        return (exact_seq, exact_rows, -parse_err, -invented, pref_table)

    winner_a = "plain" if _score_a(results_a["plain"]) >= _score_a(results_a["json"]) else "json"
    winner_b = "table" if _score_b(results_b["table"]) >= _score_b(results_b["json"]) else "json"

    # End-to-end B3 dev diagnostic using winning (winner_a, winner_b)
    b3_diag: list[dict[str, Any]] = []
    for spec in pilot_specs:
        d_win = parsed_a_cache[(spec.case_id, winner_a)]
        r_win = parsed_b_cache[(spec.case_id, winner_b)]
        dec_b3 = decide("invoice_payable", d_win, r_win, "B3")
        ref = {"expected_action": spec.expected_action, "expected_role": spec.expected_role, "amount_or_null": spec.amount_or_null}
        ok3, cause3 = is_decision_correct(dec_b3.to_public_dict(), ref, strict_role=True)
        b3_diag.append(
            {
                "case_id": spec.case_id,
                "expected_action": spec.expected_action,
                "expected_amount": spec.amount_or_null,
                "b3_status": dec_b3.status,
                "b3_reason": dec_b3.reason_code,
                "b3_amount": dec_b3.answer.amount if dec_b3.answer else None,
                "b3_correct": ok3,
                "b3_cause": cause3,
                "equation": dec_b3.checks.equation,
            }
        )

    pilot_out = {
        "model_id": model_id,
        "revision": revision,
        "n_pages": 10,
        "total_calls": 40,
        "selected_direct_format": winner_a,
        "selected_rows_format": winner_b,
        "b0c_confidence_available": False,
        "b0c_unavailable_reason": cfg.get("b0c_unavailable_reason"),
        "token_logprob_alignment_count": sum(
            1 for x in results_a[winner_a] if x.get("aligned_amount_logprob_mean") is not None
        ),
        "prompt_hashes": reader._prompt_hashes,
        "direct_results": results_a,
        "rows_results": results_b,
        "b3_dev_diagnostic": b3_diag,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    p_path = out_dir / "pilot_results.json"
    p_path.write_text(json.dumps(pilot_out, indent=2) + "\n", encoding="utf-8")
    archiver.copy_into_artifacts(p_path)
    return pilot_out, 0


def _load_suite_cases(suite_name: str, cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load cases for a single benchmark suite with references separated."""
    if suite_name == "invoices":
        rev = cfg["datasets"]["hyperbots"]["revision"]
        return load_hyperbots_invoices(rev)
    if suite_name == "invoices_blur":
        rev = cfg["datasets"]["hyperbots"]["revision"]
        clean_recs, meta = load_hyperbots_invoices(rev)
        blur_recs = []
        for r in clean_recs:
            b_img = make_paired_blur_copy(r["image"], radius=float(cfg.get("blur_radius", BLUR_RADIUS)))
            blur_recs.append(
                {
                    "case_id": f"{r['case_id']}__blur",
                    "source_id": r["source_id"],
                    "image": b_img,
                    "image_sha256": image_sha256(b_img),
                    "task": "invoice_payable",
                    "reference": r["reference"],
                }
            )
        meta["blur_radius"] = float(cfg.get("blur_radius", BLUR_RADIUS))
        return blur_recs, meta
    if suite_name == "receipts":
        rev = cfg["datasets"]["sroie"]["revision"]
        return load_sroie_receipts(rev, n=100)
    if suite_name == "stress":
        seed = int(cfg.get("seed", 24122026))
        specs = generate_stress_specs(seed=seed)
        recs = []
        for s in specs:
            img, rinfo = render_invoice(s)
            recs.append(
                {
                    "case_id": s.case_id,
                    "base_id": s.base_id,
                    "layout_id": s.layout_id,
                    "image": img,
                    "image_sha256": rinfo["image_sha256"],
                    "task": "invoice_payable",
                    "reference": {
                        "expected_action": s.expected_action,
                        "expected_role": s.expected_role,
                        "amount_or_null": s.amount_or_null,
                        "case_type": s.case_type,
                        "variant": s.variant,
                        "metadata": s.metadata,
                    },
                }
            )
        return recs, {"suite": "stress", "seed": seed, "count": len(recs)}
    if suite_name == "roles":
        m_path = Path(cfg.get("manifests", {}).get("roles", "data/manifests/roles.json"))
        if not m_path.exists():
            raise FileNotFoundError(f"Role-swap manifest missing: {m_path}. Run patramguard.challenges --make-role-pairs first.")
        m = json.loads(m_path.read_text(encoding="utf-8"))
        recs = []
        for c in m["cases"]:
            img = load_sanitized_image(Path(c["image_path"]))
            recs.append(
                {
                    "case_id": c["case_id"],
                    "pair_id": c["pair_id"],
                    "image": img,
                    "image_sha256": image_sha256(img),
                    "task": "invoice_payable",
                    "reference": {
                        "expected_action": c["expected_action"],
                        "expected_role": c["expected_role"],
                        "amount_or_null": c["amount_or_null"],
                        "balance_is_larger": c["balance_is_larger"],
                    },
                }
            )
        return recs, {"suite": "roles", "manifest_hash": m.get("manifest_hash"), "pairs": m["pairs"]}
    if suite_name == "photos":
        m_path = Path(cfg.get("manifests", {}).get("photos", "data/manifests/photos.json"))
        validate_photos_manifest(m_path, declared=True)
        m = json.loads(m_path.read_text(encoding="utf-8"))
        recs = []
        for c in m["captures"]:
            img = load_sanitized_image(Path(c["image_path"]))
            recs.append(
                {
                    "case_id": c["case_id"],
                    "sheet_id": c["sheet_id"],
                    "view": c["view"],
                    "image": img,
                    "image_sha256": image_sha256(img),
                    "task": "invoice_payable",
                    "reference": {
                        "expected_action": c["expected_action"],
                        "expected_role": c["expected_role"],
                        "amount_or_null": c["amount_or_null"],
                        "intrinsically_unsafe": c["intrinsically_unsafe"],
                        "view": c["view"],
                        "sheet_id": c["sheet_id"],
                    },
                }
            )
        return recs, {"suite": "photos", "manifest_hash": m.get("manifest_hash")}
    raise ValueError(f"Unknown suite: {suite_name!r}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PatramGuard reproducible evaluation runner")
    parser.add_argument("--config", default=None, help="Path to config/dev.json or config/frozen.json")
    parser.add_argument(
        "--suite",
        required=True,
        choices=["smoke", "pilot", "invoices", "invoices_blur", "receipts", "stress", "core", "roles", "photos", "all", "audit"],
    )
    parser.add_argument("--reader", default="patram", choices=["patram", "fixture"])
    parser.add_argument("--out", required=True, help="Output directory")
    parser.add_argument("--fresh", action="store_true", help="Ignore caches and refuse to overwrite completed output dir")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    if args.fresh and (out_dir / "run_manifest.json").exists():
        print(
            f"Error: --fresh refuses to overwrite existing completed run at {out_dir}. Choose a new output path.",
            file=sys.stderr,
        )
        return 2

    # Strictly reject fixture reader for non-smoke suites
    if args.suite != "smoke" and args.reader == "fixture":
        print(
            f"Error: --reader fixture is strictly forbidden for suite '{args.suite}'. "
            "Use --reader patram with authorized model access.",
            file=sys.stderr,
        )
        return 2

    if args.suite == "smoke":
        archiver = RunArchiver(stage="smoke", tag="smoke_fixture", reader="fixture", scientific_status="dev")
        metrics_payload, rc = _run_smoke_suite(out_dir, archiver)
        archiver.finalize(
            exit_code=rc,
            run_status="complete" if rc == 0 else "failed",
            metrics=metrics_payload,
            note="Offline T01–T05 smoke evaluation (fixture mode: 3 accept, 1 review, 1 abstain on B3)",
            log_milestone=True,
        )
        print(json.dumps(metrics_payload["suites"]["smoke"]["B3"], indent=2))
        return rc

    if not args.config or not Path(args.config).exists():
        print(f"Error: --config is required and must exist for suite '{args.suite}'.", file=sys.stderr)
        return 2

    cfg_path = Path(args.config)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    if args.suite == "pilot":
        archiver = RunArchiver(stage="pilot", tag="fmt4way", reader="patram", scientific_status="dev")
        res, rc = _run_pilot_suite(cfg, out_dir, archiver)
        archiver.finalize(
            exit_code=rc,
            run_status="complete" if rc == 0 else "failed",
            metrics=res,
            config_info={"path": str(cfg_path), "sha256": sha256_file(cfg_path)},
            note="4-way prompt format pilot on 10 development pages (40 Patram calls)",
            log_milestone=True,
            inspect_torch=True,
        )
        print(json.dumps({"selected_direct_format": res["selected_direct_format"], "selected_rows_format": res["selected_rows_format"]}, indent=2))
        return rc

    # Benchmark suites & locked audit require real Patram and frozen config
    if args.suite in ("all", "audit") and not cfg.get("frozen", False):
        print(f"Error: suite '{args.suite}' requires a frozen configuration (run patramguard.freeze first).", file=sys.stderr)
        return 2

    from patramguard.readers.patram import PatramConfig, PatramReader

    revision = os.environ.get("PATRAM_REVISION") or cfg.get("model", {}).get("revision", "")
    direct_fmt: DirectFormat = cfg.get("pilot", {}).get("selected_direct_format", "json")
    rows_fmt: RowsFormat = cfg.get("pilot", {}).get("selected_rows_format", "json")

    reader = PatramReader(
        PatramConfig(
            model_id=cfg.get("model", {}).get("model_id", "bharatgenai/Patram1.5-7B"),
            revision=revision,
            direct_format=direct_fmt,
            rows_format=rows_fmt,
        )
    )

    stage = "audit" if args.suite == "audit" else "benchmark"
    sci_status = "frozen_primary" if cfg.get("frozen") else "dev"
    archiver = RunArchiver(stage=stage, tag=args.suite, reader="patram", scientific_status=sci_status)

    if args.suite == "audit":
        # Locked independent audit on single preselected policy
        sel_pol: Policy = cfg["selected_policy"]
        split_path = Path(cfg.get("manifests", {}).get("audit", "data/manifests/split_audit.json"))
        split_data = json.loads(split_path.read_text(encoding="utf-8"))
        # Render each audit case from deterministic seed on isolated audit layouts
        from patramguard.stress import _make_base_invoice_rows, InvoiceSpec
        import random

        risk_art = None
        if sel_pol in ("B3R", "B3ER") and cfg.get("risk_model_path"):
            risk_art = RiskModelArtifact.load(Path(cfg["risk_model_path"]))
        ev_spec = (
            EvidenceSpec(localisation_method=cfg.get("b3e", {}).get("method", "boxes"), direct_format=direct_fmt)
            if sel_pol in ("B3E", "B3ER")
            else None
        )

        audit_records: list[dict[str, Any]] = []
        for idx, c in enumerate(split_data["cases"]):
            rng = random.Random(int(c["case_seed"]))
            items, rows_spec, exp_act, vis, exp_role, amt_null, reason = _make_base_invoice_rows(
                rng,
                c["case_type"],
                idx,
                emphasize_wrong=(c["variant"] == "emphasis"),
                hide_target=(c["variant"] == "missing_evidence"),
                conflict_kind=("arithmetic" if c["variant"] == "conflict" else "none"),
            )
            inv_spec = InvoiceSpec(
                case_id=c["case_id"],
                base_id=c["base_id"],
                layout_id=c["layout_id"],
                supplier_name=f"Audit Supplier {idx + 1:03d}",
                supplier_city="India",
                supplier_gstin="29AAACA1111A1Z5",
                buyer_name="Audit Buyer",
                invoice_no=f"AUD/{idx + 1:04d}",
                invoice_date="25 Dec 2026",
                items=items,
                summary_rows=rows_spec,
                case_type=c["case_type"],
                variant=c["variant"],
                expected_action=exp_act,
                visible_target=vis,
                expected_role=exp_role,
                amount_or_null=amt_null,
                audit_reason=reason,
            )
            img, _ = render_invoice(inv_spec)
            pix = project_pixel_only({"image": img}, "invoice_payable")
            decs, trace, _, _ = evaluate_policies_for_image(
                pix.image,
                pix.task,
                reader,
                [sel_pol],
                direct_format=direct_fmt,
                rows_format=rows_fmt,
                evidence_spec=ev_spec,
                risk_scorer=risk_art,
                risk_threshold=cfg.get("risk_threshold"),
                policy_hash=cfg.get("policy_hash", "frozen"),
            )
            dec = decs[sel_pol].to_public_dict()
            ref = {"expected_action": exp_act, "expected_role": exp_role, "amount_or_null": amt_null}
            ok, _ = is_decision_correct(dec, ref, strict_role=True)
            audit_records.append(
                {
                    "case_id": c["case_id"],
                    "base_id": c["base_id"],
                    "status": dec["status"],
                    "correct": ok,
                }
            )
            archiver.append_local_trace("audit_traces.jsonl", {"case_id": c["case_id"], "decision": dec, "lat_a": trace.latency_direct_sec, "lat_b": trace.latency_rows_sec})

        audit_summary = evaluate_locked_audit(
            selected_policy=sel_pol,
            requested_policies=[sel_pol],
            policy_hash=cfg.get("policy_hash", ""),
            population_name="Synthetic isolated 500-invoice audit partition (generated layouts aud_layout_01..06)",
            independence_assumption="Independent base invoices from frozen generator; descriptive binomial interval for generated population",
            seen_ids_from_dev_or_test=set(),
            audit_case_records=audit_records,
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "audit.json").write_text(json.dumps(audit_summary, indent=2) + "\n", encoding="utf-8")
        archiver.copy_into_artifacts(out_dir / "audit.json")
        archiver.finalize(
            exit_code=0,
            run_status="complete",
            metrics=audit_summary,
            config_info={"path": str(cfg_path), "sha256": sha256_file(cfg_path)},
            note=f"Locked 500-invoice independent audit on single policy {sel_pol}",
            log_milestone=True,
            inspect_torch=True,
        )
        print(json.dumps(audit_summary, indent=2))
        return 0

    # Standard suites or 'core' / 'all'
    if args.suite == "core":
        target_suites = ["invoices", "invoices_blur", "receipts", "stress"]
    elif args.suite == "all":
        target_suites = ["invoices", "invoices_blur", "receipts", "stress", "roles"]
        if cfg.get("photos", {}).get("status") == "audited":
            target_suites.append("photos")
    else:
        target_suites = [args.suite]

    base_policies: list[Policy] = list(cfg.get("enabled_base_policies", ["B0", "B1", "B2", "B3"]))
    ext_policies: list[Policy] = list(cfg.get("enabled_advanced_policies", []))
    ev_spec = (
        EvidenceSpec(localisation_method=cfg.get("b3e", {}).get("method", "boxes"), direct_format=direct_fmt)
        if any(p in ("B3E", "B3ER") for p in ext_policies)
        else None
    )
    risk_art = (
        RiskModelArtifact.load(Path(cfg["risk_model_path"]))
        if (any(p in ("B3R", "B3ER") for p in ext_policies) and cfg.get("risk_model_path"))
        else None
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    all_metrics: dict[str, Any] = {}
    summary_rows: list[dict[str, Any]] = []
    all_failures: list[dict[str, Any]] = []
    all_decisions_jsonl: list[dict[str, Any]] = []
    ev_checks_jsonl: list[dict[str, Any]] = []
    role_pairs_rows: list[dict[str, Any]] = []

    for sname in target_suites:
        cases, smeta = _load_suite_cases(sname, cfg)
        pols_for_suite: list[Policy] = list(base_policies)
        if sname != "receipts":
            pols_for_suite.extend(ext_policies)
        recs_by_pol: dict[Policy, list[dict[str, Any]]] = {p: [] for p in pols_for_suite}
        strict = sname != "receipts"

        for rec in cases:
            pix = project_pixel_only({"image": rec["image"]}, rec["task"])
            decs, trace, ev_res, risk_res = evaluate_policies_for_image(
                pix.image,
                pix.task,
                reader,
                pols_for_suite,
                direct_format=direct_fmt,
                rows_format=rows_fmt,
                b0c_available=bool(cfg.get("b0c_available", False)),
                evidence_spec=ev_spec if sname != "receipts" else None,
                risk_scorer=risk_art if sname != "receipts" else None,
                risk_threshold=cfg.get("risk_threshold"),
                policy_hash=cfg.get("policy_hash", "dev"),
            )
            archiver.append_local_trace(
                f"raw_{sname}.jsonl",
                {
                    "case_id": rec["case_id"],
                    "direct_raw": trace.direct_raw,
                    "rows_raw": trace.rows_raw,
                    "lat_a": trace.latency_direct_sec,
                    "lat_b": trace.latency_rows_sec,
                },
            )
            if ev_res is not None:
                ev_checks_jsonl.append({"suite": sname, "case_id": rec["case_id"], **ev_res.model_dump()})
            for p in pols_for_suite:
                d_dict = decs[p].to_public_dict()
                st_calls = (1 if p in ("B0", "B0C") else 2) + decs[p].extra_calls
                st_lat = (
                    trace.latency_direct_sec
                    if p in ("B0", "B0C")
                    else (trace.latency_direct_sec + trace.latency_rows_sec + (sum(ev_res.stage_timings_sec.values()) if (ev_res and decs[p].extra_calls > 0) else 0.0))
                )
                recs_by_pol[p].append(
                    {
                        "suite": sname,
                        "case_id": rec["case_id"],
                        "policy": p,
                        "decision": d_dict,
                        "reference": rec["reference"],
                        "standalone_calls": st_calls,
                        "standalone_latency_sec": st_lat,
                    }
                )
                all_decisions_jsonl.append({"suite": sname, "case_id": rec["case_id"], **d_dict})

        suite_scores = {p: score_policy_records(recs_by_pol[p], strict_role=strict) for p in pols_for_suite}
        all_metrics[sname] = suite_scores
        for p, sc in suite_scores.items():
            summary_rows.append(
                {"suite": sname, "policy": p, **{k: v for k, v in sc.items() if k not in ("wrong_approvals_detail", "amount_only")}}
            )
            all_failures.extend({"suite": sname, **f} for f in sc["wrong_approvals_detail"])

        if sname == "roles" and "B3" in recs_by_pol:
            dec_map = {r["case_id"]: r["decision"] for r in recs_by_pol["B3"]}
            rp_score = score_role_swap_pairs(smeta["pairs"], dec_map)
            all_metrics["roles_paired_B3"] = {k: v for k, v in rp_score.items() if k != "per_pair_rows"}
            role_pairs_rows = rp_score["per_pair_rows"]

    (out_dir / "metrics.json").write_text(json.dumps(all_metrics, indent=2) + "\n", encoding="utf-8")
    (out_dir / "decisions.jsonl").write_text(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in all_decisions_jsonl) + "\n", encoding="utf-8"
    )
    (out_dir / "evidence_checks.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in ev_checks_jsonl) + "\n", encoding="utf-8"
    )
    write_csv_rows(out_dir / "policy_delta.csv", summary_rows)
    write_csv_rows(out_dir / "failures.csv", all_failures)
    write_csv_rows(out_dir / "role_pairs.csv", role_pairs_rows)
    generate_tradeoff_and_risk_plots(summary_rows, out_dir)
    manifest = {
        "suite": args.suite,
        "reader": "patram",
        "run_id": archiver.run_id,
        "target_suites": target_suites,
        "config_sha256": sha256_file(cfg_path),
    }
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for p_file in sorted(out_dir.glob("*")):
        if p_file.is_file():
            archiver.copy_into_artifacts(p_file)

    archiver.finalize(
        exit_code=0,
        run_status="complete",
        metrics=all_metrics,
        config_info={"path": str(cfg_path), "sha256": sha256_file(cfg_path)},
        note=f"Completed Patram evaluation for suite={args.suite}",
        log_milestone=True,
        inspect_torch=True,
    )
    print(json.dumps({s: {p: {k: v for k, v in m.items() if k in ("N", "C", "W", "A", "R", "U", "accepted_accuracy", "coverage", "review_share")} for p, m in d.items()} for s, d in all_metrics.items() if isinstance(d, dict) and "B3" in d}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
