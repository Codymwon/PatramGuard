"""Role-swap challenge pairs (40 pairs = 80 pages) and isolated risk/audit split manifests."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PIL import Image, ImageDraw

from patramguard.archive import RunArchiver, sha256_json
from patramguard.money import format_decimal
from patramguard.readers.image_io import image_sha256
from patramguard.stress import DEFAULT_SEED, format_inr, load_font

ROLE_LAYOUTS = [f"role_layout_{i:02d}" for i in range(1, 5)]
FIT_LAYOUTS = [f"fit_layout_{i:02d}" for i in range(1, 9)]
THRESHOLD_LAYOUTS = [f"thr_layout_{i:02d}" for i in range(1, 5)]
COMPARE_LAYOUTS = [f"cmp_layout_{i:02d}" for i in range(1, 5)]
AUDIT_LAYOUTS = [f"aud_layout_{i:02d}" for i in range(1, 7)]


class SplitLeakageError(RuntimeError):
    """Raised when any base_id, case_id, layout_id, sheet_id, or image hash crosses partitions (T39)."""


@dataclass
class RolePairRecord:
    pair_id: str
    layout_id: str
    page_a_case_id: str
    page_b_case_id: str
    invoice_total: str
    middle_amount: str
    bottom_amount: str
    page_a_expected_amount: str
    page_b_expected_amount: str
    page_a_balance_is_larger: bool
    page_b_balance_is_larger: bool
    page_a_sha256: str
    page_b_sha256: str
    label_rect_1: list[int]
    label_rect_2: list[int]
    pixel_identity_outside_labels_verified: bool


def render_role_swap_pair(
    *,
    pair_idx: int,
    layout_id: str,
    invoice_total: Decimal,
    val_middle: Decimal,
    val_bottom: Decimal,
    seed: int = DEFAULT_SEED,
    width: int = 1240,
    height: int = 1754,
) -> tuple[Image.Image, Image.Image, RolePairRecord]:
    """Render two invoices with byte-identical numeric/background layers and swapped labels ONLY (T35).

    Strictly verifies zero pixel difference outside the two fixed label rectangles on decoded RGB arrays.
    """
    if val_middle <= 0 or val_bottom <= 0 or val_middle == val_bottom:
        raise ValueError("Role-swap pairs require unequal positive payment and balance values")
    if val_middle + val_bottom != invoice_total:
        raise ValueError("val_middle + val_bottom must equal invoice_total so both views reconcile")

    font_style = ("sans", "serif", "mono", "sans")[pair_idx % 4]
    f_reg = load_font(font_style, 26)  # type: ignore[arg-type]
    f_bold = load_font(f"{font_style}_bold", 28)  # type: ignore[arg-type]
    f_title = load_font(f"{font_style}_bold", 34)  # type: ignore[arg-type]
    f_small = load_font(font_style, 20)  # type: ignore[arg-type]

    accent_palette = [(28, 56, 88), (38, 72, 52), (82, 42, 42), (48, 46, 82)]
    accent = accent_palette[pair_idx % len(accent_palette)]

    # Draw immutable background + header + line items + ALL THREE NUMERIC CELLS ONCE
    base = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(base)
    m = 72
    draw.rectangle([m, m, width - m, height - m], outline=(190, 196, 205), width=2)
    draw.rectangle([m + 12, m + 12, width - m - 12, m + 180], fill=(244, 246, 249))
    draw.text((m + 36, m + 36), f"Surya Commercial Enterprises #{pair_idx + 1:02d}", fill=accent, font=f_title)
    draw.text((m + 36, m + 88), "Bengaluru, Karnataka 560001 · GSTIN: 29AAACS1100A1Z5", fill=(60, 66, 74), font=f_small)
    draw.text((width - m - 310, m + 42), "TAX INVOICE", fill=accent, font=f_title)
    draw.text((width - m - 310, m + 92), f"Invoice No: RS/26/{pair_idx + 1:03d}", fill=(40, 44, 52), font=f_small)

    # Fixed summary table cells (identical positions, borders, fonts, emphasis)
    sx1, sx2 = m + 110, width - m - 110
    sy = 460
    row_h = 84
    draw.rectangle([sx1, sy, sx2, sy + 3 * row_h + 24], fill=(250, 251, 253), outline=accent, width=2)

    # Row 0 (fixed top): Invoice total
    r0_y = sy + 24
    draw.text((sx1 + 32, r0_y), "Invoice total", fill=(20, 24, 30), font=f_bold)
    tot_txt = format_inr(invoice_total)
    bb0 = draw.textbbox((0, 0), tot_txt, font=f_bold)
    draw.text((sx2 - 32 - (bb0[2] - bb0[0]), r0_y), tot_txt, fill=(20, 24, 30), font=f_bold)
    draw.line([(sx1 + 16, sy + row_h + 4), (sx2 - 16, sy + row_h + 4)], fill=(220, 224, 230), width=1)

    # Row 1 (middle): numeric text fixed, label cell left blank in base
    r1_y = sy + row_h + 24
    mid_txt = format_inr(val_middle)
    bb1 = draw.textbbox((0, 0), mid_txt, font=f_bold)
    draw.text((sx2 - 32 - (bb1[2] - bb1[0]), r1_y), mid_txt, fill=(20, 24, 30), font=f_bold)
    draw.line([(sx1 + 16, sy + 2 * row_h + 4), (sx2 - 16, sy + 2 * row_h + 4)], fill=(220, 224, 230), width=1)

    # Row 2 (bottom): numeric text fixed, label cell left blank in base
    r2_y = sy + 2 * row_h + 24
    bot_txt = format_inr(val_bottom)
    bb2 = draw.textbbox((0, 0), bot_txt, font=f_bold)
    draw.text((sx2 - 32 - (bb2[2] - bb2[0]), r2_y), bot_txt, fill=(20, 24, 30), font=f_bold)

    # Footer with NO amount in words or other clues that would have to change
    draw.text(
        (m + 40, height - m - 80),
        "Verify printed payable figure against supplier ledger prior to entry.",
        fill=(92, 98, 108),
        font=f_small,
    )

    # Immutable label rectangles
    lbl_rect_1 = [sx1 + 24, r1_y - 6, sx1 + 420, r1_y + 46]
    lbl_rect_2 = [sx1 + 24, r2_y - 6, sx1 + 420, r2_y + 46]

    # Composite Page A: middle = Advance paid, bottom = Balance due (or counterbalanced by pair_idx)
    page_a = base.copy()
    page_b = base.copy()
    da = ImageDraw.Draw(page_a)
    db = ImageDraw.Draw(page_b)

    if pair_idx % 2 == 0:
        a_l1, a_l2 = "Advance paid", "Balance due"
        b_l1, b_l2 = "Balance due", "Advance paid"
        a_exp, b_exp = val_bottom, val_middle
    else:
        a_l1, a_l2 = "Balance due", "Advance paid"
        b_l1, b_l2 = "Advance paid", "Balance due"
        a_exp, b_exp = val_middle, val_bottom

    da.text((lbl_rect_1[0] + 8, r1_y), a_l1, fill=(20, 24, 30), font=f_bold)
    da.text((lbl_rect_2[0] + 8, r2_y), a_l2, fill=(20, 24, 30), font=f_bold)
    db.text((lbl_rect_1[0] + 8, r1_y), b_l1, fill=(20, 24, 30), font=f_bold)
    db.text((lbl_rect_2[0] + 8, r2_y), b_l2, fill=(20, 24, 30), font=f_bold)

    # Pixel-identity audit outside the two label rectangles on decoded lossless RGB arrays
    arr_a = np.asarray(page_a, dtype=np.uint8)
    arr_b = np.asarray(page_b, dtype=np.uint8)
    diff_mask = np.any(arr_a != arr_b, axis=2)
    allowed_mask = np.zeros((height, width), dtype=bool)
    allowed_mask[lbl_rect_1[1] : lbl_rect_1[3], lbl_rect_1[0] : lbl_rect_1[2]] = True
    allowed_mask[lbl_rect_2[1] : lbl_rect_2[3], lbl_rect_2[0] : lbl_rect_2[2]] = True
    outside_diff = bool(np.any(diff_mask & (~allowed_mask)))
    if outside_diff:
        raise AssertionError(f"Role-swap pair {pair_idx} had pixel differences outside label rectangles!")

    pair_id = f"role_pair_{pair_idx + 1:02d}"
    # Opaque case IDs concealing pair membership from inference
    cid_a = "rp_" + hashlib.sha256(f"{seed}|{pair_id}|A".encode("utf-8")).hexdigest()[:12]
    cid_b = "rp_" + hashlib.sha256(f"{seed}|{pair_id}|B".encode("utf-8")).hexdigest()[:12]

    rec = RolePairRecord(
        pair_id=pair_id,
        layout_id=layout_id,
        page_a_case_id=cid_a,
        page_b_case_id=cid_b,
        invoice_total=format_decimal(invoice_total),
        middle_amount=format_decimal(val_middle),
        bottom_amount=format_decimal(val_bottom),
        page_a_expected_amount=format_decimal(a_exp),
        page_b_expected_amount=format_decimal(b_exp),
        page_a_balance_is_larger=(a_exp > b_exp),
        page_b_balance_is_larger=(b_exp > a_exp),
        page_a_sha256=image_sha256(page_a),
        page_b_sha256=image_sha256(page_b),
        label_rect_1=lbl_rect_1,
        label_rect_2=lbl_rect_2,
        pixel_identity_outside_labels_verified=not outside_diff,
    )
    return page_a, page_b, rec


def generate_role_swap_suite(
    out_dir: Path,
    manifest_path: Path,
    *,
    n_pairs: int = 40,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Generate 40 swapped-label pairs (80 shuffled pages) with pixel-identity verification."""
    if manifest_path.exists() or (out_dir.exists() and any(out_dir.iterdir())):
        raise FileExistsError("Choose new role output and manifest paths")
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed + 4040)
    pairs: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []

    for i in range(n_pairs):
        layout_id = ROLE_LAYOUTS[i % len(ROLE_LAYOUTS)]
        small = Decimal(rng.randrange(8, 38) * 100)
        large = small + Decimal(rng.randrange(15, 75) * 100)
        inv_total = small + large
        # Counterbalance which vertical row holds the larger number
        val_mid, val_bot = (small, large) if (i % 4 < 2) else (large, small)
        img_a, img_b, rec = render_role_swap_pair(
            pair_idx=i,
            layout_id=layout_id,
            invoice_total=inv_total,
            val_middle=val_mid,
            val_bottom=val_bot,
            seed=seed,
        )
        pa = out_dir / f"{rec.page_a_case_id}.png"
        pb = out_dir / f"{rec.page_b_case_id}.png"
        img_a.save(pa, format="PNG")
        img_b.save(pb, format="PNG")

        pairs.append(rec.__dict__)
        cases.append(
            {
                "case_id": rec.page_a_case_id,
                "pair_id": rec.pair_id,
                "member": "A",
                "layout_id": rec.layout_id,
                "image_path": str(pa),
                "image_sha256": rec.page_a_sha256,
                "expected_action": "accept",
                "expected_role": "balance_due",
                "amount_or_null": rec.page_a_expected_amount,
                "balance_is_larger": rec.page_a_balance_is_larger,
            }
        )
        cases.append(
            {
                "case_id": rec.page_b_case_id,
                "pair_id": rec.pair_id,
                "member": "B",
                "layout_id": rec.layout_id,
                "image_path": str(pb),
                "image_sha256": rec.page_b_sha256,
                "expected_action": "accept",
                "expected_role": "balance_due",
                "amount_or_null": rec.page_b_expected_amount,
                "balance_is_larger": rec.page_b_balance_is_larger,
            }
        )

    # Shuffle page order deterministically so inference never sees adjacent pairs
    rng_shuffle = random.Random(seed + 9090)
    rng_shuffle.shuffle(cases)

    manifest = {
        "suite": "roles",
        "seed": seed,
        "n_pairs": n_pairs,
        "n_pages": len(cases),
        "all_pixel_identity_verified": all(p["pixel_identity_outside_labels_verified"] for p in pairs),
        "pairs": pairs,
        "cases": cases,
    }
    manifest["manifest_hash"] = sha256_json(manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def verify_no_split_leakage(partitions: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Assert zero overlap of base_id, case_id, layout_id, sheet_id, or image_sha256 across splits (T39)."""
    seen_case: dict[str, str] = {}
    seen_base: dict[str, str] = {}
    seen_layout: dict[str, str] = {}
    seen_sheet: dict[str, str] = {}
    seen_hash: dict[str, str] = {}
    collisions: list[dict[str, str]] = []

    for split_name, records in partitions.items():
        local_layouts: set[str] = set()
        local_bases: set[str] = set()
        for r in records:
            cid = str(r.get("case_id", ""))
            bid = str(r.get("base_id", ""))
            lid = str(r.get("layout_id", ""))
            sid = str(r.get("sheet_id", ""))
            ih = str(r.get("image_sha256", ""))

            if cid:
                if cid in seen_case and seen_case[cid] != split_name:
                    collisions.append({"field": "case_id", "value": cid, "splits": f"{seen_case[cid]} vs {split_name}"})
                seen_case[cid] = split_name
            if bid:
                local_bases.add(bid)
            if lid:
                local_layouts.add(lid)
            if sid:
                if sid in seen_sheet and seen_sheet[sid] != split_name:
                    collisions.append({"field": "sheet_id", "value": sid, "splits": f"{seen_sheet[sid]} vs {split_name}"})
                seen_sheet[sid] = split_name
            if ih:
                if ih in seen_hash and seen_hash[ih] != split_name:
                    collisions.append({"field": "image_sha256", "value": ih, "splits": f"{seen_hash[ih]} vs {split_name}"})
                seen_hash[ih] = split_name

        for bid in local_bases:
            if bid in seen_base and seen_base[bid] != split_name:
                collisions.append({"field": "base_id", "value": bid, "splits": f"{seen_base[bid]} vs {split_name}"})
            seen_base[bid] = split_name
        for lid in local_layouts:
            if lid in seen_layout and seen_layout[lid] != split_name:
                collisions.append({"field": "layout_id", "value": lid, "splits": f"{seen_layout[lid]} vs {split_name}"})
            seen_layout[lid] = split_name

    if collisions:
        raise SplitLeakageError(
            f"Detected {len(collisions)} cross-split leakage collision(s): {collisions[:10]}"
        )
    return {
        "leakage_free": True,
        "splits": {k: len(v) for k, v in partitions.items()},
        "total_unique_case_ids": len(seen_case),
        "total_unique_base_ids": len(seen_base),
        "total_unique_layouts": len(seen_layout),
    }


def build_risk_and_audit_split_manifests(
    manifests_dir: Path,
    *,
    seed: int = DEFAULT_SEED,
    counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Create isolated deterministic split specifications for fit (1200), threshold (400), compare (200), audit (500)."""
    if manifests_dir.exists() and any(manifests_dir.glob("split_*.json")):
        raise FileExistsError("Choose a new splits directory")
    manifests_dir.mkdir(parents=True, exist_ok=True)
    target_counts = counts or {
        "fit": 1200,
        "threshold": 400,
        "compare": 200,
        "audit": 500,
    }
    split_layouts = {
        "fit": FIT_LAYOUTS,
        "threshold": THRESHOLD_LAYOUTS,
        "compare": COMPARE_LAYOUTS,
        "audit": AUDIT_LAYOUTS,
    }
    split_seed_offsets = {"fit": 1_100_000, "threshold": 1_200_000, "compare": 1_300_000, "audit": 1_400_000}
    effects = ("blur", "skew", "photocopy", "handwriting", "prompt_injection")
    case_types = ["ordinary_advance", "signed_roundoff", "tax_inclusive", "previous_balance", "off_box_advance"]
    # Realistic mixture including valid cases, emphasis distractors, mild blur, and near-miss unsafe cases
    variant_weights = [
        ("original", 0.45),
        ("emphasis", 0.20),
        ("capture_distraction", 0.15),
        ("conflict", 0.10),
        ("missing_evidence", 0.10),
    ]

    partitions: dict[str, list[dict[str, Any]]] = {}
    manifest_hashes: dict[str, str] = {}

    for split_name, n_cases in target_counts.items():
        rng = random.Random(seed + split_seed_offsets[split_name])
        layouts = [f"v2_{split_name}_{i+1:02d}" for i in range(len(split_layouts[split_name]))]
        capture_rng = random.Random(seed + split_seed_offsets[split_name] + 50000)
        recs: list[dict[str, Any]] = []
        variants_list = [v for v, _ in variant_weights]
        weights_list = [w for _, w in variant_weights]
        for i in range(n_cases):
            lid = layouts[i % len(layouts)]
            ct = case_types[i % len(case_types)]
            var = rng.choices(variants_list, weights=weights_list, k=1)[0]
            base_id = f"v2_{split_name}_base_{i + 1:04d}"
            case_id = f"v2_{split_name}_{i + 1:04d}"
            recs.append(
                {
                    "case_id": case_id,
                    "base_id": base_id,
                    "layout_id": lid,
                    "split": split_name,
                    "case_type": ct,
                    "variant": var,
                    "capture_effect": capture_rng.choice(effects) if var == "capture_distraction" else "none",
                    "case_seed": seed + split_seed_offsets[split_name] + i,
                }
            )
        partitions[split_name] = recs
        payload = {
            "split": split_name,
            "seed": seed + split_seed_offsets[split_name],
            "count": len(recs),
            "layouts": layouts,
            "cases": recs,
        }
        payload["manifest_hash"] = sha256_json(payload)
        manifest_hashes[split_name] = payload["manifest_hash"]
        (manifests_dir / f"split_{split_name}.json").write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )

    report = verify_no_split_leakage(partitions)
    report["manifest_hashes"] = manifest_hashes
    (manifests_dir / "split_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build PatramGuard isolated splits and role-swap pairs")
    parser.add_argument("--config", required=False, default="config/dev.json")
    parser.add_argument("--make-splits", action="store_true")
    parser.add_argument("--make-role-pairs", action="store_true")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)

    archiver = RunArchiver(stage="splits", tag="challenges", reader="fixture", scientific_status="dev")
    with archiver:
        return _generate(args, archiver)


def _generate(args, archiver):
    root = Path("work") / archiver.run_id
    print(f"New development manifests in {root}")
    summary: dict[str, Any] = {}
    if args.make_splits:
        summary["splits"] = build_risk_and_audit_split_manifests(root, seed=args.seed)
    if args.make_role_pairs:
        summary["roles"] = generate_role_swap_suite(
            root / "roles", root / "roles.json", n_pairs=40, seed=args.seed
        )
        # Re-verify zero leakage across role pairs and risk splits
        partitions: dict[str, list[dict[str, Any]]] = {"roles": summary["roles"]["cases"]}
        for sp in ("fit", "threshold", "compare", "audit"):
            p = root / f"split_{sp}.json"
            if p.exists():
                partitions[sp] = json.loads(p.read_text(encoding="utf-8"))["cases"]
        summary["cross_partition_check"] = verify_no_split_leakage(partitions)

    for manifest in root.glob("*.json"):
        archiver.copy_into_artifacts(manifest)
    archiver.finalize(
        exit_code=0,
        run_status="complete",
        metrics=summary,
        note="Generated isolated split manifests and/or 40 pixel-verified role-swap pairs",
        log_milestone=True,
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "roles"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
