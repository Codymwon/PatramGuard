from pydantic import Field
from .core import Strict, Text, review, missing, accept


class Span(Strict):
    value: Text
    quote: Text
    supersedes: int | None = Field(default=None, ge=1)


def resolve(task, query, pages):
    by_page = {}
    retired = set()
    for index, read in pages:
        for row in read.rows:
            if row.value not in row.quote:
                return review("UNSUPPORTED_SPAN")
            if row.supersedes is not None:
                if (
                    task != "document_qa"
                    or row.supersedes >= index
                    or row.supersedes not in by_page
                ):
                    return review("INVALID_AMENDMENT")
                if row.supersedes in retired:
                    return review("CONFLICTING_AMENDMENTS")
                retired.add(row.supersedes)
            by_page.setdefault(index, set()).add(row.value)
    current = {i: vs for i, vs in by_page.items() if i not in retired}
    values = set().union(*current.values())
    if not values:
        return missing("NO_SUPPORT")
    if len(values) != 1:
        return review("CONFLICTING_FIELDS")
    return accept(
        values.pop(),
        task,
        page=min(current) if task == "document_qa" else None,
        checks={"span_in_quote": True, "amended": bool(retired)},
    )


class Block(Strict):
    text: Text


def ocr(task, query, pages):
    lines = [r.text for _, p in pages for r in p.rows]
    return accept("\n".join(lines), task) if lines else missing("NO_TEXT")
