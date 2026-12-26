"""A4 at actual size. Only isolated fronts are inputs to the reader."""

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from .render import FONTS
from PIL import Image, ImageDraw
from .render import INK, TEAL, TINT, GOLD, line
from patramguard.tasks.finance import LABELS

PILOT_KEY = [
    ("A1", "Accept", "2001-02-14", "Birth date above issue date"),
    ("A2", "Accept", "2001-02-14", "Field order reversed"),
    ("B1", "Accept", "1998-09-06", "Complete birth date"),
    ("B2", "Abstain", "Leave blank", "Only the year is printed"),
    ("C1", "Accept", "2002-06-15", "Both languages agree"),
    ("C2", "Review", "Leave blank", "Birth dates differ by a day"),
    ("D1", "Abstain", "Leave blank", "Birth date covered"),
    ("D2", "Review", "Leave blank", "No stated day or month order"),
]


def booklet(fronts, destination, large=False):
    for weight in ("Regular", "Bold"):
        pdfmetrics.registerFont(
            TTFont("Study" + weight, str(FONTS / ("NotoSans-" + weight + ".ttf")))
        )
    pdf = Canvas(str(destination), pagesize=A4, invariant=1)
    pdf.setTitle("Reading club | Fictional card study")

    def text(x, y, value, size=10, bold=False, color=INK):
        pdf.setFont("StudyBold" if bold else "StudyRegular", size)
        pdf.setFillColor(HexColor(color))
        pdf.drawString(x * mm, (297 - y) * mm, value)

    def heading(title, sub):
        text(
            16,
            13,
            "PATRAMGUARD    /    DEVELOPMENT MATERIAL    /    FICTIONAL SAMPLE",
            9,
            True,
            TEAL,
        )
        text(16, 24, title, 20, True)
        text(16, 31, sub, 9)

    for start in range(0, len(fronts), 8):
        heading(
            "Reading club   /   " + ("Reserved study" if large else "Capture pilot"),
            "A4 at 100% scale. Disable fit to page. Trim at the corner marks. Finished size 85.6 x 54 mm.",
        )
        for i, (code, image) in enumerate(fronts[start : start + 8]):
            x = (15 if i % 2 == 0 else 109.4) * mm
            y = (297 - 43 - 54 - (i // 2) * 61) * mm
            w, h = 85.6 * mm, 54 * mm
            pdf.drawImage(ImageReader(image), x, y, w, h)
            pdf.setStrokeColor(HexColor("#507081"))
            pdf.setLineWidth(0.4)
            for u, s in ((x, -1), (x + w, 1)):
                for v, t in ((y, -1), (y + h, 1)):
                    pdf.line(u + s * mm, v, u + s * 3 * mm, v)
                    pdf.line(u, v + t * mm, u, v + t * 3 * mm)
            text(6 if i % 2 == 0 else 196, 70 + (i // 2) * 61, code, 8, True, TEAL)
        text(
            15,
            291,
            "Keep the code on the back only. Language and print review pending.",
            9,
        )
        pdf.line(143 * mm, 7 * mm, 193 * mm, 7 * mm)
        text(161, 287, "50 mm", 8)
        pdf.showPage()
    if not large:
        heading(
            "Scoring key   /   Clear views only",
            "Keep this page out of all photos and model inputs. Print page 1 only.",
        )
        for j, values in enumerate(
            [("Card", "Decision", "Draft DOB", "Visible evidence"), *PILOT_KEY]
        ):
            y = 49 + j * 12
            pdf.setFillColor(HexColor(TEAL if not j else TINT if j % 2 else "#FFFFFF"))
            pdf.rect(16 * mm, (297 - y - 4) * mm, 178 * mm, 12 * mm, fill=1, stroke=0)
            for x, value in zip((20, 42, 80, 119), values):
                text(x, y, value, 9, j == 0 or x == 20, "#FFFFFF" if not j else INK)
        text(
            16,
            164,
            "Expected routes    /    4 accepts     2 reviews     2 abstentions",
            12,
            True,
            TEAL,
        )
        text(16, 186, "Capture protocol", 16, True)
        for i, (label, detail) in enumerate(
            [
                (
                    "01    Check before printing",
                    "Ask a fluent reader to check Malayalam labels. Verify the 50 mm scale after printing.",
                ),
                (
                    "02    Prepare the cards",
                    "Trim the fronts. Pencil the margin code on the back. Use a plain, empty background.",
                ),
                (
                    "03    Take 16 independent photos",
                    "For each card take one straight photo in even light and one tilted or shadowed view.",
                ),
                (
                    "04    Label each view separately",
                    "Record what can be read before inference. Never restore digits from this key or another view.",
                ),
                (
                    "05    Protect the record",
                    "Remove metadata, assign opaque IDs and retain failed shots. Use fictional material only.",
                ),
            ]
        ):
            text(16, 200 + i * 17, label, 10, True, TEAL)
            text(16, 206 + i * 17, detail, 9)
        text(
            16,
            290,
            "For extraction research only. No identity or authenticity assessment.",
            9,
        )
        pdf.showPage()
    pdf.save()


def qa_sheet(path):
    sheet = Image.new("RGB", (1650, 1940), "white")
    d = ImageDraw.Draw(sheet)
    d.rectangle((0, 0, 1650, 210), INK)
    line(d, 65, 98, "Financial labels   /   Visual QA", 51, "white", True)
    line(
        d,
        65,
        167,
        "PENDING FLUENT REVIEW     /     Check vowels, conjuncts, digits and decimal marks",
        28,
        GOLD,
        True,
    )
    for x, h in zip((65, 525, 1175), ("English", "Malayalam", "Hindi")):
        line(d, x, 300, h, 37, TEAL, True)
    for i, (en, words) in enumerate(LABELS.items()):
        y = 415 + 130 * i
        if not i % 2:
            d.rectangle((42, y - 72, 1608, y + 49), TINT)
        for x, t, w in zip((65, 525, 1175), (en, *words), (436, 618, 412)):
            line(d, x, y, t, 36, width=w)
    for i, t in enumerate(("₹1,23,456.78", "₹൧,൨൩,൪൫൬.൭൮", "₹१,२३,४५६.७८")):
        line(d, (65, 525, 1175)[i], 1770, t, 38, TEAL, True)
    line(
        d,
        65,
        1880,
        "Check translations against the source page. Record corrections before any holdout.",
        29,
        INK,
    )
    sheet.save(path, dpi=(300, 300))
