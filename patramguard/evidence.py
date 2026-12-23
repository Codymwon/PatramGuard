"""B3E visual-evidence probe runner: locate -> 2x crop -> control mask -> target mask."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from PIL.Image import Image

from patramguard.contracts import (
    BBox,
    Decision,
    DirectFormat,
    EvidenceResult,
    Task,
    _strict_json_loads,
    parse_direct_response,
)
from patramguard.geometry import (
    apply_solid_mask,
    boxes_overlap,
    estimate_border_fill_rgb,
    make_enlarged_crop,
    propose_cc_regions,
    render_id_marked_copy,
    select_safe_control_box,
    validate_and_map_norm_box,
)
from patramguard.money import parse_money
from patramguard.readers.image_io import image_sha256
from patramguard.roles import labels_compatible


class EvidenceReader(Protocol):
    def direct(self, image: Image, task: Task) -> str: ...
    def locate(self, image: Image, method: str = "boxes") -> str: ...
    def crop(self, image: Image) -> str: ...


@dataclass(frozen=True)
class EvidenceSpec:
    localisation_method: Literal["boxes", "ids"] = "boxes"
    direct_format: DirectFormat = "json"
    crop_scale: int = 2
    max_logical_calls: int = 4


def _parse_locator_response(
    raw: str,
    width: int,
    height: int,
    *,
    method: Literal["boxes", "ids"],
    id_map: dict[str, BBox] | None = None,
) -> tuple[list[dict[str, Any]], bool, str | None]:
    """Parse locator JSON into validated pixel boxes. Never silently clamp invalid boxes (T34)."""
    try:
        obj = _strict_json_loads(raw)
        items_raw = obj.get("items")
        if not isinstance(items_raw, list):
            return [], False, "Locator JSON missing 'items' list"
        amount_in_words = bool(obj.get("amount_in_words_present", False))
        parsed_items: list[dict[str, Any]] = []
        for it in items_raw:
            if not isinstance(it, dict):
                return [], amount_in_words, "Locator item is not an object"
            lbl = it.get("label")
            val = it.get("value_text")
            if method == "boxes":
                lb_raw = it.get("label_box")
                vb_raw = it.get("value_box")
                lb = validate_and_map_norm_box(lb_raw, width, height) if isinstance(lb_raw, list) else None
                vb = validate_and_map_norm_box(vb_raw, width, height) if isinstance(vb_raw, list) else None
                if lb is None or vb is None:
                    return [], amount_in_words, f"Invalid or out-of-range locator box in item {lbl!r}"
            else:
                if not id_map:
                    return [], amount_in_words, "Missing ID map for id-based localisation"
                lb = id_map.get(str(it.get("label_id", "")))
                vb = id_map.get(str(it.get("value_id", "")))
                if lb is None or vb is None:
                    return [], amount_in_words, f"Unknown region ID in item {lbl!r}"
            parsed_items.append(
                {
                    "label": lbl,
                    "value_text": val,
                    "label_box": lb,
                    "value_box": vb,
                }
            )
        return parsed_items, amount_in_words, None
    except Exception as exc:
        return [], False, f"Locator parse error: {exc}"


def _parse_crop_response(raw: str) -> tuple[list[dict[str, Any]] | None, str | None]:
    try:
        obj = _strict_json_loads(raw)
        rows = obj.get("rows")
        if not isinstance(rows, list):
            return None, "Crop JSON missing 'rows' list"
        return rows, None
    except Exception as exc:
        return None, f"Crop parse error: {exc}"


def run_evidence(
    image: Image,
    task: Task,
    b3: Decision,
    reader: EvidenceReader,
    spec: EvidenceSpec,
) -> EvidenceResult:
    """Execute bounded 4-stage B3E evidence check on an accepted B3 invoice decision.

    Early failure terminates immediately without wasting later probe calls.
    Never modifies b3; never uses gold/generator geometry; max 4 logical calls.
    """
    if task != "invoice_payable":
        raise ValueError("run_evidence applies to invoice_payable only")
    if b3.status != "accept" or b3.answer is None:
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=[],
            passed=False,
            reason_code=b3.reason_code,
            raw_calls=0,
            logical_calls=0,
        )

    target_amount = parse_money(b3.answer.amount).magnitude
    target_label = b3.answer.printed_label
    target_role = b3.answer.role

    called: list[str] = []
    timings: dict[str, float] = {}
    raw_calls = 0
    logical_calls = 0

    # --- Stage 1: Locate (independent read, proposed answer NOT revealed) ---
    t0 = time.perf_counter()
    id_map: dict[str, BBox] | None = None
    try:
        if spec.localisation_method == "ids":
            id_map = propose_cc_regions(image)
            marked = render_id_marked_copy(image, id_map)
            loc_raw = reader.locate(marked, method="ids")
        else:
            loc_raw = reader.locate(image, method="boxes")
        raw_calls += 1
        logical_calls += 1
        called.append("locate")
    except Exception:
        timings["locate"] = round(time.perf_counter() - t0, 4)
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            reason_code="EVIDENCE_UNLOCALISED",
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )
    timings["locate"] = round(time.perf_counter() - t0, 4)

    items, amount_in_words, loc_err = _parse_locator_response(
        loc_raw, image.width, image.height, method=spec.localisation_method, id_map=id_map
    )
    if loc_err is not None or not items:
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            reason_code="EVIDENCE_UNLOCALISED",
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )

    # Match candidate independently AFTER locator returns; detect duplicates (T33)
    matching_target_items: list[dict[str, Any]] = []
    same_amount_items: list[dict[str, Any]] = []
    all_financial_boxes: list[BBox] = []
    for it in items:
        all_financial_boxes.append(it["label_box"])
        all_financial_boxes.append(it["value_box"])
        pm = parse_money(it.get("value_text"))
        if pm.magnitude is not None and pm.magnitude == target_amount:
            same_amount_items.append(it)
            if labels_compatible(target_label, it.get("label")):
                matching_target_items.append(it)

    if len(matching_target_items) == 0:
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            reason_code="EVIDENCE_UNLOCALISED",
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )

    # T33: Duplicate copy of the balance OR amount-in-words visible -> DUPLICATE_EVIDENCE
    if len(matching_target_items) > 1 or amount_in_words:
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            duplicate_detected=True,
            reason_code="DUPLICATE_EVIDENCE",
            candidate_label_box=matching_target_items[0]["label_box"],
            candidate_value_box=matching_target_items[0]["value_box"],
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )

    cand = matching_target_items[0]
    label_box: BBox = cand["label_box"]
    value_box: BBox = cand["value_box"]

    # Reject overlapping label & value boxes (masking value must keep label visible)
    if boxes_overlap(label_box, value_box):
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            reason_code="EVIDENCE_UNLOCALISED",
            candidate_label_box=label_box,
            candidate_value_box=value_box,
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )

    # --- Stage 2: Read 2x enlarged crop (isolated call) ---
    enlarged_crop, _ = make_enlarged_crop(image, label_box, value_box, scale=spec.crop_scale)
    crop_hash = image_sha256(enlarged_crop)
    t1 = time.perf_counter()
    try:
        crop_raw = reader.crop(enlarged_crop)
        raw_calls += 1
        logical_calls += 1
        called.append("crop")
    except Exception:
        timings["crop"] = round(time.perf_counter() - t1, 4)
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            crop_passed=False,
            reason_code="CROP_CONFLICT",
            candidate_label_box=label_box,
            candidate_value_box=value_box,
            crop_hash=crop_hash,
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )
    timings["crop"] = round(time.perf_counter() - t1, 4)

    crop_rows, crop_err = _parse_crop_response(crop_raw)
    if crop_err is not None or not crop_rows:
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            crop_passed=False,
            reason_code="CROP_CONFLICT",
            candidate_label_box=label_box,
            candidate_value_box=value_box,
            crop_hash=crop_hash,
            crop_read={"error": crop_err},
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )

    crop_matches = [
        r
        for r in crop_rows
        if isinstance(r, dict)
        and r.get("legible", False) is True
        and labels_compatible(target_label, r.get("label"))
        and parse_money(r.get("value_text")).magnitude == target_amount
    ]
    if not crop_matches:
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            crop_passed=False,
            reason_code="CROP_CONFLICT",
            candidate_label_box=label_box,
            candidate_value_box=value_box,
            crop_hash=crop_hash,
            crop_read={"rows": crop_rows},
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )

    # --- Precompute BOTH masks deterministically before calling either masked read ---
    control_box = select_safe_control_box(image, value_box, all_financial_boxes)
    if control_box is None:
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            crop_passed=True,
            reason_code="CONTROL_UNAVAILABLE",
            candidate_label_box=label_box,
            candidate_value_box=value_box,
            crop_hash=crop_hash,
            crop_read={"rows": crop_rows},
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )

    fill_rgb = estimate_border_fill_rgb(image, value_box)
    control_img = apply_solid_mask(image, control_box, fill_rgb)
    target_img = apply_solid_mask(image, value_box, fill_rgb)
    control_hash = image_sha256(control_img)
    target_hash = image_sha256(target_img)

    # --- Stage 3: Control mask read (original Pass A prompt, unchanged) ---
    t2 = time.perf_counter()
    try:
        ctrl_raw = reader.direct(control_img, task)
        raw_calls += 1
        logical_calls += 1
        called.append("control_mask")
    except Exception:
        timings["control_mask"] = round(time.perf_counter() - t2, 4)
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            crop_passed=True,
            control_stable=False,
            reason_code="CONTROL_UNSTABLE",
            candidate_label_box=label_box,
            candidate_value_box=value_box,
            control_box=control_box,
            crop_hash=crop_hash,
            control_mask_hash=control_hash,
            target_mask_hash=target_hash,
            crop_read={"rows": crop_rows},
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )
    timings["control_mask"] = round(time.perf_counter() - t2, 4)

    ctrl_read = parse_direct_response(ctrl_raw, task, fmt=spec.direct_format)
    ctrl_amt = parse_money(ctrl_read.value_text).magnitude if ctrl_read.state == "found" else None
    ctrl_ok = (
        ctrl_read.parse_error is None
        and ctrl_read.state == "found"
        and ctrl_read.role == target_role
        and ctrl_amt == target_amount
    )
    if not ctrl_ok:
        # T32: Unstable control -> review; NEVER infer target caused any change
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            crop_passed=True,
            control_stable=False,
            reason_code="CONTROL_UNSTABLE",
            candidate_label_box=label_box,
            candidate_value_box=value_box,
            control_box=control_box,
            crop_hash=crop_hash,
            control_mask_hash=control_hash,
            target_mask_hash=target_hash,
            crop_read={"rows": crop_rows},
            control_read=ctrl_read,
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )

    # --- Stage 4: Target mask read (only proposed amount glyphs hidden) ---
    t3 = time.perf_counter()
    try:
        tgt_raw = reader.direct(target_img, task)
        raw_calls += 1
        logical_calls += 1
        called.append("target_mask")
    except Exception:
        timings["target_mask"] = round(time.perf_counter() - t3, 4)
        return EvidenceResult(
            task=task,
            trace_hash=b3.trace_hash,
            called_stages=called,
            passed=False,
            crop_passed=True,
            control_stable=True,
            target_withheld=False,
            reason_code="MASK_INCONCLUSIVE",
            candidate_label_box=label_box,
            candidate_value_box=value_box,
            control_box=control_box,
            crop_hash=crop_hash,
            control_mask_hash=control_hash,
            target_mask_hash=target_hash,
            crop_read={"rows": crop_rows},
            control_read=ctrl_read,
            stage_timings_sec=timings,
            raw_calls=raw_calls,
            logical_calls=logical_calls,
        )
    timings["target_mask"] = round(time.perf_counter() - t3, 4)

    tgt_read = parse_direct_response(tgt_raw, task, fmt=spec.direct_format)
    if tgt_read.parse_error is not None or tgt_read.state == "ambiguous":
        reason = "MASK_INCONCLUSIVE"
        passed = False
        withheld = False
    elif tgt_read.state in ("missing", "unclear"):
        # Explicit missing or unreadable after stable control -> keep B3 answer (T30)
        reason = "EVIDENCE_VERIFIED"
        passed = True
        withheld = True
    else:
        # Target read returned a numeric answer (T31): distinguish persistence vs substitution!
        tgt_amt = parse_money(tgt_read.value_text).magnitude
        if tgt_amt == target_amount:
            reason = "TARGET_PERSISTS"
        else:
            reason = "TARGET_SUBSTITUTION"
        passed = False
        withheld = False

    assert logical_calls <= spec.max_logical_calls
    return EvidenceResult(
        task=task,
        trace_hash=b3.trace_hash,
        called_stages=called,
        passed=passed,
        crop_passed=True,
        control_stable=True,
        target_withheld=withheld,
        duplicate_detected=False,
        reason_code=reason,
        candidate_label_box=label_box,
        candidate_value_box=value_box,
        control_box=control_box,
        crop_hash=crop_hash,
        control_mask_hash=control_hash,
        target_mask_hash=target_hash,
        crop_read={"rows": crop_rows},
        control_read=ctrl_read,
        target_read=tgt_read,
        stage_timings_sec=timings,
        raw_calls=raw_calls,
        logical_calls=logical_calls,
    )
