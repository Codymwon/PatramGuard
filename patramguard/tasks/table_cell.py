"""Match every level of the column header. Never treat a blank as zero."""

from decimal import Decimal
from pydantic import Field
from .core import Strict, Text, norm, digits, review, missing, accept
from patramguard.money import parse_money


class Cell(Strict):
    row: Text
    header: list[Text] = Field(min_length=1, max_length=8)
    unit: Text | None
    value: Text | None
    aliases: list[Text] = Field(default_factory=list)
    footnote: Text | None = None
    legible: bool = True


def key(s):
    return norm(digits(s)).replace("–", "-").replace("—", "-")


def resolve(task, query, pages):
    matches = []
    for _, read in pages:
        for cell in read.rows:
            if key(query.row) not in {key(v) for v in [cell.row, *cell.aliases]}:
                continue
            if list(map(key, cell.header)) != list(map(key, query.column)):
                continue
            matches.append(cell)
    if not matches:
        return missing("MISSING_AXIS")
    answers = set()
    blanks = 0
    for cell in matches:
        if not cell.legible or cell.footnote:
            return review("UNCLEAR_CELL")
        if cell.value is None or (
            task == "marksheet_marks" and norm(cell.value) in ("absent", "ab")
        ):
            blanks += 1
            continue
        if not cell.unit or norm(cell.unit) in ("unknown", "?", "-"):
            return review("MISSING_UNIT")
        if task == "marksheet_marks" and (
            norm(cell.unit) != "marks" or norm(query.column[-1]) != "marks obtained"
        ):
            return review("WRONG_COLUMN")
        v = parse_money(digits(cell.value))
        if v.ambiguous or v.value is None or v.currency_mark:
            return review("AMBIGUOUS_FORMAT")
        answers.add((v.value, key(cell.unit)))
    if not answers:
        return missing("BLANK_CELL")
    if len(answers) > 1 or blanks:
        return review("CELL_CONFLICT")
    v, u = answers.pop()
    return accept(
        format(Decimal(v).normalize(), "f"),
        task,
        unit=u,
        row=query.row,
        header=query.column,
        checks={"row": True, "full_header": True, "unit": True},
    )


def expand_headers(matrix):
    """Expand reviewed HTML-style row/column spans to one path per leaf column."""
    grid = {}
    for r, level in enumerate(matrix):
        col = 0
        for text, rs, cs in level:
            while (r, col) in grid:
                col += 1
            if not text or not 1 <= rs <= len(matrix) - r or not 1 <= cs <= 128:
                raise ValueError("Invalid span")
            for i in range(r, r + rs):
                for j in range(col, col + cs):
                    if (i, j) in grid:
                        raise ValueError("Overlap")
                    grid[i, j] = (text, r)
            col += cs
    width = max(j for _, j in grid) + 1
    if len(grid) != width * len(matrix):
        raise ValueError("Incomplete headers")
    return [
        [grid[r, c][0] for r in range(len(matrix)) if grid[r, c][1] == r]
        for c in range(width)
    ]
