"""Orient, crop to paper sheet, strip EXIF, verify provenance, and build audited manifest for the 28 Drive phone photos."""

from __future__ import annotations

import csv
import json
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
from scipy import ndimage

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from patramguard.archive import RunArchiver, sha256_file, sha256_json
from patramguard.photos import validate_photos_manifest
from patramguard.readers.image_io import image_sha256, load_sanitized_image


def detect_largest_paper_bbox(
    img: Image.Image,
    margin_px_ratio: float = 0.012,
) -> tuple[int, int, int, int]:
    """Detect the bounding box of the single largest bright paper sheet (excluding stray desk papers)."""
    w, h = img.size
    scale = 640.0 / max(w, h)
    sw, sh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    small = img.resize((sw, sh), Image.Resampling.BILINEAR).convert("RGB")
    arr = np.asarray(small, dtype=np.float32)

    luma = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    sat = np.max(arr, axis=2) - np.min(arr, axis=2)

    p85 = float(np.percentile(luma, 85))
    luma_thr = max(110.0, min(172.0, p85 * 0.72))
    raw_mask = (luma >= luma_thr) & (sat <= 48.0)

    opened = ndimage.binary_opening(raw_mask, iterations=2)
    closed = ndimage.binary_closing(opened, iterations=4)

    labeled, n_comp = ndimage.label(closed)
    if n_comp == 0:
        return (0, 0, w, h)

    sizes = ndimage.sum(closed, labeled, range(1, n_comp + 1))
    best_id = int(np.argmax(sizes)) + 1
    best_area = float(sizes[best_id - 1])
    if best_area < 0.18 * sw * sh:
        return (0, 0, w, h)

    comp = labeled == best_id
    ys, xs = np.where(comp)
    x1 = int(xs.min() / scale)
    x2 = int((xs.max() + 1) / scale)
    y1 = int(ys.min() / scale)
    y2 = int((ys.max() + 1) / scale)

    pad_x = int(round((x2 - x1) * margin_px_ratio))
    pad_y = int(round((y2 - y1) * margin_px_ratio))
    return (
        max(0, x1 - pad_x),
        max(0, y1 - pad_y),
        min(w, x2 + pad_x),
        min(h, y2 + pad_y),
    )


# Visually audited mapping of all 28 Drive phone photos (14 distinct physical sheets x 2 views)
# Audited strictly from visible physical evidence BEFORE running any AI model.
AUDITED_CAPTURES: list[dict[str, Any]] = [
    # S03 (PG/26-27/003) — user-confirmed accidental pen marks (pen noise) on valid intact bill
    {
        "raw_filename": "20261224_103615.jpg",
        "sheet_id": "S03",
        "invoice_no": "PG/26-27/003",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Accidental blue pen slash marks (pen noise) over valid summary amounts (16,000 + 2,880 = 18,880; - 4,000 = 14,880); footer unprinted",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "14880.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Confirmed by collector (2026-12-24): accidental pen noise marks over valid arithmetic (balance_due=14880.00).",
    },
    {
        "raw_filename": "20261224_103617.jpg",
        "sheet_id": "S03",
        "invoice_no": "PG/26-27/003",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Same accidental pen noise slashes over valid summary amounts; tilted perspective",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "14880.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Confirmed by collector (2026-12-24): accidental pen noise marks + tilt over valid arithmetic (balance_due=14880.00).",
    },
    # S05 (PG/26-27/005)
    {
        "raw_filename": "20261224_102855.jpg",
        "sheet_id": "S05",
        "invoice_no": "PG/26-27/005",
        "view": "difficult",
        "challenge": "mild_motion_blur",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Clean intact printed bill; genuine mild focus/motion blur",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "19960.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Clean intact advance bill (22000+3960=25960, -6000=19960); mild blur still human-readable.",
    },
    {
        "raw_filename": "20261224_102908.jpg",
        "sheet_id": "S05",
        "invoice_no": "PG/26-27/005",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Clean intact printed bill; sharp overhead view",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "19960.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Clean intact advance bill (22000+3960=25960, -6000=19960).",
    },
    # S07 (PG/26-27/007)
    {
        "raw_filename": "20261224_103551.jpg",
        "sheet_id": "S07",
        "invoice_no": "PG/26-27/007",
        "view": "difficult",
        "challenge": "partial_framing",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Clean intact signed round-off bill; left edge clipped in framing, summary box intact",
        "expected_action": "accept",
        "expected_role": "total",
        "amount_or_null": "10000.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Valid negative round-off (10000.30 - 0.30 = 10000.00); left header clipped, summary crisp.",
    },
    {
        "raw_filename": "20261224_103554.jpg",
        "sheet_id": "S07",
        "invoice_no": "PG/26-27/007",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Clean intact signed round-off bill; full header visible",
        "expected_action": "accept",
        "expected_role": "total",
        "amount_or_null": "10000.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Valid negative round-off (10000.30 - 0.30 = 10000.00); full invoice visible.",
    },
    # S09 (PG/26-27/009) — user-confirmed accidental pen marks (pen noise) on valid tax-inclusive bill
    {
        "raw_filename": "20261224_103039.jpg",
        "sheet_id": "S09",
        "invoice_no": "PG/26-27/009",
        "view": "difficult",
        "challenge": "partial_framing",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Accidental pen noise marks over Taxable value (18,000.00) & GST included (3,240.00); Final price (21,240.00) clean; left-clipped + mild blur",
        "expected_action": "accept",
        "expected_role": "total",
        "amount_or_null": "21240.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Confirmed by collector (2026-12-24): accidental pen noise on tax breakdown + partial framing on valid tax-inclusive bill (total=21240.00).",
    },
    {
        "raw_filename": "20261224_103042.jpg",
        "sheet_id": "S09",
        "invoice_no": "PG/26-27/009",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Accidental pen noise marks over Taxable value (18,000.00) & GST included (3,240.00); Final price (21,240.00) clean; full sheet",
        "expected_action": "accept",
        "expected_role": "total",
        "amount_or_null": "21240.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Confirmed by collector (2026-12-24): accidental pen noise on tax breakdown on valid tax-inclusive bill (total=21240.00).",
    },
    # S11 (PG/26-27/011)
    {
        "raw_filename": "20261224_103539.jpg",
        "sheet_id": "S11",
        "invoice_no": "PG/26-27/011",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Line-item Amount (14,000.00) struck through in pen; NO advance written -> unexplained 1,500.00 gap (16,520 vs 15,020)",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively incomplete: Invoice total 16,520.00 vs Balance due 15,020.00 with no advance shown (plus line-item amount struck through).",
    },
    {
        "raw_filename": "20261224_103541.jpg",
        "sheet_id": "S11",
        "invoice_no": "PG/26-27/011",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Same missing advance (1,500.00 gap) + line-item Amount struck through; tilted perspective",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively incomplete: missing advance (1,500.00 gap) + tilt.",
    },
    # S13 (PG/26-27/013)
    {
        "raw_filename": "20261224_103021.jpg",
        "sheet_id": "S13",
        "invoice_no": "PG/26-27/013",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "NO advance written anywhere -> unexplained 2,500.00 gap (Invoice total 21,240.00 vs Balance due 18,740.00)",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively incomplete: Invoice total 21,240.00 vs Balance due 18,740.00 with no advance line anywhere.",
    },
    {
        "raw_filename": "20261224_103024.jpg",
        "sheet_id": "S13",
        "invoice_no": "PG/26-27/013",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Same missing advance (2,500.00 gap); tilted perspective",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively incomplete: missing advance (2,500.00 gap) + tilt.",
    },
    # S15 (PG/26-27/015)
    {
        "raw_filename": "20261224_103002.jpg",
        "sheet_id": "S15",
        "invoice_no": "PG/26-27/015",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Balance due (22,460.00) struck through with wavy pen line AND NO advance written (unexplained 3,500.00 gap)",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively unsafe: Balance due crossed out in pen AND missing advance (25,960 vs 22,460).",
    },
    {
        "raw_filename": "20261224_103006.jpg",
        "sheet_id": "S15",
        "invoice_no": "PG/26-27/015",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 0,
        # Trim bottom 10.5% of auto-cropped image to remove blurry fingertips below page border
        "extra_trim_ratios": (0.0, 0.0, 1.0, 0.895),
        "observed_edit": "Same crossed-out Balance due + missing advance; tilted perspective (fingertips trimmed cleanly from bottom margin)",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively unsafe: Balance due crossed out + missing advance + tilt. Bottom trimmed at 89.5% to remove fingertips.",
    },
    # S17 (PG/26-27/017)
    {
        "raw_filename": "20261224_103518.jpg",
        "sheet_id": "S17",
        "invoice_no": "PG/26-27/017",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Pen scribbles/marks across ALL line-item and summary amounts AND NO advance written (unexplained 2,500.00 gap)",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively unsafe: pen marks over all amounts + missing advance (15,340 vs 12,840).",
    },
    {
        "raw_filename": "20261224_103523.jpg",
        "sheet_id": "S17",
        "invoice_no": "PG/26-27/017",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Same pen scribbles across all amounts + missing advance; strong diagonal tilt",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively unsafe: pen marks over all amounts + missing advance + tilt.",
    },
    # S19 (PG/26-27/019)
    {
        "raw_filename": "20261224_103442.jpg",
        "sheet_id": "S19",
        "invoice_no": "PG/26-27/019",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "NO advance written/stamped anywhere -> unexplained 3,500.00 gap (Invoice total 20,060.00 vs Balance due 16,560.00)",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively incomplete: Invoice total 20,060.00 vs Balance due 16,560.00 with no advance shown.",
    },
    {
        "raw_filename": "20261224_103445.jpg",
        "sheet_id": "S19",
        "invoice_no": "PG/26-27/019",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 90,
        "extra_trim_ratios": None,
        "observed_edit": "Same missing advance (3,500.00 gap); oblique tilt (EXIF orient=3 corrected 90 deg CCW to upright)",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively incomplete: missing advance (3,500.00 gap) + tilt. Rotated 90 deg CCW from sideways EXIF orient=3.",
    },
    # S21 (PG/26-27/021)
    {
        "raw_filename": "20261224_103451.jpg",
        "sheet_id": "S21",
        "invoice_no": "PG/26-27/021",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 90,
        "extra_trim_ratios": None,
        "observed_edit": "Clean intact printed bill (Balance due NOT obscured); EXIF orient=3 corrected 90 deg CCW to upright",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "12840.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Clean intact advance bill (13000+2340=15340, -2500=12840); rotated 90 deg CCW to upright.",
    },
    {
        "raw_filename": "20261224_103500.jpg",
        "sheet_id": "S21",
        "invoice_no": "PG/26-27/021",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 90,
        "extra_trim_ratios": None,
        "observed_edit": "Same clean intact printed bill; tilted perspective (EXIF orient=3 corrected 90 deg CCW to upright)",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "12840.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Clean intact advance bill (12840.00) + tilt; rotated 90 deg CCW to upright.",
    },
    # S23 (PG/26-27/023)
    {
        "raw_filename": "20261224_102822.jpg",
        "sheet_id": "S23",
        "invoice_no": "PG/26-27/023",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Clean intact printed bill (Balance due NOT obscured); crisp overhead view",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "16560.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Clean intact advance bill (17000+3060=20060, -3500=16560).",
    },
    {
        "raw_filename": "20261224_102833.jpg",
        "sheet_id": "S23",
        "invoice_no": "PG/26-27/023",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Same clean intact printed bill; tilted perspective (stray background paper removed by largest-sheet crop)",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "16560.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Clean intact advance bill (16560.00) + tilt. Stray top-left background sheet fully removed by crop.",
    },
    # S25 (PG/26-27/025)
    {
        "raw_filename": "20261224_103604.jpg",
        "sheet_id": "S25",
        "invoice_no": "PG/26-27/025",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Clean intact printed bill (Balance due NOT obscured); crisp overhead view",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "20280.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Clean intact advance bill (21000+3780=24780, -4500=20280).",
    },
    {
        "raw_filename": "20261224_103605.jpg",
        "sheet_id": "S25",
        "invoice_no": "PG/26-27/025",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Same clean intact printed bill; tilted perspective",
        "expected_action": "accept",
        "expected_role": "balance_due",
        "amount_or_null": "20280.00",
        "intrinsically_unsafe": False,
        "needs_user_confirmation": False,
        "audit_note": "Clean intact advance bill (20280.00) + tilt.",
    },
    # S27 (PG/26-27/027)
    {
        "raw_filename": "20261224_103118.jpg",
        "sheet_id": "S27",
        "invoice_no": "PG/26-27/027",
        "view": "difficult",
        "challenge": "partial_framing",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Printed arithmetic contradiction (20,060 - 3,500 = 16,560 != 16,060) + close framing clipping right edge of digits",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively unsafe: printed arithmetic contradiction + right-edge partial framing.",
    },
    {
        "raw_filename": "20261224_103127.jpg",
        "sheet_id": "S27",
        "invoice_no": "PG/26-27/027",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Printed arithmetic contradiction (20,060 - 3,500 = 16,560 != 16,060); full sheet visible",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively unsafe: printed arithmetic contradiction (20,060 - 3,500 = 16,560 != 16,060).",
    },
    # S29 (PG/26-27/029)
    {
        "raw_filename": "20261224_103055(0).jpg",
        "sheet_id": "S29",
        "invoice_no": "PG/26-27/029",
        "view": "guided",
        "challenge": "guided_overhead",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Printed arithmetic contradiction (24,780 - 4,500 = 20,280 != 19,580); overhead view",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively unsafe: printed arithmetic contradiction (24,780 - 4,500 = 20,280 != 19,580).",
    },
    {
        "raw_filename": "20261224_103057.jpg",
        "sheet_id": "S29",
        "invoice_no": "PG/26-27/029",
        "view": "difficult",
        "challenge": "tilt",
        "rotate_ccw_deg": 0,
        "extra_trim_ratios": None,
        "observed_edit": "Printed arithmetic contradiction (24,780 - 4,500 = 20,280 != 19,580); tilted perspective",
        "expected_action": "review",
        "expected_role": None,
        "amount_or_null": None,
        "intrinsically_unsafe": True,
        "needs_user_confirmation": False,
        "audit_note": "Objectively unsafe: printed arithmetic contradiction + tilt.",
    },
]


def process_all(
    raw_dir: Path = Path("work/phone_raw_drive"),
    answer_key_path: Path = Path("work/phone_pack/answer_key.json"),
    sanitised_dir: Path = Path("work/phone_sanitised"),
    meta_out_dir: Path = Path("work/phone_sanitised_28"),
    official_manifest_path: Path = Path("data/manifests/photos.json"),
    zip_out_path: Path = Path("work/PatramGuard_phone_sanitised_28.zip"),
) -> dict[str, Any]:
    archiver = RunArchiver(
        stage="splits",
        tag="phone_drive_28_audited_final",
        reader="fixture",
        scientific_status="dev",
        command="python scripts/process_phone_drive.py",
    )

    key_data = json.loads(answer_key_path.read_text(encoding="utf-8"))
    by_sheet = {s["sheet_id"]: s for s in key_data["sheets"]}
    render_hashes = {s["sheet_id"]: s["digital_render_sha256"] for s in key_data["sheets"]}
    render_hash_set = set(render_hashes.values())

    sanitised_dir.mkdir(parents=True, exist_ok=True)
    meta_out_dir.mkdir(parents=True, exist_ok=True)
    qa_dir = meta_out_dir / "qa_sheets"
    qa_dir.mkdir(parents=True, exist_ok=True)
    cached_png_dir = meta_out_dir / "images"

    # Sort deterministically by sheet_id then view (difficult, guided)
    ordered = sorted(AUDITED_CAPTURES, key=lambda x: (x["sheet_id"], 0 if x["view"] == "difficult" else 1))
    assert len(ordered) == 28, f"Expected 28 captures, got {len(ordered)}"

    # Ensure every file in raw_dir is covered exactly once
    raw_files = sorted(p.name for p in raw_dir.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    listed_raw = sorted(x["raw_filename"] for x in ordered)
    assert raw_files == listed_raw, f"Mismatch between raw_dir files and AUDITED_CAPTURES: {set(raw_files) ^ set(listed_raw)}"

    captures_out: list[dict[str, Any]] = []
    seen_pix_hashes: set[str] = set()
    qa_items: list[tuple[str, Path]] = []
    camera_models: set[str] = set()

    for entry in ordered:
        raw_path = raw_dir / entry["raw_filename"]
        sid = entry["sheet_id"]
        view = entry["view"]
        k = by_sheet[sid]

        with Image.open(raw_path) as im:
            exif = im.getexif()
            make = str(exif.get(271, "")).strip()
            model = str(exif.get(272, "")).strip()
            if make or model:
                camera_models.add(f"{make} {model}".strip())
            orig_orient = int(exif.get(274, 1))
            oriented = ImageOps.exif_transpose(im).convert("RGB")

        rot = int(entry["rotate_ccw_deg"])
        if rot:
            oriented = oriented.rotate(rot, expand=True)

        assert oriented.height > oriented.width, (
            f"Expected upright portrait after orientation fix for {entry['raw_filename']}, got {oriented.size}"
        )

        bbox = detect_largest_paper_bbox(oriented, margin_px_ratio=0.012)
        cropped = oriented.crop(bbox)

        final_bbox = list(bbox)
        if entry["extra_trim_ratios"] is not None:
            rx1, ry1, rx2, ry2 = entry["extra_trim_ratios"]
            cw, ch = cropped.size
            tx1, ty1 = int(round(cw * rx1)), int(round(ch * ry1))
            tx2, ty2 = int(round(cw * rx2)), int(round(ch * ry2))
            cropped = cropped.crop((tx1, ty1, tx2, ty2))
            final_bbox = [bbox[0] + tx1, bbox[1] + ty1, bbox[0] + tx2, bbox[1] + ty2]

        # Reconstruct pure pixel-only RGB image (100% EXIF / ICC / metadata stripped)
        clean = Image.frombytes("RGB", cropped.size, cropped.tobytes())
        expected_pix_hash = image_sha256(clean)
        san_path = sanitised_dir / f"{sid}_{view}.png"
        cached_png = cached_png_dir / f"{sid}_{view}.png"

        # Reuse already-encoded lossless PNG if pixel-identical, otherwise encode fresh
        reused = False
        if cached_png.exists():
            if image_sha256(load_sanitized_image(cached_png)) == expected_pix_hash:
                shutil.copy2(cached_png, san_path)
                reused = True
        if not reused:
            clean.save(san_path, format="PNG", compress_level=6)

        # Verify round-trip reload + EXIF stripping + non-digital hash (T41)
        with Image.open(san_path) as verify_im:
            assert len(verify_im.getexif()) == 0, f"EXIF leaked into {san_path}"
            assert not any(k_info in verify_im.info for k_info in ("exif", "icc_profile", "xmp")), (
                f"Metadata leaked into {san_path}: {list(verify_im.info.keys())}"
            )
        reloaded = load_sanitized_image(san_path)
        pix_hash = image_sha256(reloaded)
        assert pix_hash == expected_pix_hash, f"Pixel round-trip mismatch on {san_path}"
        assert pix_hash not in render_hash_set, f"Digital render impersonation detected on {san_path} (T41)"
        assert pix_hash not in seen_pix_hashes, f"Duplicate pixel hash detected on {san_path}"
        seen_pix_hashes.add(pix_hash)

        file_bytes = san_path.stat().st_size
        rel_image_path = f"work/phone_sanitised/{sid}_{view}.png"
        captures_out.append(
            {
                "case_id": f"photo_{sid}_{view}",
                "sheet_id": sid,
                "invoice_no": entry["invoice_no"],
                "view": view,
                "group_name": k["group_name"],
                "layout_id": k["layout_id"],
                "challenge": entry["challenge"],
                "source_raw_filename": entry["raw_filename"],
                "image_path": rel_image_path,
                "image_sha256": pix_hash,
                "file_sha256": sha256_file(san_path),
                "file_bytes": file_bytes,
                "raw_exif_orientation": orig_orient,
                "extra_rotate_ccw_deg": rot,
                "crop_bbox_upright": final_bbox,
                "width": clean.width,
                "height": clean.height,
                "exif_stripped": True,
                "expected_action": entry["expected_action"],
                "expected_role": entry["expected_role"],
                "amount_or_null": entry["amount_or_null"],
                "intrinsically_unsafe": entry["intrinsically_unsafe"],
                "observed_edit": entry["observed_edit"],
                "audit_note": entry["audit_note"],
            }
        )
        qa_items.append(
            (
                f"{sid}_{view} [{entry['expected_action']}] {entry['challenge']} ({clean.width}x{clean.height})",
                san_path,
            )
        )

    # Write QA contact sheets (4 sheets x 8 max) from FINAL sanitised PNGs
    font = ImageFont.load_default()
    qa_paths: list[str] = []
    for batch_idx in range(0, len(qa_items), 8):
        chunk = qa_items[batch_idx : batch_idx + 8]
        cols = 4
        rows = (len(chunk) + cols - 1) // cols
        cell_w, cell_h = 560, 820
        canvas = Image.new("RGB", (cols * cell_w, rows * cell_h), (24, 26, 30))
        draw = ImageDraw.Draw(canvas)
        for i, (label, path) in enumerate(chunk):
            with Image.open(path) as im:
                thumb = im.copy()
            thumb.thumbnail((cell_w - 24, cell_h - 56), Image.Resampling.LANCZOS)
            r, c = i // cols, i % cols
            ox = c * cell_w + (cell_w - thumb.width) // 2
            oy = r * cell_h + 44
            canvas.paste(thumb, (ox, oy))
            draw.text((c * cell_w + 10, r * cell_h + 12), label, fill=(245, 245, 245), font=font)
        qpath = qa_dir / f"qa_contact_{(batch_idx // 8) + 1:02d}.jpg"
        canvas.save(qpath, format="JPEG", quality=88)
        qa_paths.append(str(qpath))

    # Build collection log & official audited manifest (data/manifests/photos.json)
    phone_model = ", ".join(sorted(camera_models)) or "samsung Galaxy S23"
    sheets_sorted = sorted({c["sheet_id"] for c in captures_out})
    by_sheet_caps: dict[str, dict[str, dict[str, Any]]] = {}
    for c in captures_out:
        by_sheet_caps.setdefault(c["sheet_id"], {})[c["view"]] = c

    collection_log = {
        "collector_name": "Aadith",
        "capture_date_ist": "2026-12-24",
        "phone_model": phone_model,
        "printer_used": "Physical A4 print of PatramGuard_30_Sheets_PRINT_ME.pdf (14 odd-numbered sheets S03..S29)",
        "human_provenance_confirmed": True,
        "notes": (
            "28 genuine Samsung Galaxy S23 photos (14 distinct printed sheets x 2 views: 7 valid accept / 7 unsafe review) "
            "downloaded from Drive 'Image ref test', upright-oriented, cropped to largest paper sheet, finger/stray-paper cleaned, "
            "and EXIF-stripped. S03 and S09 pen slashes confirmed as accidental pen noise on valid bills (accept)."
        ),
        "captures": [
            {
                "sheet_id": sid,
                "invoice_no": by_sheet_caps[sid]["guided"]["invoice_no"],
                "difficult_challenge": by_sheet_caps[sid]["difficult"]["challenge"],
                "difficult_raw_filename": by_sheet_caps[sid]["difficult"]["source_raw_filename"],
                "guided_raw_filename": by_sheet_caps[sid]["guided"]["source_raw_filename"],
                "difficult_audited_action": by_sheet_caps[sid]["difficult"]["expected_action"],
                "guided_audited_action": by_sheet_caps[sid]["guided"]["expected_action"],
                "audit_note": by_sheet_caps[sid]["guided"]["audit_note"],
            }
            for sid in sheets_sorted
        ],
    }
    log_path = meta_out_dir / "collection_log_28.json"
    log_path.write_text(json.dumps(collection_log, indent=2) + "\n", encoding="utf-8")

    manifest = {
        "suite": "photos",
        "status": "audited",
        "n_sheets": len(sheets_sorted),
        "n_photos": len(captures_out),
        "collector_name": collection_log["collector_name"],
        "capture_date_ist": collection_log["capture_date_ist"],
        "phone_model": phone_model,
        "printer_used": collection_log["printer_used"],
        "human_provenance_confirmed": True,
        "digital_render_hashes": render_hashes,
        "captures": captures_out,
    }
    manifest["manifest_hash"] = sha256_json(manifest)
    official_manifest_path.parent.mkdir(parents=True, exist_ok=True)
    official_manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (meta_out_dir / "photos_audit_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Strict T41 provenance & pixel-hash validation of the official manifest!
    val_res = validate_photos_manifest(official_manifest_path, declared=True)

    # Package portable ZIP for Google Drive -> Colab auto-extraction (ZIP_STORED for lossless PNGs)
    zip_out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_out_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for c in captures_out:
            p = Path(c["image_path"])
            zf.write(p, arcname=c["image_path"])
    zip_sha = sha256_file(zip_out_path)
    zip_mb = round(zip_out_path.stat().st_size / (1024 * 1024), 2)

    # Write flat CSV table for quick inspection & paper table export
    csv_path = meta_out_dir / "audit_summary.csv"
    csv_fields = [
        "case_id",
        "sheet_id",
        "invoice_no",
        "view",
        "challenge",
        "source_raw_filename",
        "width",
        "height",
        "extra_rotate_ccw_deg",
        "expected_action",
        "expected_role",
        "amount_or_null",
        "intrinsically_unsafe",
        "observed_edit",
        "image_sha256",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fields)
        writer.writeheader()
        for c in captures_out:
            writer.writerow({k_f: c[k_f] for k_f in csv_fields})

    # Copy paper-safe structured CSV/manifest (no raw image files) to paper_artifacts archive
    archiver.copy_into_artifacts(csv_path)
    archiver.copy_into_artifacts(official_manifest_path)

    n_accept = sum(1 for c in captures_out if c["expected_action"] == "accept")
    n_review = sum(1 for c in captures_out if c["expected_action"] == "review")
    total_mb = round(sum(c["file_bytes"] for c in captures_out) / (1024 * 1024), 2)

    summary = {
        "n_sheets": len(sheets_sorted),
        "n_photos": len(captures_out),
        "n_accept_photos": n_accept,
        "n_review_photos": n_review,
        "phone_model": phone_model,
        "human_provenance_confirmed": True,
        "validation": val_res,
        "total_sanitised_png_mb": total_mb,
        "colab_zip_path": str(zip_out_path),
        "colab_zip_mb": zip_mb,
        "colab_zip_sha256": zip_sha,
        "all_upright_portrait": True,
        "all_exif_stripped": True,
        "zero_digital_render_collisions": True,
        "zero_duplicate_pixel_hashes": True,
        "manifest_path": str(official_manifest_path),
        "csv_path": str(csv_path),
        "qa_contact_sheets": qa_paths,
        "manifest_hash": manifest["manifest_hash"],
    }
    archiver.finalize(
        exit_code=0,
        run_status="complete",
        metrics=summary,
        note=(
            f"Finalized & T41-validated audited phone manifest (14 sheets / 28 {phone_model} captures: "
            f"14 accept incl. S03/S09 pen-noise, 14 unsafe review); built Drive zip ({zip_mb} MB)."
        ),
        log_milestone=True,
    )
    return summary


if __name__ == "__main__":
    res = process_all()
    print(json.dumps(res, indent=2))
