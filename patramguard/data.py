"""Benchmark dataset loaders, strict pixel-only allowlist projection, SROIE ranking, and paired blur."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from PIL import Image, ImageFilter

from patramguard.contracts import Task
from patramguard.money import parse_money
from patramguard.readers.image_io import image_sha256, load_sanitized_image

BLUR_RADIUS = 1.2

# Screening regexes to exclude prohibited PII / medical / ID content before inference
_PROHIBITED_TEXT_RE = re.compile(
    r"\b(?:aadhaar|aadhar|uidai|permanent\s+account\s+number|pan\s+card|bank\s+account\s+no|"
    r"ifsc|passport\s+no|medical\s+record|patient\s+id|diagnosis|prescription)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PixelOnlyInput:
    """The ONLY object allowed to cross into model inference (enforces T27 allowlist)."""

    image: Image.Image
    task: Task
    image_hash: str


def project_pixel_only(record: Mapping[str, Any], task: Task) -> PixelOnlyInput:
    """Strip ALL non-image columns (labels, fields, emphasized_role, qa, ocr_text, id, entities, boxes)."""
    if task not in ("receipt_total", "invoice_payable"):
        raise ValueError("Unsupported task")
    if "image" not in record:
        raise ValueError("Benchmark record missing 'image' field")
    clean = load_sanitized_image(record["image"])
    return PixelOnlyInput(image=clean, task=task, image_hash=image_sha256(clean))


def make_paired_blur_copy(clean_image: Image.Image, radius: float = BLUR_RADIUS) -> Image.Image:
    """Create deterministic Gaussian blur copy on original RGB pixels without resizing."""
    rgb = load_sanitized_image(clean_image)
    blurred = rgb.filter(ImageFilter.GaussianBlur(radius=radius))
    return Image.frombytes("RGB", blurred.size, blurred.tobytes())


def select_keys(eligible_keys: Sequence[str], n: int = 100) -> list[str]:
    """Deterministic order-independent SROIE key selection (exact spec from Proposal & DEVELOPMENT.md)."""
    keys = [str(key) for key in eligible_keys]
    if len(keys) != len(set(keys)) or len(keys) < n:
        raise ValueError("Check the pinned split, eligibility and key uniqueness")

    def rank(key: str) -> tuple[str, str]:
        digest = hashlib.sha256(("patramguard-v1|" + key).encode("utf-8")).hexdigest()
        return digest, key

    return sorted(keys, key=rank)[:n]


def screen_sroie_record(record: Mapping[str, Any]) -> tuple[bool, str | None]:
    """Documented pre-inference eligibility filter for jsdnrs/ICDAR2019-SROIE test records."""
    entities = record.get("entities")
    if isinstance(entities, str):
        try:
            entities = json.loads(entities)
        except Exception:
            return False, "unparseable_entities_json"
    if not isinstance(entities, dict):
        return False, "missing_entities_dict"

    total_raw = entities.get("total")
    if total_raw is None or not str(total_raw).strip():
        return False, "missing_reference_total"
    parsed = parse_money(str(total_raw))
    if parsed.ambiguous or parsed.magnitude is None:
        return False, "unparseable_reference_total"

    # Screen text fields for prohibited personal/medical/ID content
    text_blob = " ".join(str(v) for k, v in record.items() if k != "image" and v is not None)
    if _PROHIBITED_TEXT_RE.search(text_blob):
        return False, "prohibited_content_screen"
    if record.get("image") is None:
        return False, "missing_image"
    return True, None


def load_hyperbots_invoices(revision: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load all 100 test pages from hyperbots-inc/synthetic-invoice-totals at pinned SHA."""
    from datasets import load_dataset  # type: ignore  # Lazy import (kept off offline CPU path)

    ds = load_dataset("hyperbots-inc/synthetic-invoice-totals", split="test", revision=revision)
    records: list[dict[str, Any]] = []
    scenarios: dict[str, int] = {}
    roles_seen: dict[str, int] = {}
    for idx, row in enumerate(ds):
        clean = load_sanitized_image(row["image"])
        ih = image_sha256(clean)
        cid = str(row.get("id", f"hb_{idx:03d}"))
        sc = str(row.get("scenario", "unknown"))
        pr = str(row.get("payable_role", "unknown"))
        scenarios[sc] = scenarios.get(sc, 0) + 1
        roles_seen[pr] = roles_seen.get(pr, 0) + 1
        records.append(
            {
                "case_id": cid,
                "source_id": cid,
                "image": clean,
                "image_sha256": ih,
                "task": "invoice_payable",
                "reference": {
                    "payable_amount": row.get("payable_amount"),
                    "payable_text": row.get("payable_text"),
                    "payable_role": row.get("payable_role"),
                    "scenario": sc,
                    "emphasis_misleading": bool(row.get("emphasis_misleading", False)),
                    "emphasized_role": row.get("emphasized_role"),
                    "expected_action": "accept",
                },
            }
        )
    meta = {
        "dataset": "hyperbots-inc/synthetic-invoice-totals",
        "split": "test",
        "revision": revision,
        "loaded_count": len(records),
        "scenarios": scenarios,
        "payable_roles_observed": roles_seen,
        "emphasis_misleading_count": sum(1 for r in records if r["reference"]["emphasis_misleading"]),
    }
    return records, meta


def load_sroie_receipts(revision: str, n: int = 100, *, pinned_keys: list[str] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load and deterministically select 100 eligible receipts from jsdnrs/ICDAR2019-SROIE."""
    from datasets import load_dataset  # type: ignore  # Lazy import

    ds = load_dataset("jsdnrs/ICDAR2019-SROIE", split="test", revision=revision)
    loaded_total = len(ds)
    by_key: dict[str, Any] = {}
    exclusions: dict[str, str] = {}

    for idx, row in enumerate(ds):
        key = str(row.get("key") or row.get("id") or row.get("filename") or f"sroie_{idx:04d}")
        if key in by_key or key in exclusions:
            raise ValueError(f"Duplicate key in SROIE split: {key!r}")
        ok, reason = screen_sroie_record(row)
        if not ok:
            exclusions[key] = reason or "ineligible"
            continue
        by_key[key] = row

    chosen_keys = select_keys(list(by_key), n=n) if pinned_keys is None else pinned_keys
    if len(chosen_keys) != n or len(set(chosen_keys)) != n or not set(chosen_keys) <= by_key.keys():
        raise ValueError("Pinned SROIE cohort missing or ineligible. Never substitute another receipt.")
    records: list[dict[str, Any]] = []
    for key in chosen_keys:
        row = by_key[key]
        entities = row["entities"]
        if isinstance(entities, str):
            entities = json.loads(entities)
        clean = load_sanitized_image(row["image"])
        ih = image_sha256(clean)
        records.append(
            {
                "case_id": key,
                "source_id": key,
                "image": clean,
                "image_sha256": ih,
                "task": "receipt_total",
                "reference": {
                    "total_raw": str(entities["total"]),
                    "payable_amount": str(parse_money(str(entities["total"])).value),
                    "expected_action": "accept",
                },
            }
        )

    meta = {
        "dataset": "jsdnrs/ICDAR2019-SROIE",
        "split": "test",
        "revision": revision,
        "loaded_total": loaded_total,
        "eligible_count": len(by_key),
        "selected_count": len(records),
        "excluded_count": len(exclusions),
        "exclusion_counts": {reason: list(exclusions.values()).count(reason) for reason in sorted(set(exclusions.values()))},
        "selected_keys": chosen_keys,
        "selection_rule": "pinned cohort" if pinned_keys is not None else "sha256('patramguard-v1|' + key) ascending, top 100",
    }
    return records, meta
