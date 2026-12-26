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
from patramguard.integrity import (COUNTS, check_keys, reader_config, validate_cases,
                                   validate_frozen, validate_partitions)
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
    paired_cluster_bootstrap_ci,
    score_hyperbots_slices,
    score_policy_records,
    score_role_swap_pairs,
    score_stress_diagnostics,
    write_csv_rows,
)
from patramguard.photos import score_photo_retake_workflow, validate_photos_manifest
from patramguard.pipeline import evaluate_policies_for_image, run_base_reads_batch
from patramguard.readers.fixture import FixtureReader, build_default_smoke_fixtures
from patramguard.readers.image_io import image_sha256, load_sanitized_image
from patramguard.risk import RiskModelArtifact, compute_sharpness, sweep_risk_curve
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
        archiver.record_case("smoke", spec.case_id, trace, decs, reference=ref)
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
            decisions_jsonl.append({"reader": "fixture", "suite": "smoke", "case_id": spec.case_id, **dec_dict})

    metrics_by_pol = {p: score_policy_records(all_records_by_pol[p], strict_role=True) for p in policies}
    b3_m = metrics_by_pol["B3"]
    assert b3_m["C"] == 3 and b3_m["W"] == 0 and b3_m["R"] == 1 and b3_m["U"] == 1, (
        f"Smoke B3 expected C=3, W=0, R=1, U=1; got {b3_m}"
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    summary_rows = [
        {"reader": "fixture", "suite": "smoke", "policy": p, **{k: v for k, v in m.items() if k not in ("wrong_approvals_detail", "amount_only")}}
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
    write_csv_rows(out_dir / "failures.csv", [{"reader": "fixture", **f} for m in metrics_by_pol.values() for f in m["wrong_approvals_detail"]])
    write_csv_rows(
        out_dir / "paired_transitions.csv",
        [{"reader": "fixture", "suite": "smoke", "transition": k, "count": v} for k, v in paired_b0_b3["transitions"].items()],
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
    matched_indices = []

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
                    if g_neg != p_pm.is_explicitly_negative:
                        lost_signs += 1
                    else:
                        exact_matches += 1
                    break
        if found_idx is not None:
            used_pred.add(found_idx)
            matched_indices.append(found_idx)
        else:
            dropped += 1

    invented = max(0, len(pred_rows) - len(used_pred))
    exact_seq = (
        dropped == 0
        and invented == 0
        and matched_indices == sorted(matched_indices)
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

    revision = reader_config(cfg).revision
    model_id = cfg.get("model", {}).get("model_id", "bharatgenai/Patram1.5-7B")
    pilot_specs = [s for s in generate_dev_and_pilot_specs() if s.metadata.get("in_format_pilot")]
    assert len(pilot_specs) == 10

    if reader is None:
        reader = PatramReader(reader_config(cfg))
    archiver.accounting.attach(reader)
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
            if cm and cm.truncated:
                parsed.parse_error = "Truncated Pass A"
            parsed_a_cache[(spec.case_id, fmt_a)] = parsed
            dec = decide("invoice_payable", parsed, None, "B0")
            ok, cause = is_decision_correct(dec.to_public_dict(), ref, strict_role=True)
            rec = {
                "case_id": spec.case_id,
                "expected_action": spec.expected_action,
                "expected_amount": spec.amount_or_null,
                "format": fmt_a,
                "status": dec.status,
                "predicted_amount": dec.answer.amount if dec.answer else None,
                "predicted_role": dec.answer.role if dec.answer else None,
                "correct": ok,
                "cause": cause,
                "parse_error": "invalid" if parsed.parse_error else None,
                "latency_sec": cm.latency_sec if cm else None,
                "output_tokens": cm.output_tokens if cm else None,
                "token_scores_available": cm.token_scores_available if cm else False,
                "aligned_amount_logprob_mean": lp_mean,
                "aligned_amount_logprob_min": lp_min,
                "confidence": parsed.confidence,
            }
            results_a[fmt_a].append(rec)
            archiver.record_read("Pass A", spec.case_id, fmt_a, cm, parsed.parse_error is not None)
            archiver.append_local_trace("pilot_raw_a.jsonl", {"case_id": spec.case_id, "format": fmt_a, "raw": raw, "parsed": parsed.model_dump()})

        for fmt_b in ("table", "json"):
            reader.config.rows_format = fmt_b  # type: ignore[assignment]
            raw_b = reader.rows(pix.image, "invoice_payable")
            cm_b = reader.last_call_metrics
            parsed_b = parse_rows_response(raw_b, fmt=fmt_b)  # type: ignore[arg-type]
            if cm_b and cm_b.truncated:
                parsed_b.parse_error = "Truncated Pass B"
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
                "parse_error": "invalid" if parsed_b.parse_error else None,
                "n_rows_pred": len(parsed_b.rows),
                "n_rows_gold": expected_n,
                "row_count_match": (parsed_b.parse_error is None and len(parsed_b.rows) == expected_n),
                **row_cmp,
                "summary_cut_off": parsed_b.summary_cut_off,
                "latency_sec": cm_b.latency_sec if cm_b else None,
                "output_tokens": cm_b.output_tokens if cm_b else None,
            }
            results_b[fmt_b].append(rec_b)
            archiver.record_read("Pass B", spec.case_id, fmt_b, cm_b, parsed_b.parse_error is not None)
            archiver.append_local_trace("pilot_raw_b.jsonl", {"case_id": spec.case_id, "format": fmt_b, "raw": raw_b, "parsed": parsed_b.model_dump()})

    def _score_a(lst: list[dict[str, Any]]) -> tuple[int, int, int, int]:
        correct = sum(1 for x in lst if x["correct"])
        wrong_app = sum(1 for x in lst if x["status"] == "accept" and not x["correct"])
        parse_err = sum(1 for x in lst if x["parse_error"] is not None)
        pref_plain = 1 if (lst and lst[0]["format"] == "plain") else 0
        return (correct, -wrong_app, -parse_err, pref_plain)

    def _score_b(lst: list[dict[str, Any]]) -> tuple[int, int, int, int, int]:
        usable = [x for x in lst if not x["summary_cut_off"] and not x["parse_error"]]
        exact_seq = sum(1 for x in usable if x["exact_sequence_match"])
        exact_rows = sum(int(x["exact_row_matches"]) for x in usable)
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
        keys = json.loads(Path(cfg["manifests"]["receipt_keys"]).read_text())
        return load_sroie_receipts(rev, n=100, pinned_keys=keys)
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
        seed = int(cfg.get("seed", 24122026))
        from decimal import Decimal
        from patramguard.challenges import render_role_swap_pair

        m = json.loads(m_path.read_text(encoding="utf-8"))
        pinned_hash = m["manifest_hash"]
        if pinned_hash != sha256_json({k: v for k, v in m.items() if k != "manifest_hash"}):
            raise ValueError("Role manifest integrity failure")
        pairs = {pair["pair_id"]: (i, pair) for i, pair in enumerate(m["pairs"])}
        recs = []
        for c in m["cases"]:
            path = Path(c["image_path"])
            if path.is_file():
                img = load_sanitized_image(path)
            else:
                idx, pair = pairs[c["pair_id"]]
                a, b, _ = render_role_swap_pair(
                    pair_idx=idx, layout_id=pair["layout_id"], seed=seed,
                    invoice_total=Decimal(pair["invoice_total"]),
                    val_middle=Decimal(pair["middle_amount"]), val_bottom=Decimal(pair["bottom_amount"]))
                img = a if c["member"] == "A" else b
            if image_sha256(img) != c["image_sha256"]:
                raise ValueError("Role pixels differ from the pin. Check Pillow, FreeType, fonts and cache.")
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
        return recs, {
            "suite": "roles",
            "manifest_hash": pinned_hash,
            "pixel_hash_exact_match": True,
            "pairs": m["pairs"],
        }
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
    parser.add_argument("--config", default=None, help="Development config for pilot or separate frozen v2 config")
    parser.add_argument(
        "--suite",
        required=True,
        choices=["smoke", "pilot", "invoices", "invoices_blur", "receipts", "stress", "core", "public", "roles", "photos", "all", "audit"],
    )
    parser.add_argument("--reader", default="patram", choices=["patram", "fixture"])
    parser.add_argument("--out", help="New output directory, defaults to work/<run_id>")
    parser.add_argument("--fresh", action="store_true", help="Ignore caches and refuse to overwrite completed output dir")
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1,
        help="Images per isolated Pass A / Pass B batch (default: 1; use same value for final and repro)",
    )
    args = parser.parse_args(argv)
    if args.batch_size < 1:
        print("Error: --batch-size must be >= 1.", file=sys.stderr)
        return 2

    stage = {"smoke": "smoke", "pilot": "pilot", "audit": "audit"}.get(args.suite, "benchmark")
    kind = "fixture" if args.suite == "smoke" else args.reader
    status = "dev" if stage in ("pilot", "smoke") else "exploratory_post_hoc"
    try:
        with RunArchiver(stage=stage, tag=args.suite, reader=kind, scientific_status=status) as run:
            out_dir = Path(args.out) if args.out else Path("work") / run.run_id
            print(f"[evaluate] run={run.run_id} out={out_dir}")
            if out_dir.exists():
                raise FileExistsError("Refusing to reuse an output directory. Choose a new path.")
            out_dir.mkdir(parents=True, exist_ok=False)
            return _evaluate(args, out_dir, run)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        print(f"Evaluation stopped ({type(exc).__name__}). Check inputs and the run log.", file=sys.stderr)
        return 2


def _evaluate(args, out_dir, archiver):
    # Strictly reject fixture reader for non-smoke suites
    if args.suite != "smoke" and args.reader == "fixture":
        print(
            f"Error: --reader fixture is strictly forbidden for suite '{args.suite}'. "
            "Use --reader patram with authorized model access.",
            file=sys.stderr,
        )
        return 2

    if args.suite == "smoke":
        archiver.model_info.update(expected_cases=5, actual_cases=5, live_inference=False)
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

    archiver.configure(cfg_path, cfg)
    if args.suite == "pilot":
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

    from patramguard.readers.patram import PatramReader

    validate_frozen(cfg)
    seen = validate_partitions(cfg, new_audit=args.suite == "audit")
    if args.suite in ("photos", "all"):
        if cfg["photos"]["status"] != "audited":
            raise ValueError("Use --suite public for the explicit 620-request profile")
        photo_info = validate_photos_manifest(Path(cfg["manifests"]["photos"]), declared=True)
        if photo_info["n_photos"] != cfg["photos"]["n_photos"]:
            raise ValueError("Photo count mismatch")
    model = reader_config(cfg)
    direct_fmt, rows_fmt = model.direct_format, model.rows_format
    reader = None
    if args.suite == "audit":
        reader = PatramReader(model)
        archiver.accounting.attach(reader)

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
        audit_cases = split_data["cases"]
        total_audit = len(audit_cases)
        eff_batch = max(1, int(args.batch_size))
        need_rows_audit = sel_pol not in ("B0", "B0C")
        last_logged = 0
        for start in range(0, total_audit, eff_batch):
            chunk = [(idx, audit_cases[idx]) for idx in range(start, min(start + eff_batch, total_audit))]
            pixes = []
            refs = []
            for idx, c in chunk:
                rng = random.Random(int(c["case_seed"]))
                conflict_kind = "none"
                if c["variant"] == "conflict":
                    conflict_kind = "competing" if (idx % 3 == 0) else "arithmetic"
                cap_eff = c["capture_effect"]
                items, rows_spec, exp_act, vis, exp_role, amt_null, reason = _make_base_invoice_rows(
                    rng,
                    c["case_type"],
                    idx,
                    emphasize_wrong=(c["variant"] == "emphasis"),
                    hide_target=(c["variant"] == "missing_evidence"),
                    conflict_kind=conflict_kind,  # type: ignore[arg-type]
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
                    capture_effect=cap_eff,  # type: ignore[arg-type]
                )
                img, _ = render_invoice(inv_spec)
                pixes.append(project_pixel_only({"image": img}, "invoice_payable"))
                refs.append({"expected_action": exp_act, "expected_role": exp_role, "amount_or_null": amt_null})

            traces = run_base_reads_batch(
                [p.image for p in pixes],
                ["invoice_payable"] * len(chunk),
                reader,
                direct_format=direct_fmt,
                rows_format=rows_fmt,
                need_rows=need_rows_audit,
            )
            for (_, c), pix, ref, trace in zip(chunk, pixes, refs, traces, strict=True):
                decs, _, ev, _ = evaluate_policies_for_image(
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
                    existing_trace=trace,
                )
                archiver.record_case("audit", c["case_id"], trace, decs, ev, ref)
                dec = decs[sel_pol].to_public_dict()
                ok, _ = is_decision_correct(dec, ref, strict_role=True)
                audit_records.append(
                    {
                        "case_id": c["case_id"],
                        "base_id": c["base_id"],
                        "status": dec["status"],
                        "correct": ok, "reason_code": dec["reason_code"],
                        "decision": dec, "reference": ref,
                    }
                )
                archiver.append_local_trace(
                    "audit_traces.jsonl",
                    {
                        "case_id": c["case_id"],
                        "decision": dec,
                        "lat_a": trace.latency_direct_sec,
                        "lat_b": trace.latency_rows_sec,
                        "batch_size": trace.token_stats.get("batch_size", 1),
                    },
                )
            done_n = len(audit_records)
            if (done_n - last_logged) >= 25 or done_n == total_audit:
                last_logged = done_n
                c_so_far = sum(1 for r in audit_records if r["status"] == "accept" and r["correct"])
                w_so_far = sum(1 for r in audit_records if r["status"] == "accept" and not r["correct"])
                print(f"  [audit] {done_n}/{total_audit} done (bs={eff_batch}, C={c_so_far}, W={w_so_far})", flush=True)

        validate_frozen(cfg)
        if len(audit_records) != total_audit or {r["case_id"] for r in audit_records} != {r["case_id"] for r in audit_cases}:
            raise ValueError("Incomplete audit")
        audit_summary = evaluate_locked_audit(
            selected_policy=sel_pol,
            requested_policies=[sel_pol],
            policy_hash=cfg.get("policy_hash", ""),
            population_name="Versioned synthetic 500-invoice audit partition",
            independence_assumption="Independent base invoices from frozen generator; descriptive binomial interval for generated population",
            seen_ids_from_dev_or_test=seen,
            audit_case_records=audit_records,
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        archiver.model_info.update(expected_cases=total_audit, actual_cases=len(audit_records))
        audit_summary["amount_only"] = score_policy_records(audit_records)["amount_only"]
        (out_dir / "audit.json").write_text(json.dumps(audit_summary, indent=2) + "\n", encoding="utf-8")
        archiver.copy_into_artifacts(out_dir / "audit.json")
        archiver.finalize(
            exit_code=0,
            run_status="complete",
            metrics=audit_summary,
            config_info={"path": str(cfg_path), "sha256": sha256_file(cfg_path)},
            cost_latency={
                "batch_size": eff_batch,
                "latency_accounting": "batch_amortized" if eff_batch > 1 else "single_request",
            },
            note=f"Locked 500-invoice independent audit on single policy {sel_pol} (batch_size={eff_batch})",
            log_milestone=True,
            inspect_torch=True,
        )
        print(json.dumps(audit_summary, indent=2))
        return 0

    # Standard suites or 'core' / 'all'
    if args.suite == "core":
        target_suites = ["invoices", "invoices_blur", "receipts", "stress"]
    elif args.suite in ("all", "public"):
        target_suites = ["invoices", "invoices_blur", "receipts", "stress", "roles"]
        if args.suite == "all":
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
    suite_metas: dict[str, Any] = {}
    summary_rows: list[dict[str, Any]] = []
    all_failures: list[dict[str, Any]] = []
    all_decisions_jsonl: list[dict[str, Any]] = []
    ev_checks_jsonl: list[dict[str, Any]] = []
    role_pairs_rows: list[dict[str, Any]] = []
    photo_pairs_rows: list[dict[str, Any]] = []
    paired_transition_rows: list[dict[str, Any]] = []
    risk_curve_rows: list[dict[str, Any]] = []
    saved_suite_records: dict[str, dict[Policy, list[dict[str, Any]]]] = {}
    total_raw_calls = 0

    expected_keys = set()
    expected_counts = {s: COUNTS[s] if s in COUNTS else cfg["photos"]["n_photos"] for s in target_suites}
    archiver.model_info.update(expected_counts=expected_counts, actual_counts={})
    # Check the local role cache before loading the model or external datasets.
    role_data = _load_suite_cases("roles", cfg) if "roles" in target_suites else None
    if role_data:
        validate_cases("roles", role_data[0], COUNTS["roles"])
    for sname in target_suites:
        cases, smeta = role_data if sname == "roles" else _load_suite_cases(sname, cfg)
        validate_cases(sname, cases, expected_counts[sname])
        archiver.model_info["actual_counts"][sname] = len(cases)
        smeta["input_digest"] = sha256_json([(r["case_id"], r["image_sha256"], r["task"]) for r in cases])
        if reader is None:
            reader = PatramReader(model)
            archiver.accounting.attach(reader)
        suite_metas[sname] = {k: v for k, v in smeta.items() if k != "pairs"}
        pols_for_suite: list[Policy] = list(base_policies)
        if sname != "receipts":
            pols_for_suite.extend(ext_policies)
        expected_keys.update((sname, c["case_id"], p) for c in cases for p in pols_for_suite)
        recs_by_pol: dict[Policy, list[dict[str, Any]]] = {p: [] for p in pols_for_suite}
        b3_risk_points: list[tuple[float, float, int]] = []
        strict = sname != "receipts"

        eff_batch = max(1, int(args.batch_size))
        need_rows_suite = any(p not in ("B0", "B0C") for p in pols_for_suite)
        print(f"[evaluate] Starting suite={sname} (N={len(cases)}, bs={eff_batch}, policies={pols_for_suite})", flush=True)
        done_c = 0
        last_logged_c = 0
        for start in range(0, len(cases), eff_batch):
            chunk_recs = cases[start : start + eff_batch]
            pixes = [project_pixel_only({"image": rec["image"]}, rec["task"]) for rec in chunk_recs]
            if any(c["image_sha256"] != pix.image_hash for c, pix in zip(chunk_recs, pixes, strict=True)):
                raise ValueError("Source pixels changed")
            traces = run_base_reads_batch(
                [p.image for p in pixes],
                [p.task for p in pixes],
                reader,
                direct_format=direct_fmt,
                rows_format=rows_fmt,
                need_rows=need_rows_suite,
            )
            for rec, pix, trace in zip(chunk_recs, pixes, traces, strict=True):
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
                    existing_trace=trace,
                )
                total_raw_calls += trace.raw_calls + (ev_res.raw_calls if ev_res else 0)
                archiver.record_case(sname, rec["case_id"], trace, decs, ev_res, rec["reference"])
                if ev_res is not None:
                    ev_checks_jsonl.append({"suite": sname, "case_id": rec["case_id"],
                                            "passed": ev_res.passed, "reason": ev_res.reason_code})

                # Collect B3R risk-curve & sharpness-baseline data on B3-accepted invoices
                if sname != "receipts" and "B3" in decs and decs["B3"].status == "accept":
                    ok_b3, _ = is_decision_correct(decs["B3"].to_public_dict(), rec["reference"], strict_role=True)
                    sharp = compute_sharpness(pix.image)
                    rscore = (
                        float(risk_res.risk_score)
                        if (risk_res is not None and risk_res.available and risk_res.risk_score is not None)
                        else None
                    )
                    if rscore is not None:
                        b3_risk_points.append((rscore, -sharp, 0 if ok_b3 else 1))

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
                            "source_id": rec.get("source_id", rec["case_id"]),
                            "base_id": rec.get("base_id") or rec.get("pair_id") or rec.get("sheet_id"),
                            "policy": p,
                            "decision": d_dict,
                            "reference": rec["reference"],
                            "standalone_calls": st_calls,
                            "standalone_latency_sec": st_lat,
                        }
                    )
                    all_decisions_jsonl.append({"suite": sname, "case_id": rec["case_id"],
                                                "reader": archiver.reader, **decs[p].to_publication_dict()})

                done_c += 1

            if (done_c - last_logged_c) >= 20 or done_c == len(cases):
                last_logged_c = done_c
                print(f"  [{sname}] {done_c}/{len(cases)} done (bs={eff_batch}, raw_calls={total_raw_calls})", flush=True)

        saved_suite_records[sname] = recs_by_pol
        suite_scores = {p: score_policy_records(recs_by_pol[p], strict_role=strict) for p in pols_for_suite}
        for pol, sc in suite_scores.items():
            for detail in sc["wrong_approvals_detail"]:
                archiver.append_local_trace("failures.jsonl", {"suite": sname, **detail})
                for key in ("expected_amount", "predicted_amount", "predicted_label"):
                    detail.pop(key, None)
            sc["population"] = sname
            sc["policy_hash"] = cfg["policy_hash"]
            sc["interval_scope"] = "Descriptive. Repeated captures and variants are clustered."
        all_metrics[sname] = suite_scores
        for p, sc in suite_scores.items():
            summary_rows.append(
                {"reader": archiver.reader, "suite": sname, "policy": p, **{k: v for k, v in sc.items() if k not in ("wrong_approvals_detail", "amount_only")}}
            )
            all_failures.extend({"reader": archiver.reader, "suite": sname, **f} for f in sc["wrong_approvals_detail"])

        for left, right in (("B0", "B3"), ("B2", "B3"), ("B3", "B4")):
            if left not in recs_by_pol or right not in recs_by_pol:
                continue
            comparison = f"{left}_vs_{right}"
            paired = compute_paired_policy_comparison(recs_by_pol[left], recs_by_pol[right], strict_role=strict)
            all_metrics[f"{sname}__paired_{comparison}"] = paired
            for tk, tv in paired["transitions"].items():
                paired_transition_rows.append({"reader": archiver.reader, "suite": sname,
                                               "comparison": comparison, "transition": tk, "count": tv})

        # Suite-specific paper slices
        if sname in ("invoices", "invoices_blur"):
            all_metrics[f"{sname}__slices"] = {
                p: score_hyperbots_slices(recs_by_pol[p]) for p in pols_for_suite
            }
        if sname == "stress":
            all_metrics["stress__diagnostics"] = {
                p: score_stress_diagnostics(recs_by_pol[p]) for p in pols_for_suite
            }
            if "B0" in recs_by_pol and "B3" in recs_by_pol:
                clusters_w: dict[str, list[tuple[int, int]]] = {}
                b0_map = {r["case_id"]: r for r in recs_by_pol["B0"]}
                for r3 in recs_by_pol["B3"]:
                    r0 = b0_map[r3["case_id"]]
                    bid = str(r3.get("base_id") or r3["case_id"])
                    ok0, _ = is_decision_correct(r0["decision"], r0["reference"], strict_role=True)
                    ok3, _ = is_decision_correct(r3["decision"], r3["reference"], strict_role=True)
                    w0 = 1 if (r0["decision"]["status"] == "accept" and not ok0) else 0
                    w3 = 1 if (r3["decision"]["status"] == "accept" and not ok3) else 0
                    clusters_w.setdefault(bid, []).append((w0, w3))
                all_metrics["stress__bootstrap_wrong_diff_B3_minus_B0"] = paired_cluster_bootstrap_ci(
                    clusters_w, n_boot=2000, seed=int(cfg.get("seed", 24122026))
                )
        if sname == "roles":
            for p in pols_for_suite:
                dec_map = {r["case_id"]: r["decision"] for r in recs_by_pol[p]}
                rp_score = score_role_swap_pairs(smeta["pairs"], dec_map)
                all_metrics[f"roles__paired_{p}"] = {k: v for k, v in rp_score.items() if k != "per_pair_rows"}
                if p == "B3":
                    role_pairs_rows = rp_score["per_pair_rows"]
        if sname == "photos":
            for p in pols_for_suite:
                by_sheet: dict[str, dict[str, Any]] = {}
                for r in recs_by_pol[p]:
                    sid = str(r["reference"]["sheet_id"])
                    vw = str(r["reference"]["view"])
                    ok_v, _ = is_decision_correct(r["decision"], r["reference"], strict_role=True)
                    by_sheet.setdefault(sid, {"sheet_id": sid, "intrinsically_unsafe": r["reference"]["intrinsically_unsafe"]})
                    by_sheet[sid][f"{vw}_status"] = r["decision"]["status"]
                    by_sheet[sid][f"{vw}_correct"] = ok_v
                    by_sheet[sid][f"{vw}_reason"] = r["decision"]["reason_code"]
                paired_list = list(by_sheet.values())
                all_metrics[f"photos__retake_{p}"] = score_photo_retake_workflow(paired_list)
                if p == "B3":
                    photo_pairs_rows = paired_list
        if b3_risk_points and "B3" in suite_scores:
            base_r = suite_scores["B3"]["R"]
            base_u = suite_scores["B3"]["U"]
            curve_r = sweep_risk_curve(
                [x[0] for x in b3_risk_points],
                [x[2] for x in b3_risk_points],
                total_n=len(cases),
                base_r=base_r,
                base_u=base_u,
            )
            for pt in curve_r:
                risk_curve_rows.append({"suite": sname, "ranker": "B3R", **pt})
            curve_s = sweep_risk_curve(
                [x[1] for x in b3_risk_points],
                [x[2] for x in b3_risk_points],
                total_n=len(cases),
                base_r=base_r,
                base_u=base_u,
            )
            for pt in curve_s:
                risk_curve_rows.append({"suite": sname, "ranker": "sharpness_baseline", **pt})

    all_metrics["reader"] = archiver.reader
    # Paired clean -> blur transitions on Hyperbots invoices
    if "invoices" in saved_suite_records and "invoices_blur" in saved_suite_records:
        for p in base_policies:
            if p in saved_suite_records["invoices"] and p in saved_suite_records["invoices_blur"]:
                clean_remapped = [{**r, "case_id": r["source_id"]} for r in saved_suite_records["invoices"][p]]
                blur_remapped = [{**r, "case_id": r["source_id"]} for r in saved_suite_records["invoices_blur"][p]]
                cmp_cb = compute_paired_policy_comparison(clean_remapped, blur_remapped, strict_role=True)
                all_metrics[f"clean_vs_blur__{p}"] = cmp_cb
                for tk, tv in cmp_cb["transitions"].items():
                    paired_transition_rows.append({"suite": "invoices_clean_vs_blur", "comparison": p, "transition": tk, "count": tv})

    check_keys(all_decisions_jsonl, expected_keys)
    validate_frozen(cfg)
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
    write_csv_rows(out_dir / "photo_pairs.csv", photo_pairs_rows)
    write_csv_rows(out_dir / "paired_transitions.csv", paired_transition_rows)
    write_csv_rows(out_dir / "risk_curve.csv", risk_curve_rows)
    generate_tradeoff_and_risk_plots(summary_rows, out_dir)
    manifest = {
        "suite": args.suite,
        "reader": archiver.reader,
        "run_id": archiver.run_id,
        "target_suites": target_suites,
        "decision_count": len(expected_keys),
        "decisions_sha256": sha256_file(out_dir / "decisions.jsonl"),
        "expected_counts": expected_counts,
        "policy_hash": cfg["policy_hash"],
        "policies": {s: list(saved_suite_records[s]) for s in target_suites},
        "keys_sha256": sha256_json(sorted(expected_keys)),
        "config_sha256": sha256_file(cfg_path),
        "total_raw_calls": total_raw_calls if archiver.reader == "patram" else 0,
        "batch_size": int(args.batch_size),
        "latency_accounting": "batch_amortized" if int(args.batch_size) > 1 else "single_request",
        "suite_metas": suite_metas,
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
        model_info={"model": cfg.get("model"), "datasets": cfg.get("datasets"), "suite_metas": suite_metas},
        cost_latency={
            "total_raw_calls": total_raw_calls if archiver.reader == "patram" else 0,
            "n_suites": len(target_suites),
            "batch_size": int(args.batch_size),
            "latency_accounting": "batch_amortized" if int(args.batch_size) > 1 else "single_request",
        },
        policies={
            "enabled_base": base_policies,
            "enabled_advanced": ext_policies,
            "b0c_available": bool(cfg.get("b0c_available", False)),
            "b3e_enabled": bool(cfg.get("b3e", {}).get("enabled", False)),
        },
        note=f"Completed {archiver.reader} evaluation for suite={args.suite} (raw_calls={total_raw_calls}, batch_size={args.batch_size})",
        log_milestone=True,
        inspect_torch=True,
    )
    print(json.dumps({s: {p: {k: v for k, v in m.items() if k in ("N", "C", "W", "A", "R", "U", "accepted_accuracy", "coverage", "review_share")} for p, m in d.items()} for s, d in all_metrics.items() if s in target_suites and "B3" in d}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
