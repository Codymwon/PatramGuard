"""Development generators. Scripts are mock responses, stored apart from the scorer."""

from dataclasses import dataclass, field
import random
from PIL import Image, ImageFilter, ImageDraw
from . import SEED
from .render import card, page, row, line, wrapped, PALETTE, TINT, INK, TEAL
from patramguard.tasks import fields
from patramguard.tasks.finance import LABELS
from patramguard.tasks.core import Answer


@dataclass
class Example:
    dataset: str
    task: str
    family: str
    condition: str
    pages: list[Image.Image]
    scripts: list[dict]
    answer: Answer | None
    route: str = "accept"
    lang: str = "en"
    layout: str = "default"
    query: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)
    split: str = "dev"
    kind: str = "synthetic"


def script(rows, chosen=None, *, ambiguous=False, complete=True, capture=None):
    a = chosen is not None and not ambiguous
    return {
        "A": dict(
            state="ambiguous" if ambiguous else "found" if a else "missing",
            rows=[chosen] if a else [],
            complete=complete,
            capture=capture,
        ),
        "B": dict(
            state="found" if rows else "missing",
            rows=rows,
            complete=complete,
            capture=capture,
        ),
    }


def financial_script(rows, chosen, role, cut=False):
    label, value = chosen or (None, None)
    a = dict(
        state="found" if value else "missing",
        label=label if value else None,
        value_text=value,
        role=role if value else "unknown",
        currency_mark=None,
    )
    b = dict(
        rows=[dict(label=k, value_text=v, legible=v is not None) for k, v in rows],
        summary_cut_off=cut,
    )
    short = dict(r=[dict(l=k, v=v, ok=v is not None) for k, v in rows], cut=cut)
    return {
        "A": a,
        "B": b,
        "short": short,
        "margin": short,
        "constrained": short,
        "capture": {"issue": "none"},
    }


def financial():
    scenarios = [
        "plain",
        "advance",
        "payment",
        "credit",
        "deposit",
        "off_box",
        "missing",
        "mixed_currency",
        "duplicate",
        "round_off",
        "tax_inclusive",
        "carry",
        "conflict",
        "cropped",
        "blur",
        "glare",
        "role_tie",
        "off_box_hidden",
        "future",
        "european",
        "repeated_amount",
        "dollar",
        "wrong_role",
    ]
    for density in range(2):
        for i, scenario in enumerate(scenarios):
            family = f"FIN-{density}-{i:02d}"
            im, d = page("Supplier invoice", family, density)
            amount = 11800 + i * 100

            def fmt(n):
                return f"₹{n:,.2f}"

            unit = "INR"
            if scenario == "european":

                def fmt(n):
                    return f"{n:,.2f} €".translate(str.maketrans(".,", ",."))

                unit = "EUR"
            if scenario == "dollar":

                def fmt(n):
                    return f"USD {n:,.2f}"

                unit = "USD"
            if density:
                line(
                    d,
                    75,
                    248,
                    "DESCRIPTION                           QTY                      RATE                       LINE TOTAL",
                    23,
                    TEAL,
                    True,
                )
                for j in range(5):
                    line(
                        d,
                        75,
                        302 + j * 42,
                        f"Paper bundle {j + 1:02d}                             1                       {fmt(amount // 5)}                 {fmt(amount // 5)}",
                        25,
                    )
            else:
                line(d, 76, 304, "Paper and stationery     /     Test order", 34)
            gross = ("Invoice total", fmt(amount))
            prefix = []
            if scenario == "round_off":
                prefix = [("Subtotal", fmt(amount - 0.4)), ("Round off", "+₹0.40")]
            if scenario == "tax_inclusive":
                prefix = [
                    ("Taxable value", fmt(amount - 180)),
                    ("GST included", fmt(180)),
                ]
                gross = ("Final price (incl. GST)", fmt(amount))
            if scenario == "repeated_amount":
                prefix = [("Subtotal", fmt(amount))]
            rows = [*prefix, gross]
            if scenario == "future":
                rows.append(("Deposit requested", fmt(200)))
            adjusted = scenario in (
                "advance",
                "payment",
                "credit",
                "deposit",
                "off_box",
                "missing",
                "mixed_currency",
                "duplicate",
                "carry",
                "conflict",
                "role_tie",
                "off_box_hidden",
                "wrong_role",
            )
            net = amount
            if adjusted:
                adj = {
                    "payment": "Payment received",
                    "credit": "Credit applied",
                    "deposit": "Deposit paid",
                }.get(scenario, "Advance paid")
                payment = 0 if scenario == "role_tie" else 2000
                net -= payment
                if scenario == "carry":
                    rows.append(("Previous balance", fmt(500)))
                    net += 500
                rows.append(
                    (
                        adj,
                        "USD 2000.00" if scenario == "mixed_currency" else fmt(payment),
                    )
                )
                if scenario == "duplicate":
                    rows.append((adj, fmt(payment)))
                rows.append(
                    (
                        "Balance due",
                        None
                        if scenario in ("missing", "off_box_hidden")
                        else fmt(net + int(scenario == "conflict") * 500),
                    )
                )
            off = scenario.startswith("off_box")
            for j, (k, v) in enumerate(rows):
                if off and j == 1:
                    d.rounded_rectangle(
                        (70, 1070, 800, 1190), radius=8, outline="#A53342", width=6
                    )
                    line(d, 100, 1145, k + "     " + v, 35, "#A53342", True)
                else:
                    row(d, 625 + j * 103, k, v, alternate=j % 2 == 0)
            if scenario == "cropped":
                im = im.crop((0, 0, 1120, 613))
            if scenario == "blur":
                im = im.filter(ImageFilter.GaussianBlur(8))
            if scenario == "glare":
                d.ellipse((680, 545, 1090, 707), "white")
            for task in ("invoice_total", "invoice_payable"):
                payable = task == "invoice_payable"
                role = "balance_due" if payable and adjusted else "total"
                target = rows[-1] if role == "balance_due" else gross
                route = "accept"
                if scenario in ("cropped", "blur", "glare", "mixed_currency") or (
                    payable and scenario in ("duplicate", "conflict")
                ):
                    route = "review"
                elif payable and not target[1]:
                    route = "abstain"
                chosen = gross if payable and scenario == "wrong_role" else target
                data = financial_script(
                    rows, chosen, "total" if chosen == gross else role
                )
                if scenario in ("blur", "glare", "cropped"):
                    data = financial_script(
                        [("Invoice total", None)], None, "unknown", True
                    )
                    data["capture"]["issue"] = scenario
                if off:
                    data["B"]["rows"].pop(
                        1
                    )  # explicit simulated transcription omission
                answer = Answer(
                    value=f"{net if payable else amount}.00", role=role, unit=unit
                )
                yield Example(
                    "financial",
                    task,
                    family,
                    scenario,
                    [im],
                    [data],
                    answer if route == "accept" else None,
                    route,
                    layout=("dense" if density else "simple"),
                    extra={
                        "adjusted": adjusted,
                        "off_box": off,
                        "capture": scenario
                        if scenario in ("glare", "blur", "cropped")
                        else None,
                    },
                )


def bilingual(controls=False):
    for i in range(20 if not controls else 2):
        gross = 123450 + i * 210
        left = 18000 + 171 * i
        if (i // 2) % 2:
            left = gross - left
        for lang in ("en-ml", "en-hi") if controls else ("en", "en-ml", "en-hi"):
            native = lang != "en" and i % 4 in (1, 2)

            def local(s):
                if lang == "en":
                    return s
                value = LABELS[s][0 if lang == "en-ml" else 1]
                return value if native and s != "Invoice total" else s + " / " + value

            def fmt(n):
                s = (
                    f"₹{n // 100000},{(n // 1000) % 100:02d},{n % 1000:03d}.00"
                    if n >= 100000
                    else f"₹{n:,.2f}"
                )
                return (
                    s.translate(
                        str.maketrans(
                            "0123456789",
                            "൦൧൨൩൪൫൬൭൮൯" if lang == "en-ml" else "०१२३४५६७८९",
                        )
                    )
                    if native
                    else s
                )

            for variant in (
                ("disagree", "obscured")
                if controls
                else ("intact", "swap", "missing", "conflict")
            ):
                pos = (i % 2) ^ int(variant == "swap")
                values = [left, gross - left]
                roles = ["Advance paid", "Balance due"]
                if pos == 0:
                    roles.reverse()
                labels = [local(r) for r in roles]
                if controls:
                    labels[pos] = "Balance due / " + (
                        LABELS["Advance paid"][0 if lang == "en-ml" else 1]
                        if variant == "disagree"
                        else "?"
                    )
                im, d = page("Supply invoice", f"TEST-{i + 51}", i // 4)
                line(d, 72, 293, "PAPER SUPPLIES    /    ORDER SUMMARY", 27, TEAL, True)
                y = 495 + (i // 4) * 95
                rows = [(local("Invoice total"), fmt(gross))]
                for j, (k, v) in enumerate(zip(labels, values)):
                    s = (
                        None
                        if variant == "missing" and j == pos
                        else fmt(v + int(variant == "conflict" and j == pos) * 100)
                    )
                    rows.append((k, s))
                for j, (k, v) in enumerate(rows):
                    row(d, y + j * 132, k, v, PALETTE[i // 4], j % 2 == 0)
                route = {
                    "missing": "abstain",
                    "conflict": "review",
                    "disagree": "review",
                    "obscured": "review",
                }.get(variant, "accept")
                answer = (
                    Answer(value=f"{values[pos]}.00", unit="INR", role="balance_due")
                    if route == "accept"
                    else None
                )
                yield Example(
                    "controls" if controls else "bilingual",
                    "invoice_payable",
                    f"BI-{i:02d}",
                    variant,
                    [im],
                    [financial_script(rows, rows[pos + 1], "balance_due")],
                    answer,
                    route,
                    lang,
                    f"language-{i // 4}",
                    extra={
                        "native_required": native,
                        "adjusted": True,
                        "language_review": "pending",
                    },
                )


def field_row(label, value, lang="en"):
    return dict(label=label, value=value, legible=value is not None, language=lang)


def cards(large=False):
    rng = random.Random(SEED)
    pilot = [
        ("A1", "2001-02-14", "normal"),
        ("A2", "2001-02-14", "reverse"),
        ("B1", "1998-09-06", "normal"),
        ("B2", "1998-09-06", "year"),
        ("C1", "2002-06-15", "both"),
        ("C2", "2002-06-15", "conflict"),
        ("D1", "2000-07-04", "covered"),
        ("D2", "2000-07-04", "ambiguous"),
    ]
    codes = rng.sample(range(1000, 9999), 100)
    if large:
        pilot = []
        for layout in range(10):
            kinds = [
                "normal",
                "reverse",
                "both",
                "normal",
                "both",
                "year",
                "covered",
                "absent",
                "conflict",
                "ambiguous",
            ]
            rng.shuffle(kinds)
            for kind in kinds:
                pilot.append(
                    (
                        str(codes[len(pilot)]),
                        f"{rng.randrange(1980, 2005)}-{rng.randint(1, 12):02d}-{rng.randint(1, 27):02d}",
                        kind,
                    )
                )
    for j, (code, iso, kind) in enumerate(pilot):
        dob = field_row("DOB", iso)
        issue = field_row("Issue date", "2025-12-02")
        rows = [dob, issue]
        if kind == "reverse":
            rows.reverse()
        if kind == "year":
            dob.update(value=iso[:4], label="Year of birth")
        if kind == "covered":
            dob.update(value=None, legible=False)
        if kind == "absent":
            rows = [issue]
        if kind == "ambiguous":
            dob["value"] = "04/07/" + iso[:4]
        if kind in ("both", "conflict"):
            rows.insert(
                1,
                field_row(
                    "ജനന തീയതി",
                    iso if kind == "both" else iso[:-2] + f"{int(iso[-2:]) + 1:02d}",
                    "ml",
                ),
            )
        if large:
            rng.shuffle(rows)
        layout = j // 10 + 1 if large else 0
        image = card(rows, "TEST-" + (code if large else f"M{7 + j // 2}"), layout)
        route = (
            "review"
            if kind in ("ambiguous", "conflict")
            else "abstain"
            if kind in ("year", "covered", "absent")
            else "accept"
        )
        yield Example(
            "study" if large else "cards",
            "card_dob",
            "CARD-" + (code if large else code[0]),
            code if not large else "clear",
            [image],
            [script(rows, dob if route != "abstain" else None)],
            Answer(value=iso, role="card_dob") if route == "accept" else None,
            route,
            "en-ml",
            f"club-{layout}",
            extra={"card": code, "case": kind, "language_review": "pending"},
            split="reserved" if large else "dev",
        )


def other_fields():
    for task, aliases in fields.LABELS.items():
        if task == "card_dob":
            continue
        label = aliases[0]
        value = {
            "card_name": "Mira Vale",
            "card_address": "12 Sample Lane",
            "employee_department": "Reading room",
        }.get(task, "2028-01-09" if task in fields.DATES else "00X-42")
        for case in ("clear", "missing", "conflict"):
            target = field_row(label, None if case == "missing" else value)
            rows = [
                field_row("Branch code", "BR-081"),
                field_row("DOB", "1999-08-11"),
                field_row(
                    "Expiry date" if "expiry" not in task else "Issue date",
                    "2027-01-11",
                ),
                target,
            ]
            if case == "conflict":
                rows.append(
                    field_row(
                        label, "2026-02-15" if task in fields.DATES else "OTHER-9"
                    )
                )
            im, d = page(
                task.replace("_", " ").title().split()[0] + " record", "TEST-X"
            )
            for j, r in enumerate(rows):
                row(d, 380 + 135 * j, r["label"], r["value"], alternate=j % 2 == 0)
            route = {"clear": "accept", "missing": "abstain", "conflict": "review"}[
                case
            ]
            yield Example(
                "fields",
                task,
                "sample-" + task,
                case,
                [im],
                [script(rows, target if target["value"] else None)],
                Answer(value=value, role=task) if route == "accept" else None,
                route,
                layout=task,
            )


def tables():
    for task in ("table_cell", "marksheet_marks"):
        marks = task == "marksheet_marks"
        cols = (
            [["Semester 2", "Maximum marks"], ["Semester 2", "Marks obtained"]]
            if marks
            else [["2024–25", "Actual"], ["2025–26", "Revised"]]
        )
        names = ["English", "History"] if marks else ["Kannur", "Kozhikode"]
        for case in (
            "normal",
            "nearby",
            "absent",
            "blank",
            "zero",
            "cut",
            "conflict",
            "footnote",
            "alias",
            "no_unit",
        ):
            im, d = page("Term record" if marks else "District funding", "TEST-T")
            unit = None if case == "no_unit" else "marks" if marks else "₹ lakh"
            line(d, 70, 306, unit or "Scale unavailable", 32, TEAL, True)
            for j, col in enumerate(cols):
                for k, part in enumerate(col):
                    line(d, 400 + 325 * j, 427 + k * 70, part, 31, INK, True, 303)
            cells = []
            for j, name in enumerate(
                names + ([names[0]] if case == "conflict" else [])
            ):
                y = 610 + j * 125
                d.rectangle(
                    (60, y - 64, 1050, y + 36), TINT if j % 2 == 0 else "#FAFAFA"
                )
                line(d, 80, y, name)
                for c, col in enumerate(cols):
                    v = (
                        ("100" if marks and c == 0 else "18" if j == c else "12")
                        if j < 2
                        else "24"
                    )
                    if not j and c:
                        v = {"blank": None, "zero": "0"}.get(case, v)
                    cell = dict(row=name, header=col, unit=unit, value=v)
                    if case == "alias" and not j:
                        cell["aliases"] = ["North"]
                    if case == "footnote" and not j and c:
                        cell["footnote"] = "Scale provisional"
                    cells.append(cell)
                    line(
                        d,
                        455 + 320 * c,
                        y,
                        (v or "") + ("*" if "footnote" in cell else ""),
                    )
            if case in ("alias", "footnote"):
                line(
                    d,
                    80,
                    1044,
                    "North = " + names[0] if case == "alias" else "* Scale provisional",
                )
            if case == "cut":
                im = im.crop((0, 0, 1120, 727))
            q = dict(
                row={"absent": "West", "alias": "North", "nearby": names[1]}.get(
                    case, names[0]
                ),
                column=cols[1],
            )
            route = (
                "review"
                if case in ("conflict", "cut", "footnote", "no_unit")
                else "abstain"
                if case in ("blank", "absent")
                else "accept"
            )
            chosen = None if route == "abstain" else cells[3 if case == "nearby" else 1]
            answer = (
                Answer(
                    value=chosen["value"],
                    role=task,
                    unit=unit,
                    row=q["row"],
                    header=cols[1],
                )
                if route == "accept"
                else None
            )
            yield Example(
                "tables",
                task,
                "grid-" + task,
                case,
                [im],
                [script(cells, chosen, complete=case != "cut")],
                answer,
                route,
                layout="grid",
                query=q,
            )


def marked(i, lang, question, options, key, source=None):
    positions_order = list(range(4)) * 6
    random.Random(SEED).shuffle(positions_order)
    start = positions_order[i % 24]
    for variant, positions in [
        ("single", [start]),
        ("moved", [(start + 1) % 4]),
        ("blank", []),
        ("multiple", [start, (start + 1) % 4]),
    ]:
        im, d = page("Response sheet", f"TEST-Q{i:02d}")
        y = wrapped(d, 72, 302, question, 966, 35) + 87
        marks = []
        for j, option in enumerate(options):
            letter = "ABCD"[j]
            marks.append(dict(letter=letter, active=j in positions))
            d.ellipse(
                (85, y - 35, 127, y + 7),
                outline=TEAL,
                width=4,
                fill=TEAL if j in positions else None,
            )
            line(d, 164, y, letter, 31, TEAL, True)
            y = wrapped(d, 242, y, option, 790, 32) + 61
        if y > 1340:
            raise ValueError("Options overflow the page")
        route = (
            "accept" if len(positions) == 1 else "review" if positions else "abstain"
        )
        mark = (
            marks[start if variant != "moved" else (start + 1) % 4]
            if positions
            else None
        )
        answer = (
            Answer(value=mark["letter"], role="marked_option")
            if route == "accept"
            else None
        )
        yield Example(
            "bhasha" if source else "marks",
            "marked_option",
            source or f"Q-{i}",
            variant,
            [im],
            [script(marks, mark)],
            answer,
            route,
            lang,
            "response",
            extra={"key": key, "language_review": "pending"},
            kind="derived" if source else "synthetic",
        )


def marks():
    for i in range(24):
        for lang in ("hi", "ml"):
            q = (
                f"{i + 10} और 5 का योग कितना है?"
                if lang == "hi"
                else f"{i + 10} ഉം 5 ഉം ചേർന്നാൽ എത്ര?"
            )
            options = [str(i + 15 + (k - (i // 4) % 4)) for k in range(4)]
            yield from marked(i, lang, q, options, "ABCD"[(i // 4) % 4])


def passage(family, lang, context, question, value, kind="synthetic"):
    import re

    sentences = re.split(r"(?<=[.!?।])\s+", context)
    if context.count(value) != 1:
        raise ValueError("Alternative support")
    for hide in (False, True):
        im, d = page("Reading exercise", "TEST-R")
        shown = " ".join(s for s in sentences if not hide or value not in s)
        if wrapped(d, 75, 320, shown, 960, 32) > 1240:
            raise ValueError("Passage overflow")
        span = dict(value=value, quote=next(s for s in sentences if value in s))
        yield Example(
            "passages" if kind == "synthetic" else "indicqa",
            "passage_span",
            family,
            "removed" if hide else "supported",
            [im],
            [script([] if hide else [span], None if hide else span)],
            None if hide else Answer(value=value, role="passage_span"),
            "abstain" if hide else "accept",
            lang,
            "passage",
            query=dict(question=question),
            kind=kind,
        )


def workflows():
    yield from passage(
        "story",
        "en",
        "The club has six rooms. The library opens on Tuesday. Entry is free.",
        "On which day does the library open?",
        "Tuesday",
    )
    for case in ("filled", "blank", "unchecked", "obscured"):
        value = {"filled": "Green", "unchecked": "Unchecked"}.get(case)
        label = "Newsletter" if case == "unchecked" else "Preferred group"
        im, d = page("Club application", "TEST-F")
        row(d, 381, "Current group", "Blue")
        row(d, 551, label, "" if case == "blank" else value, alternate=True)
        rows = [field_row("Current group", "Blue"), field_row(label, value)]
        yield Example(
            "forms",
            "form_field",
            "form",
            case,
            [im],
            [script(rows, rows[1] if value else None)],
            Answer(value=value, role="form_field", row=label) if value else None,
            "accept" if value else "abstain",
            query=dict(field=label),
        )
    for case in ("supported", "amendment", "conflict", "missing", "incomplete"):
        images, scripts = [], []
        for i in (1, 2):
            im, d = page("Club notice", f"PAGE {i}")
            value = (
                ("Monday" if i == 1 else "Friday")
                if (
                    i == 1
                    and case in ("supported", "amendment", "conflict")
                    or i == 2
                    and case in ("amendment", "conflict")
                )
                else None
            )
            replace = case == "amendment" and i == 2
            line(
                d,
                70,
                311,
                "Amendment replaces page 1" if replace else "Meeting schedule",
                36,
                TEAL,
                True,
            )
            text = f"Club day is {value}." if value else "Location is the reading room."
            line(d, 70, 455, text)
            span = dict(value=value, quote=text, supersedes=1 if replace else None)
            if case == "incomplete" and i == 2:
                im = im.crop((0, 0, 1120, 325))
            images.append(im)
            scripts.append(
                script(
                    [span] if value else [],
                    span if value else None,
                    complete=not (case == "incomplete" and i == 2),
                )
            )
        route = (
            "accept"
            if case in ("supported", "amendment")
            else "abstain"
            if case == "missing"
            else "review"
        )
        answer = (
            Answer(
                value="Monday" if case == "supported" else "Friday",
                role="document_qa",
                page=1 if case == "supported" else 2,
            )
            if route == "accept"
            else None
        )
        yield Example(
            "documents",
            "document_qa",
            "notice",
            case,
            images,
            scripts,
            answer,
            route,
            query=dict(question="What is the current club day?"),
        )


GENERATORS = {
    "financial": financial,
    "bilingual": bilingual,
    "controls": lambda: bilingual(True),
    "cards": cards,
    "fields": other_fields,
    "tables": tables,
    "marks": marks,
    "workflows": workflows,
    "study": lambda: cards(True),
}


def ocr():
    """Three fictional text crops for software checks, outside Sarvam."""
    for i, (lang, text) in enumerate(
        (
            ("en", "Balance due ₹9,800.00"),
            ("hi", "शेष देय राशि ₹९,८००.००"),
            ("ml", "ബാക്കി നൽകേണ്ട തുക ₹൯,൮൦൦.൦൦"),
        )
    ):
        image = Image.new("RGB", (1000, 210), "white")
        d = ImageDraw.Draw(image)
        line(d, 35, 50, "FICTIONAL SAMPLE", 22, TEAL, True)
        line(d, 35, 151, text, 49, INK, width=910)
        block = {"text": text}
        yield Example(
            "ocr",
            "ocr_block",
            "crop-demo",
            "read",
            [image],
            [script([block], block)],
            Answer(value=text, role="ocr_block"),
            lang=lang,
            layout="block",
            extra={"numbers": [text.split("₹")[-1]]},
        )


GENERATORS["ocr"] = ocr
