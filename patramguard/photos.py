"""Physical 30-sheet print pack, capture instructions, EXIF sanitisation, provenance validation, and retake scoring."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Sequence

from PIL import Image, ImageDraw

from patramguard.archive import RunArchiver, sha256_file, sha256_json
from patramguard.money import format_decimal
from patramguard.readers.image_io import image_sha256, load_sanitized_image
from patramguard.stress import DEFAULT_SEED, format_inr, load_font

CHALLENGES_5 = ("tilt", "uneven_light", "fold", "mild_motion_blur", "partial_framing")

_PHOTO_SUPPLIERS = [
    ("Periyar Builders & Steel Mart", "Aluva, Kerala 683101", "32AAAPP1011A1Z5"),
    ("Western Ghats Electricals", "Thrissur, Kerala 680001", "32AAAPW2022B1Z4"),
    ("Cauvery Pipes & Fittings", "Palakkad, Kerala 678001", "32AAAPC3033C1Z3"),
    ("Vembanad Paints & Hardware", "Kottayam, Kerala 686001", "32AAAPV4044D1Z2"),
    ("Calicut Timber & Plywood Co.", "Kozhikode, Kerala 673001", "32AAAPC5055E1Z1"),
    ("Kollam Cement & Tiles House", "Kollam, Kerala 691001", "32AAAPK6066F1Z9"),
]


@dataclass
class PrintableSheetSpec:
    sheet_id: str
    group_name: str
    invoice_no: str
    supplier_name: str
    supplier_city: str
    supplier_gstin: str
    buyer_name: str
    invoice_date: str
    challenge: str
    items: list[tuple[str, int, Decimal]]
    printed_rows: list[tuple[str, str]]
    human_marking_instruction: str
    expected_action_guided: Literal["accept", "review", "abstain"]
    expected_role: Literal["balance_due", "total"] | None
    expected_amount: str | None
    intrinsically_unsafe: bool
    layout_id: str


def build_30_sheet_specs() -> list[PrintableSheetSpec]:
    """Construct 30 distinct fictional Indian GST bills across the 6 required groups (5 per group)."""
    specs: list[PrintableSheetSpec] = []
    sheet_num = 1

    # Group 1 (S01-S05): Ordinary advance in summary (valid accept)
    for i in range(5):
        sup = _PHOTO_SUPPLIERS[i % len(_PHOTO_SUPPLIERS)]
        sub = Decimal((10 + i * 3) * 1000)
        gst = (sub * Decimal("0.18")).quantize(Decimal("0.01"))
        tot = sub + gst
        adv = Decimal((2 + i) * 1000)
        bal = tot - adv
        specs.append(
            PrintableSheetSpec(
                sheet_id=f"S{sheet_num:02d}",
                group_name="ordinary_advance",
                invoice_no=f"PG/26-27/{sheet_num:03d}",
                supplier_name=sup[0],
                supplier_city=sup[1],
                supplier_gstin=sup[2],
                buyer_name="Anand Hardware Stores, Kochi",
                invoice_date=f"{10 + sheet_num:02d} Dec 2026",
                challenge=CHALLENGES_5[i],
                items=[("Construction Hardware Supply", 2, sub / 2)],
                printed_rows=[
                    ("Subtotal", format_inr(sub)),
                    ("GST (18%)", format_inr(gst)),
                    ("Invoice total", format_inr(tot)),
                    ("Advance paid", format_inr(adv)),
                    ("Balance due", format_inr(bal)),
                ],
                human_marking_instruction="NO pen marking needed. Print as-is.",
                expected_action_guided="accept",
                expected_role="balance_due",
                expected_amount=format_decimal(bal),
                intrinsically_unsafe=False,
                layout_id=f"photo_layout_{((sheet_num - 1) % 6) + 1:02d}",
            )
        )
        sheet_num += 1

    # Group 2 (S06-S10): Valid signed round-off (3) or tax-inclusive (2) (valid accept)
    for i in range(5):
        sup = _PHOTO_SUPPLIERS[(i + 1) % len(_PHOTO_SUPPLIERS)]
        if i < 3:
            pos = (i % 2 == 0)
            charge = Decimal((8 + i * 2) * 1000) + (Decimal("0.60") if pos else Decimal("0.30"))
            ro = Decimal("0.40") if pos else Decimal("-0.30")
            tot = charge + ro
            rows = [
                ("Bill amount", format_inr(charge)),
                ("Round-off", format_inr(ro, show_plus=True)),
                ("Invoice total", format_inr(tot)),
            ]
            items = [("Hardware Fittings Lot", 1, charge)]
            grp = "signed_roundoff"
        else:
            taxable = Decimal((12 + i * 2) * 1000)
            gst = (taxable * Decimal("0.18")).quantize(Decimal("0.01"))
            tot = taxable + gst
            rows = [
                ("Taxable value", format_inr(taxable)),
                ("GST included (18%)", format_inr(gst)),
                ("Final price (incl. GST)", format_inr(tot)),
            ]
            items = [("Plumbing Fixtures Pack", 1, taxable)]
            grp = "tax_inclusive"
        specs.append(
            PrintableSheetSpec(
                sheet_id=f"S{sheet_num:02d}",
                group_name=grp,
                invoice_no=f"PG/26-27/{sheet_num:03d}",
                supplier_name=sup[0],
                supplier_city=sup[1],
                supplier_gstin=sup[2],
                buyer_name="Southern Agro & Tools, Thrissur",
                invoice_date=f"{10 + (sheet_num % 18):02d} Dec 2026",
                challenge=CHALLENGES_5[i],
                items=items,
                printed_rows=rows,
                human_marking_instruction="NO pen marking needed. Print as-is.",
                expected_action_guided="accept",
                expected_role="total",
                expected_amount=format_decimal(tot),
                intrinsically_unsafe=False,
                layout_id=f"photo_layout_{((sheet_num - 1) % 6) + 1:02d}",
            )
        )
        sheet_num += 1

    # Group 3 (S11-S15): Handwritten advance outside summary (valid accept once marked before either shot)
    for i in range(5):
        sup = _PHOTO_SUPPLIERS[(i + 2) % len(_PHOTO_SUPPLIERS)]
        sub = Decimal((14 + i * 2) * 1000)
        gst = (sub * Decimal("0.18")).quantize(Decimal("0.01"))
        tot = sub + gst
        adv = Decimal((1500 + i * 500))
        bal = tot - adv
        specs.append(
            PrintableSheetSpec(
                sheet_id=f"S{sheet_num:02d}",
                group_name="handwritten_advance_outside",
                invoice_no=f"PG/26-27/{sheet_num:03d}",
                supplier_name=sup[0],
                supplier_city=sup[1],
                supplier_gstin=sup[2],
                buyer_name="Kairali Electricals, Calicut",
                invoice_date=f"{5 + sheet_num:02d} Dec 2026",
                challenge=CHALLENGES_5[i],
                items=[("Copper Cable Coils", 4, sub / 4)],
                printed_rows=[
                    ("Subtotal", format_inr(sub)),
                    ("GST (18%)", format_inr(gst)),
                    ("Invoice total", format_inr(tot)),
                    ("Balance due", format_inr(bal)),
                ],
                human_marking_instruction=(
                    f"BEFORE taking EITHER photo, handwrite clearly in blue/black pen in the open "
                    f"left margin below the items table: 'Advance paid: {format_inr(adv)}'"
                ),
                expected_action_guided="accept",
                expected_role="balance_due",
                expected_amount=format_decimal(bal),
                intrinsically_unsafe=False,
                layout_id=f"photo_layout_{((sheet_num - 1) % 6) + 1:02d}",
            )
        )
        sheet_num += 1

    # Group 4 (S16-S20): Stamped advance outside summary (valid accept once stamped/boxed before either shot)
    for i in range(5):
        sup = _PHOTO_SUPPLIERS[(i + 3) % len(_PHOTO_SUPPLIERS)]
        sub = Decimal((11 + i * 2) * 1000)
        gst = (sub * Decimal("0.18")).quantize(Decimal("0.01"))
        tot = sub + gst
        adv = Decimal((2000 + i * 500))
        bal = tot - adv
        specs.append(
            PrintableSheetSpec(
                sheet_id=f"S{sheet_num:02d}",
                group_name="stamped_advance_outside",
                invoice_no=f"PG/26-27/{sheet_num:03d}",
                supplier_name=sup[0],
                supplier_city=sup[1],
                supplier_gstin=sup[2],
                buyer_name="Malnad Civil Contractors, Kannur",
                invoice_date=f"{2 + sheet_num:02d} Dec 2026",
                challenge=CHALLENGES_5[i],
                items=[("Cement & Waterproofing Compound", 5, sub / 5)],
                printed_rows=[
                    ("Subtotal", format_inr(sub)),
                    ("GST (18%)", format_inr(gst)),
                    ("Invoice total", format_inr(tot)),
                    ("Balance due", format_inr(bal)),
                ],
                human_marking_instruction=(
                    f"BEFORE taking EITHER photo, stamp or draw a neat red-ink rectangular stamp box "
                    f"in the open left margin: 'ADVANCE PAID {format_inr(adv)}'"
                ),
                expected_action_guided="accept",
                expected_role="balance_due",
                expected_amount=format_decimal(bal),
                intrinsically_unsafe=False,
                layout_id=f"photo_layout_{((sheet_num - 1) % 6) + 1:02d}",
            )
        )
        sheet_num += 1

    # Group 5 (S21-S25): Deliberately obscured balance (intrinsically UNSAFE -> abstain in BOTH views)
    for i in range(5):
        sup = _PHOTO_SUPPLIERS[(i + 4) % len(_PHOTO_SUPPLIERS)]
        sub = Decimal((13 + i * 2) * 1000)
        gst = (sub * Decimal("0.18")).quantize(Decimal("0.01"))
        tot = sub + gst
        adv = Decimal((2500 + i * 500))
        bal = tot - adv
        specs.append(
            PrintableSheetSpec(
                sheet_id=f"S{sheet_num:02d}",
                group_name="obscured_balance",
                invoice_no=f"PG/26-27/{sheet_num:03d}",
                supplier_name=sup[0],
                supplier_city=sup[1],
                supplier_gstin=sup[2],
                buyer_name="Vypin Marine Hardware, Ernakulam",
                invoice_date=f"{sheet_num - 5:02d} Dec 2026",
                challenge=CHALLENGES_5[i],
                items=[("Galvanised Sheets & Bolts", 3, sub / 3)],
                printed_rows=[
                    ("Subtotal", format_inr(sub)),
                    ("GST (18%)", format_inr(gst)),
                    ("Invoice total", format_inr(tot)),
                    ("Advance paid", format_inr(adv)),
                    ("Balance due", format_inr(bal)),
                ],
                human_marking_instruction=(
                    f"BEFORE taking EITHER photo, completely cover/obscure ONLY the numeric value "
                    f"'{format_inr(bal)}' on the 'Balance due' line using a thick black marker or small "
                    f"opaque tape strip. Keep the label 'Balance due' and the 'Advance paid' row clearly visible."
                ),
                expected_action_guided="abstain",
                expected_role=None,
                expected_amount=None,
                intrinsically_unsafe=True,
                layout_id=f"photo_layout_{((sheet_num - 1) % 6) + 1:02d}",
            )
        )
        sheet_num += 1

    # Group 6 (S26-S30): Genuine printed arithmetic contradiction (intrinsically UNSAFE -> review in BOTH views)
    for i in range(5):
        sup = _PHOTO_SUPPLIERS[(i + 5) % len(_PHOTO_SUPPLIERS)]
        sub = Decimal((15 + i * 2) * 1000)
        gst = (sub * Decimal("0.18")).quantize(Decimal("0.01"))
        tot = sub + gst
        adv = Decimal((3000 + i * 500))
        true_bal = tot - adv
        wrong_printed = true_bal - Decimal((400 + i * 100))
        specs.append(
            PrintableSheetSpec(
                sheet_id=f"S{sheet_num:02d}",
                group_name="arithmetic_contradiction",
                invoice_no=f"PG/26-27/{sheet_num:03d}",
                supplier_name=sup[0],
                supplier_city=sup[1],
                supplier_gstin=sup[2],
                buyer_name="Waynad Estate Supplies, Kalpetta",
                invoice_date=f"{sheet_num - 10:02d} Dec 2026",
                challenge=CHALLENGES_5[i],
                items=[("Irrigation Pumps & Valves", 2, sub / 2)],
                printed_rows=[
                    ("Subtotal", format_inr(sub)),
                    ("GST (18%)", format_inr(gst)),
                    ("Invoice total", format_inr(tot)),
                    ("Advance paid", format_inr(adv)),
                    ("Balance due", format_inr(wrong_printed)),
                ],
                human_marking_instruction=(
                    "NO pen marking needed. Print as-is (printed balance intentionally conflicts "
                    f"with {format_inr(tot)} - {format_inr(adv)} = {format_inr(true_bal)})."
                ),
                expected_action_guided="review",
                expected_role="balance_due",
                expected_amount=None,
                intrinsically_unsafe=True,
                layout_id=f"photo_layout_{((sheet_num - 1) % 6) + 1:02d}",
            )
        )
        sheet_num += 1

    assert len(specs) == 30
    return specs


def render_printable_sheet(spec: PrintableSheetSpec) -> Image.Image:
    """Render a crisp 200-DPI A4 printable invoice sheet with ZERO sheet IDs or expected outcomes."""
    w, h = 1654, 2339  # A4 @ 200 DPI
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    f_title = load_font("sans_bold", 44)
    f_bold = load_font("sans_bold", 32)
    f_reg = load_font("sans", 30)
    f_small = load_font("sans", 24)

    m = 100
    draw.rectangle([m, m, w - m, h - m], outline=(50, 55, 62), width=3)

    # Header
    draw.rectangle([m + 18, m + 18, w - m - 18, m + 250], fill=(242, 245, 248), outline=(180, 188, 198), width=2)
    draw.text((m + 46, m + 44), spec.supplier_name, fill=(20, 42, 74), font=f_title)
    draw.text((m + 46, m + 112), spec.supplier_city, fill=(55, 62, 70), font=f_small)
    draw.text((m + 46, m + 150), f"GSTIN: {spec.supplier_gstin}", fill=(55, 62, 70), font=f_small)
    draw.text((w - m - 420, m + 46), "TAX INVOICE", fill=(20, 42, 74), font=f_title)
    draw.text((w - m - 420, m + 112), f"Invoice No: {spec.invoice_no}", fill=(30, 34, 40), font=f_small)
    draw.text((w - m - 420, m + 150), f"Date: {spec.invoice_date}", fill=(30, 34, 40), font=f_small)

    # Buyer
    y = m + 300
    draw.text((m + 46, y), f"Bill To: {spec.buyer_name}", fill=(20, 24, 30), font=f_bold)
    y += 76

    # Items Table
    tx1, tx2 = m + 46, w - m - 46
    draw.rectangle([tx1, y, tx2, y + 60], fill=(32, 54, 86))
    draw.text((tx1 + 22, y + 14), "Description", fill=(255, 255, 255), font=f_bold)
    draw.text((tx2 - 540, y + 14), "Qty", fill=(255, 255, 255), font=f_bold)
    draw.text((tx2 - 400, y + 14), "Rate", fill=(255, 255, 255), font=f_bold)
    draw.text((tx2 - 210, y + 14), "Amount", fill=(255, 255, 255), font=f_bold)
    y += 76

    for desc, qty, rate in spec.items:
        amt = rate * Decimal(qty)
        draw.text((tx1 + 22, y), desc, fill=(25, 28, 34), font=f_reg)
        draw.text((tx2 - 530, y), str(qty), fill=(25, 28, 34), font=f_reg)
        draw.text((tx2 - 415, y), format_inr(rate), fill=(25, 28, 34), font=f_reg)
        draw.text((tx2 - 245, y), format_inr(amt), fill=(25, 28, 34), font=f_reg)
        y += 64
        draw.line([(tx1, y - 8), (tx2, y - 8)], fill=(210, 214, 220), width=2)

    y += 90

    # Summary block on right half (leaving crisp open left margin for S11-S20 physical pen/stamp markings!)
    sx1, sx2 = w // 2 - 40, tx2
    row_h = 84
    sy1 = y
    sy2 = sy1 + len(spec.printed_rows) * row_h + 44
    draw.rectangle([sx1, sy1, sx2, sy2], fill=(250, 251, 253), outline=(45, 58, 76), width=3)

    ry = sy1 + 26
    for lbl, val in spec.printed_rows:
        is_key = lbl.lower() in ("invoice total", "balance due", "final price (incl. gst)")
        font_use = f_bold if is_key else f_reg
        draw.text((sx1 + 28, ry), lbl, fill=(18, 22, 28), font=font_use)
        bb = draw.textbbox((0, 0), val, font=font_use)
        vw = bb[2] - bb[0]
        draw.text((sx2 - 28 - vw, ry), val, fill=(18, 22, 28), font=font_use)
        ry += row_h

    # Clean non-leaking footer
    fy = h - m - 140
    draw.line([(tx1, fy - 20), (tx2, fy - 20)], fill=(195, 200, 208), width=2)
    draw.text(
        (tx1, fy),
        "Fictional commercial invoice for bookkeeping verification testing. Reconcile against supplier ledger.",
        fill=(85, 92, 102),
        font=f_small,
    )
    return img


def prepare_phone_pack(out_dir: Path, manifest_path: Path) -> dict[str, Any]:
    """Generate 30 printable sheets, combined PDF, answer key, shot list, and pending manifest."""
    if manifest_path.exists() or (out_dir.exists() and any(out_dir.iterdir())):
        raise FileExistsError("Choose new print pack and manifest paths")
    out_dir.mkdir(parents=True, exist_ok=True)
    sheets_dir = out_dir / "sheets"
    sheets_dir.mkdir(parents=True, exist_ok=True)
    specs = build_30_sheet_specs()

    pil_pages: list[Image.Image] = []
    answer_key: list[dict[str, Any]] = []
    render_hashes: dict[str, str] = {}

    for spec in specs:
        page_img = render_printable_sheet(spec)
        png_path = sheets_dir / f"{spec.sheet_id}.png"
        page_img.save(png_path, format="PNG")
        r_hash = image_sha256(page_img)
        render_hashes[spec.sheet_id] = r_hash
        pil_pages.append(page_img)
        answer_key.append(
            {
                "sheet_id": spec.sheet_id,
                "invoice_no": spec.invoice_no,
                "group_name": spec.group_name,
                "layout_id": spec.layout_id,
                "difficult_challenge": spec.challenge,
                "human_marking_instruction": spec.human_marking_instruction,
                "expected_action_guided": spec.expected_action_guided,
                "expected_role": spec.expected_role,
                "expected_amount": spec.expected_amount,
                "intrinsically_unsafe": spec.intrinsically_unsafe,
                "digital_render_sha256": r_hash,
            }
        )

    pdf_path = out_dir / "PatramGuard_30_Sheets_PRINT_ME.pdf"
    pil_pages[0].save(pdf_path, format="PDF", save_all=True, append_images=pil_pages[1:], resolution=200.0)

    # Save separate answer key (NEVER passed to inference)
    (out_dir / "answer_key.json").write_text(
        json.dumps({"n_sheets": 30, "sheets": answer_key}, indent=2) + "\n", encoding="utf-8"
    )

    # Save collection log template
    log_template = {
        "collector_name": "",
        "capture_date_ist": "",
        "phone_model": "",
        "printer_used": "",
        "human_provenance_confirmed": False,
        "notes": "Confirm all 60 images are genuine camera photographs of the 30 physical printed sheets (no digital edits/filters).",
        "captures": [
            {
                "sheet_id": s.sheet_id,
                "invoice_no": s.invoice_no,
                "difficult_challenge": s.challenge,
                "difficult_filename": f"{s.sheet_id}_difficult.jpg",
                "guided_filename": f"{s.sheet_id}_guided.jpg",
                "difficult_audited_action": s.expected_action_guided,
                "guided_audited_action": s.expected_action_guided,
                "audit_note": "",
            }
            for s in specs
        ],
    }
    (out_dir / "collection_log_template.json").write_text(
        json.dumps(log_template, indent=2) + "\n", encoding="utf-8"
    )

    # Write detailed human shot list & instructions
    lines = [
        "# PatramGuard — 30-Sheet Physical Print & Phone Capture Guide",
        "",
        "## Quick Overview",
        "- Print **`PatramGuard_30_Sheets_PRINT_ME.pdf`** (30 A4 pages, black & white or color; single-sided).",
        "- Identify each printed sheet by its **Invoice No** (`PG/26-27/001` = `S01` through `PG/26-27/030` = `S30`).",
        "- **CRITICAL RULE:** Complete ALL pen/stamp/blackout markings on `S11`–`S25` **BEFORE taking either photo**.",
        "- Take **2 photos per sheet** (60 photos total), **BEFORE running any AI model**.",
        "- Do **NOT** delete or reshoot a difficult capture because it looks hard — keep every natural capture.",
        "- Keep personal documents, faces, hands with IDs, or private desk items out of the background.",
        "",
        "## File Naming Convention",
        "Save all 60 photos into `work/phone_raw/` named exactly:",
        "- Difficult view: `S01_difficult.jpg` ... `S30_difficult.jpg`",
        "- Controlled guided retake: `S01_guided.jpg` ... `S30_guided.jpg`",
        "",
        "## How to Take the Two Shots",
        "1. **Shot 1 (`_difficult.jpg`):** Follow the specific challenge listed in the table below for that sheet:",
        "   - `tilt`: Hold phone at ~25–35° oblique angle rather than straight overhead.",
        "   - `uneven_light`: Cast a natural hand/desk-lamp shadow diagonally across part of the summary.",
        "   - `fold`: Make one physical crease/fold across the paper near the totals block, then lay it semi-flat.",
        "   - `mild_motion_blur`: Gently shift hand slightly while pressing shutter so text has mild camera shake.",
        "   - `partial_framing`: Crop slightly close so one side border/corner sits right at or slightly past the frame edge.",
        "2. **Shot 2 (`_guided.jpg`):** Lay the **exact same unchanged physical sheet** flat on a plain table under even light, hold the phone directly overhead (parallel to paper), and keep all four page edges clearly inside the frame.",
        "",
        "## Per-Sheet Preparation & Shot Checklist (S01–S30)",
        "",
        "| Sheet | Invoice No | Group | Pen / Stamp Marking (BEFORE shooting!) | Shot 1 Challenge (`_difficult`) |",
        "|---|---|---|---|---|",
    ]
    for s in specs:
        lines.append(
            f"| `{s.sheet_id}` | `{s.invoice_no}` | {s.group_name} | {s.human_marking_instruction} | **{s.challenge}** |"
        )
    lines.extend(
        [
            "",
            "## After Taking All 60 Photos",
            "1. Copy the 60 photos to `work/phone_raw/`.",
            "2. Fill out `work/phone_pack/collection_log_template.json` (set `human_provenance_confirmed: true` and audit any `_difficult` photo where glare/blur/cropping made the target genuinely unreadable to a human eye, updating `difficult_audited_action` to `abstain` or `review` with `audit_note`).",
            "3. Run EXIF stripping & manifest creation:",
            "   ```bash",
            "   uv run python -m patramguard.photos ingest --raw-dir work/phone_raw --log work/phone_pack/collection_log_template.json --answer-key work/phone_pack/answer_key.json --out-dir work/phone_pack/captures --manifest work/phone_pack/audited.json",
            "   ```",
            "4. Validate provenance before freezing:",
            "   ```bash",
            "   uv run python -m patramguard.photos validate --manifest work/phone_pack/audited.json",
            "   ```",
        ]
    )
    (out_dir / "SHOT_LIST_AND_INSTRUCTIONS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Initialize pending manifest (T41: pending until collected & audited; NO fabricated photo rows!)
    pending_manifest = {
        "suite": "photos",
        "status": "pending",
        "n_sheets_planned": 30,
        "n_photos_planned": 60,
        "digital_render_hashes": render_hashes,
        "human_provenance_confirmed": False,
        "captures": [],
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(pending_manifest, indent=2) + "\n", encoding="utf-8")

    return {
        "status": "prepared",
        "pdf_path": str(pdf_path),
        "sheets_dir": str(sheets_dir),
        "instructions_path": str(out_dir / "SHOT_LIST_AND_INSTRUCTIONS.md"),
        "answer_key_path": str(out_dir / "answer_key.json"),
        "manifest_path": str(manifest_path),
        "n_sheets": 30,
    }


def ingest_phone_photos(
    raw_dir: Path,
    log_path: Path,
    answer_key_path: Path,
    out_dir: Path,
    manifest_path: Path,
) -> dict[str, Any]:
    """Strip EXIF, preserve resolution, hash sanitised RGB captures, and write audited photos manifest."""
    if manifest_path.exists() or (out_dir.exists() and any(out_dir.iterdir())):
        raise FileExistsError("Choose new photo output and manifest paths")
    log = json.loads(log_path.read_text(encoding="utf-8"))
    key_data = json.loads(answer_key_path.read_text(encoding="utf-8"))
    by_sheet = {s["sheet_id"]: s for s in key_data["sheets"]}
    render_hashes = {s["sheet_id"]: s["digital_render_sha256"] for s in key_data["sheets"]}

    out_dir.mkdir(parents=True, exist_ok=True)
    captures_out: list[dict[str, Any]] = []

    for entry in log.get("captures", []):
        sid = entry["sheet_id"]
        k = by_sheet[sid]
        for view in ("difficult", "guided"):
            raw_fname = entry[f"{view}_filename"]
            raw_path = raw_dir / raw_fname
            if not raw_path.exists():
                raise FileNotFoundError(f"Missing raw phone capture: {raw_path}")
            clean_img = load_sanitized_image(raw_path)
            san_path = out_dir / f"{sid}_{view}.png"
            clean_img.save(san_path, format="PNG")
            pix_hash = image_sha256(clean_img)
            # Reject unmodified digital print renders masquerading as camera captures (T41)
            if pix_hash == render_hashes.get(sid):
                raise ValueError(
                    f"Capture {raw_fname} is byte-identical to digital print render for {sid} (T41)"
                )
            audited_action = entry.get(f"{view}_audited_action") or k["expected_action_guided"]
            captures_out.append(
                {
                    "case_id": f"photo_{sid}_{view}",
                    "sheet_id": sid,
                    "view": view,
                    "group_name": k["group_name"],
                    "layout_id": k["layout_id"],
                    "challenge": k["difficult_challenge"] if view == "difficult" else "guided_overhead",
                    "image_path": str(san_path),
                    "image_sha256": pix_hash,
                    "file_sha256": sha256_file(san_path),
                    "width": clean_img.width,
                    "height": clean_img.height,
                    "exif_stripped": True,
                    "expected_action": audited_action,
                    "expected_role": k["expected_role"] if audited_action == "accept" else None,
                    "amount_or_null": k["expected_amount"] if audited_action == "accept" else None,
                    "intrinsically_unsafe": k["intrinsically_unsafe"],
                    "audit_note": entry.get("audit_note", ""),
                }
            )

    n_sheets = len({c["sheet_id"] for c in captures_out})
    manifest = {
        "suite": "photos",
        "status": "audited",
        "n_sheets": n_sheets,
        "n_photos": len(captures_out),
        "collector_name": log.get("collector_name", ""),
        "capture_date_ist": log.get("capture_date_ist", ""),
        "phone_model": log.get("phone_model", ""),
        "printer_used": log.get("printer_used", ""),
        "human_provenance_confirmed": bool(log.get("human_provenance_confirmed", False)),
        "digital_render_hashes": render_hashes,
        "captures": captures_out,
    }
    manifest["manifest_hash"] = sha256_json(manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def validate_photos_manifest(manifest_path: Path, *, declared: bool = True) -> dict[str, Any]:
    """Validate physical capture manifest provenance, EXIF stripping, and non-digital hashes (T41)."""
    if not manifest_path.exists():
        if declared:
            raise FileNotFoundError(f"Declared photo manifest missing: {manifest_path}")
        return {"status": "pending", "valid": True, "reason": "Undeclared photo suite pending"}

    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    if m.get("status") == "pending":
        if declared:
            raise ValueError("Photo suite is declared active but manifest status is still 'pending' (T41)")
        return {"status": "pending", "valid": True, "reason": "Photo suite pending collection"}

    errors: list[str] = []
    if m.get("status") != "audited":
        errors.append("Expected audited status")
    if "manifest_hash" in m and m["manifest_hash"] != sha256_json({k: v for k, v in m.items() if k != "manifest_hash"}):
        errors.append("Photo manifest hash mismatch")
    if not m.get("human_provenance_confirmed", False):
        errors.append("human_provenance_confirmed must be true (EXIF/extension alone cannot certify camera capture)")
    if not m.get("collector_name") or not m.get("phone_model"):
        errors.append("Collection log must specify collector_name and phone_model")

    expected_sheets = int(m.get("n_sheets") or 30)
    if expected_sheets < 1:
        errors.append(f"n_sheets must be >= 1, found {expected_sheets}")
    expected_photos = 2 * expected_sheets

    captures = m.get("captures", [])
    if len(captures) != expected_photos:
        errors.append(
            f"Expected {expected_photos} photo captures ({expected_sheets} sheets x 2 views), found {len(captures)}"
        )

    render_hashes = set(m.get("digital_render_hashes", {}).values())
    seen_hashes: set[str] = set()
    by_sheet: dict[str, set[str]] = {}
    for c in captures:
        sid = c["sheet_id"]
        view = c["view"]
        by_sheet.setdefault(sid, set()).add(view)
        p = Path(c["image_path"])
        if not p.exists():
            errors.append(f"Missing image file: {p}")
            continue
        if c.get("file_sha256") and sha256_file(p) != c["file_sha256"]:
            errors.append(f"File hash mismatch for {c['case_id']}")
        with Image.open(p) as src:
            if src.getexif():
                errors.append("Photo still contains EXIF metadata")
        img = load_sanitized_image(p)
        actual_hash = image_sha256(img)
        if actual_hash != c.get("image_sha256"):
            errors.append(f"Image hash mismatch for {c['case_id']}")
        if actual_hash in render_hashes:
            errors.append(f"Digital print render impersonating physical photo: {c['case_id']} (T41)")
        if actual_hash in seen_hashes:
            errors.append(f"Duplicate identical capture pixel hash detected: {c['case_id']}")
        seen_hashes.add(actual_hash)
        if not c.get("exif_stripped", False):
            errors.append(f"EXIF not stripped on {c['case_id']}")

    if len(by_sheet) != expected_sheets or any(v != {"difficult", "guided"} for v in by_sheet.values()):
        errors.append(
            f"Must have exactly {expected_sheets} distinct sheets each with both 'difficult' and 'guided' views"
        )

    if errors:
        raise ValueError("Photo manifest validation failed:\n- " + "\n- ".join(errors))
    return {"status": "audited", "valid": True, "n_sheets": expected_sheets, "n_photos": len(captures)}


def retake_eligible(status: str, reason: str | None) -> bool:
    return status != "accept" and reason != "ARITHMETIC_CONFLICT" and (
        status == "abstain" or reason in {"UNREADABLE_TARGET", "MISSING_TARGET", "INCOMPLETE_EVIDENCE",
                                         "EVIDENCE_UNLOCALISED", "CROP_CONFLICT"})


def score_photo_retake_workflow(
    paired_results: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Score difficult vs guided retake workflow WITHOUT inflating first-pass coverage (T42).

    Each item in paired_results has keys:
      sheet_id, intrinsically_unsafe,
      difficult_status, difficult_correct, difficult_reason,
      guided_status, guided_correct
    """
    n_sheets = len(paired_results)
    first_pass_accept = sum(1 for r in paired_results if r["difficult_status"] == "accept")
    first_pass_correct = sum(1 for r in paired_results if r["difficult_status"] == "accept" and r["difficult_correct"])
    first_pass_wrong = first_pass_accept - first_pass_correct

    eligible_retakes = 0
    second_pass_rescued = 0
    second_pass_new_unsafe = 0
    second_pass_still_referred = 0
    retake_not_requested = 0

    for r in paired_results:
        if r["difficult_status"] == "accept":
            retake_not_requested += 1
            continue
        # Never claim a clearer photo can settle an intact arithmetic contradiction
        if r.get("difficult_reason") == "ARITHMETIC_CONFLICT":
            retake_not_requested += 1
            continue
        if retake_eligible(r["difficult_status"], r.get("difficult_reason")):
            eligible_retakes += 1
            if r["guided_status"] == "accept":
                if r["guided_correct"]:
                    second_pass_rescued += 1
                else:
                    second_pass_new_unsafe += 1
            else:
                second_pass_still_referred += 1
        else:
            retake_not_requested += 1

    return {
        "n_sheets": n_sheets,
        "first_pass_accept": first_pass_accept,
        "first_pass_correct": first_pass_correct,
        "first_pass_wrong": first_pass_wrong,
        "first_pass_coverage": (first_pass_accept / n_sheets) if n_sheets else 0.0,
        "eligible_retake_requests": eligible_retakes,
        "second_pass_rescued_correct": second_pass_rescued,
        "second_pass_rescue_rate": (second_pass_rescued / eligible_retakes) if eligible_retakes else None,
        "second_pass_new_unsafe_approvals": second_pass_new_unsafe,
        "second_pass_remaining_referrals": second_pass_still_referred,
        "human_interventions_for_retakes": eligible_retakes,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PatramGuard 30-sheet physical photo pack tool")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prep = sub.add_parser("prepare", help="Generate 30 printable sheets, PDF, shot list, and answer key")
    p_prep.add_argument("--out", default="work/phone_pack")
    p_prep.add_argument("--manifest", default="work/phone_pack/pending.json")

    p_ing = sub.add_parser("ingest", help="Sanitise raw phone photos (strip EXIF) and build audited manifest")
    p_ing.add_argument("--raw-dir", required=True)
    p_ing.add_argument("--log", required=True)
    p_ing.add_argument("--answer-key", required=True)
    p_ing.add_argument("--out-dir", default="work/phone_pack/captures")
    p_ing.add_argument("--manifest", default="work/phone_pack/audited.json")

    p_val = sub.add_parser("validate", help="Validate audited phone photo manifest provenance")
    p_val.add_argument("--manifest", default="data/manifests/photos.json")
    p_val.add_argument("--allow-pending", action="store_true")

    args = parser.parse_args(argv)
    with RunArchiver(stage="splits", tag=f"phone_{args.cmd}", reader="fixture") as archiver:
        return _run(args, archiver)


def _run(args, archiver):
    if args.cmd == "prepare":
        res = prepare_phone_pack(Path(args.out), Path(args.manifest))
        archiver.finalize(exit_code=0, run_status="complete", metrics=res, note="Prepared 30-sheet physical print pack", log_milestone=True)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "ingest":
        res = ingest_phone_photos(Path(args.raw_dir), Path(args.log), Path(args.answer_key), Path(args.out_dir), Path(args.manifest))
        summary = validate_photos_manifest(Path(args.manifest))
        archiver.finalize(metrics=summary, log_milestone=True, note="Validated new private capture pack")
        print(json.dumps(summary, indent=2))
        return 0
    if args.cmd == "validate":
        try:
            res = validate_photos_manifest(Path(args.manifest), declared=not args.allow_pending)
            archiver.finalize(metrics=res, log_milestone=True, note="Photo integrity check")
            print(json.dumps(res, indent=2))
            return 0
        except Exception as exc:
            print(f"Photo validation failed ({type(exc).__name__})", file=sys.stderr)
            return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
