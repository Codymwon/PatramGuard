"""Shaped, deterministic fictional documents. No camera simulations are tagged as photos."""

from functools import lru_cache
from pathlib import Path
import re
from PIL import Image, ImageDraw, ImageFont, features

FONTS = Path(__file__).resolve().parents[1] / "assets/fonts"
INK = "#102C40"
TEAL = "#006B67"
TINT = "#E8F4F2"
GOLD = "#FFC657"
PALETTE = [TEAL, "#174C81", "#97394D", "#49417C", "#84501C"]


@lru_cache(maxsize=256)
def font(size, script="", bold=False):
    if not features.check("raqm"):
        raise RuntimeError("Install a RAQM-enabled Pillow wheel")
    name = (
        "NotoSans" + script + ("-Bold" if bold and not script else "-Regular") + ".ttf"
    )
    return ImageFont.truetype(
        str(FONTS / name), size, layout_engine=ImageFont.Layout.RAQM
    )


def runs(text, size, bold):
    for part in re.findall(
        r"[\u0900-\u097f\u200c\u200d ]+|[\u0d00-\u0d7f\u200c\u200d ]+|[^\u0900-\u097f\u0d00-\u0d7f\u200c\u200d]+",
        text,
    ):
        script = (
            "Malayalam"
            if re.search("[\u0d00-\u0d7f]", part)
            else ("Devanagari" if re.search("[\u0900-\u097f]", part) else "")
        )
        yield part, font(size, script, bold)


def line(d, x, y, text, size=32, color=INK, bold=False, width=None):
    text = str(text)
    while True:
        spans = list(runs(text, size, bold))
        length = sum(f.getlength(t) for t, f in spans)
        if width is None or length <= width:
            break
        size -= 1
        if size < 16:
            raise ValueError("Line too long. Review layout.")
    for t, f in spans:
        d.text((round(x), y), t, fill=color, font=f, anchor="ls")
        x += f.getlength(t)
    return x


def wrapped(d, x, y, text, width, size=32):
    current = ""
    for word in text.split():
        trial = (current + " " + word).strip()
        if sum(f.getlength(t) for t, f in runs(trial, size, False)) > width and current:
            line(d, x, y, current, size, width=width)
            current = word
            y += int(1.7 * size)
        else:
            current = trial
    line(d, x, y, current, size, width=width)
    return y + int(1.7 * size)


def page(title, code, layout=0):
    im = Image.new("RGB", (1120, 1380), "white")
    d = ImageDraw.Draw(im)
    color = PALETTE[layout % 5]
    d.rectangle((0, 0, 1120, 186), color)
    d.rectangle((56, 54, 72, 137), GOLD)
    line(d, 100, 78, "FICTIONAL SAMPLE    /    NOT VALID ID", 24, "white", True)
    line(d, 100, 142, title, 45, "white", True, 710)
    line(d, 837, 140, code, 24, "white", width=245)
    d.line((62, 1280, 1058, 1280), color, 3)
    line(
        d,
        62,
        1335,
        "TRAINING COPY     /     NO OFFICIAL OR FINANCIAL VALIDITY",
        22,
        color,
        True,
    )
    return im, d


def row(d, y, label, value, accent=TEAL, alternate=False):
    if alternate:
        d.rectangle((55, y - 58, 1065, y + 28), TINT)
    line(d, 78, y, label, 33, INK, True, 620)
    if value is None:
        d.rectangle((750, y - 37, 994, y + 4), INK)
    else:
        line(d, 746, y, value, 35, accent, True, 300)


def card(rows, code, layout=0):
    im = Image.new("RGB", (1011, 638), "white")
    d = ImageDraw.Draw(im)
    color = PALETTE[layout % 5]
    d.rectangle((0, 0, 1010, 637), outline=color, width=6)
    d.rectangle((0, 0, 1010, 146), color)
    d.rectangle((42, 38, 55, 109), GOLD)
    line(d, 79, 71, "RIVERBEND  /  READING CLUB", 39, "white", True)
    line(d, 79, 119, "വായന ക്ലബ്", 31, "white")
    line(d, 711, 90, code, 30, "white", True, 262)
    line(
        d,
        49,
        211,
        "MEMBER    /    Mira Vale"
        if not layout
        else f"MEMBER    /    Reader {code[-4:]}",
        32,
        color,
        True,
    )
    # Five column/stripe styles, mirrored for the other five study layouts.
    offset = (0, 8, 16, 24, 32)[layout % 5]
    if layout and layout % 5 in (2, 4):
        d.rectangle((455 + offset, 248, 460 + offset, 519), color)
    for j, f in enumerate(rows):
        y = (
            298 + j * 96
            if not layout
            else 285 + offset // 2 + j * (92 + layout % 5 * 3)
        )
        x = 46 + (layout % 5) * 15
        if (j + layout) % 2 == 0 and layout % 5 != 4:
            d.rectangle((36, y - 57, 972, y + 25), TINT)
        label, value = f["label"], f["value"]
        reverse = layout > 5
        field_x = 515 + offset if reverse else x
        value_x = x if reverse else 530 + offset
        line(d, field_x, y, label, 34, INK, True, 395)
        if value:
            line(d, value_x, y, value, 38, color, True, 365)
        else:
            d.rectangle((value_x, y - 39, value_x + 328, y + 4), INK)
    d.rectangle((0, 545, 1010, 637), INK)
    line(d, 157, 603, "FICTIONAL SAMPLE  /  NOT VALID ID", 36, "white", True)
    return im
