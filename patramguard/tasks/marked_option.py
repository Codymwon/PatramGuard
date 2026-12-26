from typing import Literal
from .core import Strict, review, missing, accept


class Mark(Strict):
    letter: Literal["A", "B", "C", "D"]
    active: bool | None


def resolve(task, query, pages):
    rows = pages[0][1].rows
    if any(x.active is None for x in rows) or len({x.letter for x in rows}) != len(
        rows
    ):
        return review("UNCLEAR_MARK")
    active = [x.letter for x in rows if x.active]
    if len(active) > 1:
        return review("MULTIPLE_MARKS")
    if not active:
        return missing("NO_MARK")
    return accept(active[0], task, checks={"single_mark": True})
