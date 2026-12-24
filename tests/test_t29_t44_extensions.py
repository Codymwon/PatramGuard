"""Automated acceptance tests T29–T44 covering B3E, B3R, B3ER, role swaps, photos, and locked audit."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from patramguard.audit import evaluate_locked_audit, upper_error_95
from patramguard.challenges import (
    SplitLeakageError,
    render_role_swap_pair,
    verify_no_split_leakage,
)
from patramguard.contracts import (
    DirectRead,
    EvidenceResult,
    FrozenPolicy,
    RiskResult,
    RowRead,
    TranscriptRow,
)
from patramguard.evidence import EvidenceSpec, run_evidence
from patramguard.metrics import score_role_swap_pairs
from patramguard.photos import prepare_phone_pack, score_photo_retake_workflow, validate_photos_manifest
from patramguard.readers.patram import align_substring_logprobs
from patramguard.risk import (
    extract_risk_features,
    fit_risk_model,
    sweep_risk_curve,
)
from patramguard.verify import decide, extend


def _b3_accept() -> tuple[DirectRead, RowRead, Any]:
    d = DirectRead(state="found", label="Balance due", value_text="₹9,800.00", currency_mark="₹", role="balance_due")
    r = RowRead(
        rows=[
            TranscriptRow(label="Invoice total", value_text="₹11,800.00", legible=True),
            TranscriptRow(label="Advance paid", value_text="₹2,000.00", legible=True),
            TranscriptRow(label="Balance due", value_text="₹9,800.00", legible=True),
        ]
    )
    dec = decide("invoice_payable", d, r, "B3").model_copy(update={"trace_hash": "hash_abc"})
    return d, r, dec


def test_T29_refusals_unchanged_through_extensions_with_zero_extra_calls() -> None:
    # B3 review (arithmetic conflict) and B3 abstain (obscured balance)
    d_rev = DirectRead(state="found", label="Balance due", value_text="₹9,300.00", currency_mark="₹", role="balance_due")
    r_rev = RowRead(
        rows=[
            TranscriptRow(label="Invoice total", value_text="₹11,800.00", legible=True),
            TranscriptRow(label="Advance paid", value_text="₹2,000.00", legible=True),
            TranscriptRow(label="Balance due", value_text="₹9,300.00", legible=True),
        ]
    )
    b3_rev = decide("invoice_payable", d_rev, r_rev, "B3").model_copy(update={"trace_hash": "h1"})

    d_abs = DirectRead(state="unclear", role="unknown")
    r_abs = RowRead(
        rows=[
            TranscriptRow(label="Invoice total", value_text="₹11,800.00", legible=True),
            TranscriptRow(label="Advance paid", value_text="₹2,000.00", legible=True),
            TranscriptRow(label="Balance due", value_text=None, legible=False),
        ]
    )
    b3_abs = decide("invoice_payable", d_abs, r_abs, "B3").model_copy(update={"trace_hash": "h2"})

    for base in (b3_rev, b3_abs):
        for pol in ("B3E", "B3R", "B3ER"):
            spec = FrozenPolicy(policy_id=pol, b3e_enabled=True, b3r_enabled=True, risk_threshold=0.5)
            out = extend(base, pol, None, None, spec)
            assert out.status == base.status
            assert out.answer is None
            assert out.extra_calls == 0


class _MockEvidenceReader:
    def __init__(self, loc_resp: str, crop_resp: str, ctrl_resp: str, tgt_resp: str) -> None:
        self.loc_resp = loc_resp
        self.crop_resp = crop_resp
        self.direct_queue = [ctrl_resp, tgt_resp]
        self.calls: list[str] = []

    def locate(self, image: Image.Image, method: str = "boxes") -> str:
        self.calls.append(f"locate:{method}")
        return self.loc_resp

    def crop(self, image: Image.Image) -> str:
        self.calls.append("crop")
        return self.crop_resp

    def direct(self, image: Image.Image, task: str) -> str:
        self.calls.append("direct")
        return self.direct_queue.pop(0)


def _good_locator_json(dup: bool = False, in_words: bool = False) -> str:
    items = [
        {"label": "Invoice total", "value_text": "₹11,800.00", "label_box": [500, 400, 720, 440], "value_box": [780, 400, 920, 440]},
        {"label": "Advance paid", "value_text": "₹2,000.00", "label_box": [500, 460, 720, 500], "value_box": [780, 460, 920, 500]},
        {"label": "Balance due", "value_text": "₹9,800.00", "label_box": [500, 520, 720, 560], "value_box": [780, 520, 920, 560]},
    ]
    if dup:
        items.append({"label": "Balance due", "value_text": "₹9,800.00", "label_box": [100, 800, 300, 840], "value_box": [320, 800, 460, 840]})
    return json.dumps({"items": items, "amount_in_words_present": in_words})


def test_T30_b3e_valid_evidence_keeps_original_b3_answer() -> None:
    _, _, b3 = _b3_accept()
    img = Image.new("RGB", (800, 1000), (255, 255, 255))
    reader = _MockEvidenceReader(
        loc_resp=_good_locator_json(),
        crop_resp=json.dumps({"rows": [{"label": "Balance due", "value_text": "₹9,800.00", "legible": True}]}),
        ctrl_resp=json.dumps({"state": "found", "label": "Balance due", "value_text": "₹9,800.00", "currency_mark": "₹", "role": "balance_due"}),
        tgt_resp=json.dumps({"state": "missing", "label": None, "value_text": None, "currency_mark": None, "role": "unknown"}),
    )
    ev = run_evidence(img, "invoice_payable", b3, reader, EvidenceSpec())
    assert ev.passed is True
    assert ev.reason_code == "EVIDENCE_VERIFIED"
    assert ev.logical_calls == 4
    spec = FrozenPolicy(policy_id="B3E", b3e_enabled=True)
    dec = extend(b3, "B3E", ev, None, spec)
    assert dec.status == "accept"
    assert dec.answer == b3.answer


def test_T31_b3e_target_persistence_vs_substitution() -> None:
    _, _, b3 = _b3_accept()
    img = Image.new("RGB", (800, 1000), (255, 255, 255))
    crop_ok = json.dumps({"rows": [{"label": "Balance due", "value_text": "₹9,800.00", "legible": True}]})
    ctrl_ok = json.dumps({"state": "found", "label": "Balance due", "value_text": "₹9,800.00", "currency_mark": "₹", "role": "balance_due"})

    # Persistence: target repeats ₹9,800.00
    r_pers = _MockEvidenceReader(_good_locator_json(), crop_ok, ctrl_ok, ctrl_ok)
    ev_p = run_evidence(img, "invoice_payable", b3, r_pers, EvidenceSpec())
    assert ev_p.passed is False and ev_p.reason_code == "TARGET_PERSISTS"

    # Substitution: target substitutes gross ₹11,800.00
    gross = json.dumps({"state": "found", "label": "Invoice total", "value_text": "₹11,800.00", "currency_mark": "₹", "role": "total"})
    r_sub = _MockEvidenceReader(_good_locator_json(), crop_ok, ctrl_ok, gross)
    ev_s = run_evidence(img, "invoice_payable", b3, r_sub, EvidenceSpec())
    assert ev_s.passed is False and ev_s.reason_code == "TARGET_SUBSTITUTION"


def test_T32_b3e_unstable_control_stops_before_target() -> None:
    _, _, b3 = _b3_accept()
    img = Image.new("RGB", (800, 1000), (255, 255, 255))
    crop_ok = json.dumps({"rows": [{"label": "Balance due", "value_text": "₹9,800.00", "legible": True}]})
    ctrl_bad = json.dumps({"state": "missing", "label": None, "value_text": None, "currency_mark": None, "role": "unknown"})
    reader = _MockEvidenceReader(_good_locator_json(), crop_ok, ctrl_bad, ctrl_bad)
    ev = run_evidence(img, "invoice_payable", b3, reader, EvidenceSpec())
    assert ev.passed is False
    assert ev.reason_code == "CONTROL_UNSTABLE"
    assert ev.target_withheld is None  # Stopped early before target_mask!
    assert ev.logical_calls == 3


def test_T33_b3e_duplicate_evidence_and_amount_in_words() -> None:
    _, _, b3 = _b3_accept()
    img = Image.new("RGB", (800, 1000), (255, 255, 255))
    for loc in (_good_locator_json(dup=True), _good_locator_json(in_words=True)):
        reader = _MockEvidenceReader(loc, "", "", "")
        ev = run_evidence(img, "invoice_payable", b3, reader, EvidenceSpec())
        assert ev.passed is False
        assert ev.duplicate_detected is True
        assert ev.reason_code == "DUPLICATE_EVIDENCE"
        assert ev.logical_calls == 1


def test_T34_b3e_invalid_box_no_clamping_missing_control_unreadable_crop() -> None:
    _, _, b3 = _b3_accept()
    img = Image.new("RGB", (800, 1000), (255, 255, 255))

    # Out-of-range box (>1000) must fail without clamping
    bad_box = json.dumps({"items": [{"label": "Balance due", "value_text": "₹9,800.00", "label_box": [500, 520, 720, 560], "value_box": [780, 520, 1050, 560]}]})
    ev1 = run_evidence(img, "invoice_payable", b3, _MockEvidenceReader(bad_box, "", "", ""), EvidenceSpec())
    assert ev1.passed is False and ev1.reason_code == "EVIDENCE_UNLOCALISED" and ev1.logical_calls == 1

    # Unreadable crop -> CROP_CONFLICT
    ev2 = run_evidence(img, "invoice_payable", b3, _MockEvidenceReader(_good_locator_json(), '{"rows":[]}', "", ""), EvidenceSpec())
    assert ev2.passed is False and ev2.reason_code == "CROP_CONFLICT" and ev2.logical_calls == 2

    # Missing safe control (box covers almost full page) -> CONTROL_UNAVAILABLE
    huge = json.dumps({"items": [{"label": "Balance due", "value_text": "₹9,800.00", "label_box": [10, 10, 490, 990], "value_box": [500, 10, 990, 990]}]})
    crop_ok = json.dumps({"rows": [{"label": "Balance due", "value_text": "₹9,800.00", "legible": True}]})
    ev3 = run_evidence(img, "invoice_payable", b3, _MockEvidenceReader(huge, crop_ok, "", ""), EvidenceSpec())
    assert ev3.passed is False and ev3.reason_code == "CONTROL_UNAVAILABLE" and ev3.logical_calls <= 4


def test_T35_role_swap_pixel_identity_and_paired_scoring() -> None:
    img_a, img_b, rec = render_role_swap_pair(
        pair_idx=0,
        layout_id="role_layout_01",
        invoice_total=Decimal("11800.00"),
        val_middle=Decimal("2000.00"),
        val_bottom=Decimal("9800.00"),
    )
    assert rec.pixel_identity_outside_labels_verified is True
    assert rec.page_a_expected_amount == "9800.00"
    assert rec.page_b_expected_amount == "2000.00"
    assert img_a.size == img_b.size

    # Test paired scoring: both correct vs same-amount error vs refusal
    dec_map_good = {
        rec.page_a_case_id: {"status": "accept", "answer": {"amount": "9800.00", "role": "balance_due"}},
        rec.page_b_case_id: {"status": "accept", "answer": {"amount": "2000.00", "role": "balance_due"}},
    }
    s_good = score_role_swap_pairs([rec.__dict__], dec_map_good)
    assert s_good["both_correct"] == 1 and s_good["same_amount_both"] == 0 and s_good["any_wrong_approval"] == 0

    dec_map_same = {
        rec.page_a_case_id: {"status": "accept", "answer": {"amount": "9800.00", "role": "balance_due"}},
        rec.page_b_case_id: {"status": "accept", "answer": {"amount": "9800.00", "role": "balance_due"}},
    }
    s_same = score_role_swap_pairs([rec.__dict__], dec_map_same)
    assert s_same["both_correct"] == 0 and s_same["same_amount_both"] == 1 and s_same["any_wrong_approval"] == 1

    dec_map_ref = {
        rec.page_a_case_id: {"status": "accept", "answer": {"amount": "9800.00", "role": "balance_due"}},
        rec.page_b_case_id: {"status": "review", "answer": None},
    }
    s_ref = score_role_swap_pairs([rec.__dict__], dec_map_ref)
    assert s_ref["no_wrong_at_least_one_refusal"] == 1 and s_ref["any_wrong_approval"] == 0


def test_T36_risk_curve_tied_scores_and_all_refused_null_accuracy() -> None:
    # Two tied cases at score 0.20, two at 0.80
    curve = sweep_risk_curve([0.20, 0.20, 0.80, 0.80], [0, 1, 0, 1], total_n=6, base_r=1, base_u=1)
    # First point: retain none -> A=0, accepted_accuracy=None, risk=None, R=5, U=1
    assert curve[0]["A"] == 0
    assert curve[0]["accepted_accuracy"] is None
    assert curve[0]["risk"] is None
    assert curve[0]["R"] == 5 and curve[0]["U"] == 1
    # Second point: threshold=0.20 retains BOTH tied items together (k=2)
    assert curve[1]["threshold"] == 0.20
    assert curve[1]["A"] == 2 and curve[1]["C"] == 1 and curve[1]["W"] == 1
    assert curve[1]["random_expected_wrong"] == pytest.approx(1.0)
    # Final point: retain all 4
    assert curve[-1]["A"] == 4 and curve[-1]["R"] == 1 and curve[-1]["U"] == 1


def test_T37_insufficient_fit_classes_disables_b3r() -> None:
    feats = [{"num_rows": float(i), "image_sharpness": 100.0 + i} for i in range(50)]
    all_correct = [0] * 50
    art = fit_risk_model(feats, all_correct, fit_manifest_hash="h_fit")
    assert art.available is False
    assert art.unavailable_reason is not None and "Insufficient" in art.unavailable_reason

    too_few_wrong = [1] * 29 + [0] * 40
    art2 = fit_risk_model(feats + feats[:19], too_few_wrong, fit_manifest_hash="h_fit")
    assert art2.available is False


def test_T38_missing_or_unalignable_token_scores_non_token_path() -> None:
    class _FakeTok:
        def decode(self, ids: list[int], skip_special_tokens: bool = True) -> str:
            vocab = {1: "Total ", 2: "500", 3: " due ", 4: "500"}
            return vocab[ids[0]]

    # Repeated string "500" appears twice -> unalignable -> returns (None, None)
    mean_lp, min_lp = align_substring_logprobs(_FakeTok(), [1, 2, 3, 4], [-0.1, -0.2, -0.1, -0.3], "Total 500 due 500", "500")
    assert mean_lp is None and min_lp is None

    # Non-token risk feature extraction succeeds with no token stats
    d, r, b3 = _b3_accept()
    img = Image.new("RGB", (400, 500), (255, 255, 255))
    feats = extract_risk_features(img, d, r, b3, token_stats=None, include_token_features=False)
    assert "token_logprob_mean" not in feats and "image_sharpness" in feats


def test_T39_split_leakage_collision_stops_with_exact_collision() -> None:
    with pytest.raises(SplitLeakageError, match="fit_layout_01"):
        verify_no_split_leakage(
            {
                "fit": [{"case_id": "f1", "base_id": "b1", "layout_id": "fit_layout_01"}],
                "audit": [{"case_id": "a1", "base_id": "b2", "layout_id": "fit_layout_01"}],
            }
        )
    with pytest.raises(SplitLeakageError, match="shared_base"):
        verify_no_split_leakage(
            {
                "fit": [{"case_id": "f1", "base_id": "shared_base", "layout_id": "L1"}],
                "threshold": [{"case_id": "t1", "base_id": "shared_base", "layout_id": "L2"}],
            }
        )


def test_T40_exact_binomial_upper_error_95_boundaries() -> None:
    ub_298 = upper_error_95(0, 298)
    ub_299 = upper_error_95(0, 299)
    ub_300 = upper_error_95(0, 300)
    assert ub_298 is not None and ub_298 > 0.01
    assert ub_299 is not None and ub_299 < 0.01
    assert ub_300 is not None and ub_300 < 0.01
    assert upper_error_95(0, 0) is None
    ub_1_80 = upper_error_95(1, 80)
    assert ub_1_80 is not None and abs(ub_1_80 - 0.0579) < 0.001


def test_T41_photo_manifest_pending_and_digital_impersonation_rejected(tmp_path: Path) -> None:
    pack_dir = tmp_path / "pack"
    m_path = tmp_path / "photos.json"
    prepare_phone_pack(pack_dir, m_path)

    # Pending allowed when undeclared, rejected when declared
    assert validate_photos_manifest(m_path, declared=False)["status"] == "pending"
    with pytest.raises(ValueError, match="pending"):
        validate_photos_manifest(m_path, declared=True)

    # Digital render impersonating physical capture rejected
    m = json.loads(m_path.read_text(encoding="utf-8"))
    s01_path = pack_dir / "sheets" / "S01.png"
    s01_hash = m["digital_render_hashes"]["S01"]
    m["status"] = "audited"
    m["human_provenance_confirmed"] = True
    m["collector_name"] = "Test"
    m["phone_model"] = "Pixel"
    m["captures"] = [
        {"case_id": "photo_S01_difficult", "sheet_id": "S01", "view": "difficult", "image_path": str(s01_path), "image_sha256": s01_hash, "exif_stripped": True}
    ]
    m_path.write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(ValueError, match="Digital print render impersonating physical photo"):
        validate_photos_manifest(m_path, declared=True)

    # Audited subset manifest (e.g. 2 sheets x 2 views = 4 real distinct EXIF-stripped PNGs) validates cleanly
    san_dir = tmp_path / "san"
    san_dir.mkdir()
    subset_caps = []
    for s_idx, sid in enumerate(["S03", "S05"]):
        for v_idx, view in enumerate(["difficult", "guided"]):
            img = Image.new("RGB", (64, 80), (240 - s_idx * 10, 235 - v_idx * 15, 230))
            p_png = san_dir / f"{sid}_{view}.png"
            img.save(p_png, format="PNG")
            from patramguard.readers.image_io import image_sha256

            subset_caps.append(
                {
                    "case_id": f"photo_{sid}_{view}",
                    "sheet_id": sid,
                    "view": view,
                    "image_path": str(p_png),
                    "image_sha256": image_sha256(img),
                    "exif_stripped": True,
                }
            )
    m["n_sheets"] = 2
    m["n_photos"] = 4
    m["captures"] = subset_caps
    m_path.write_text(json.dumps(m), encoding="utf-8")
    res_ok = validate_photos_manifest(m_path, declared=True)
    assert res_ok == {"status": "audited", "valid": True, "n_sheets": 2, "n_photos": 4}


def test_T42_guided_retake_does_not_inflate_first_pass_coverage() -> None:
    pairs = [
        # Sheet 1: difficult abstained due to blur -> guided accepted correctly (rescued!)
        {"sheet_id": "S01", "intrinsically_unsafe": False, "difficult_status": "abstain", "difficult_correct": False, "difficult_reason": "UNREADABLE_TARGET", "guided_status": "accept", "guided_correct": True},
        # Sheet 2: difficult accepted correctly on first pass -> no retake requested
        {"sheet_id": "S02", "intrinsically_unsafe": False, "difficult_status": "accept", "difficult_correct": True, "difficult_reason": "VERIFIED_BALANCE", "guided_status": "accept", "guided_correct": True},
        # Sheet 3: arithmetic conflict -> NOT eligible for capture retake!
        {"sheet_id": "S26", "intrinsically_unsafe": True, "difficult_status": "review", "difficult_correct": True, "difficult_reason": "ARITHMETIC_CONFLICT", "guided_status": "review", "guided_correct": True},
    ]
    out = score_photo_retake_workflow(pairs)
    assert out["first_pass_accept"] == 1
    assert out["first_pass_coverage"] == pytest.approx(1 / 3)
    assert out["eligible_retake_requests"] == 1
    assert out["second_pass_rescued_correct"] == 1
    assert out["human_interventions_for_retakes"] == 1


def test_T43_b3er_skips_evidence_calls_when_risk_rejects() -> None:
    _, _, b3 = _b3_accept()
    risk_high = RiskResult(task="invoice_payable", trace_hash="hash_abc", available=True, risk_score=0.85, passed=True, reason_code="RISK_SCORED")
    ev_trace = EvidenceResult(task="invoice_payable", trace_hash="hash_abc", called_stages=["locate", "crop", "control_mask", "target_mask"], passed=True, reason_code="EVIDENCE_VERIFIED", logical_calls=4, raw_calls=4)
    spec = FrozenPolicy(policy_id="B3ER", b3e_enabled=True, b3r_enabled=True, risk_threshold=0.30)

    # Even when shared B3E trace exists during evaluation, B3ER records 0 standalone extra_calls!
    dec = extend(b3, "B3ER", ev_trace, risk_high, spec)
    assert dec.status == "review"
    assert dec.reason_code == "RISK_THRESHOLD"
    assert dec.answer is None
    assert dec.extra_calls == 0


def test_T44_locked_audit_rejects_multi_policy_and_recalibration() -> None:
    recs = [{"case_id": f"a_{i}", "base_id": f"b_{i}", "status": "accept", "correct": True} for i in range(10)]
    with pytest.raises(ValueError, match="exactly one preselected policy"):
        evaluate_locked_audit(
            selected_policy="B3",
            requested_policies=["B3", "B3R"],
            policy_hash="ph",
            population_name="synthetic",
            independence_assumption="iid",
            seen_ids_from_dev_or_test=set(),
            audit_case_records=recs,
        )
    with pytest.raises(ValueError, match="strictly forbidden"):
        evaluate_locked_audit(
            selected_policy="B3",
            requested_policies=["B3"],
            policy_hash="ph",
            population_name="synthetic",
            independence_assumption="iid",
            seen_ids_from_dev_or_test=set(),
            audit_case_records=recs,
            allow_threshold_sweep=True,
        )
