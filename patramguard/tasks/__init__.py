"""Explicit opt-in task registry. Page indices are assigned by the orchestrator."""

from . import finance, fields, marked_option, table_cell, passage_span
from .core import (
    Task,
    Empty,
    FieldQuery,
    TableQuery,
    Question,
    Result as Result,
    review,
)

TASKS: dict[str, Task] = {}


def register(task):
    if task.name in TASKS:
        raise ValueError("Duplicate task")
    TASKS[task.name] = task


for name in ("invoice_payable", "invoice_total"):
    register(
        Task(
            name,
            Empty,
            finance.ShortRow,
            finance.prompt(name, "A"),
            finance.prompt(name, "B"),
            finance.resolve,
            version="1.1.0",
            financial=True,
        )
    )
for name in [*fields.LABELS, "form_field"]:
    target = fields.LABELS.get(name, ("the queried field",))[0]
    suffix = (
        " Include exact label, raw value, language, legible. Use null for unreadable. "
        "Copy printed order_text such as DD/MM/YYYY and use order DMY, MDY or YMD only when printed, else null. "
        "Keep leading zeros and distinguish unchecked from obscured."
    )
    register(
        Task(
            name,
            FieldQuery if name == "form_field" else Empty,
            fields.Field,
            f"Find the full printed {target}. Do not substitute a neighbouring field or infer dates. "
            "Report conflicts as ambiguous." + suffix,
            "List every printed field in all languages including incomplete and covered fields."
            + suffix,
            fields.resolve,
        )
    )
for name in ("table_cell", "marksheet_marks"):
    register(
        Task(
            name,
            TableQuery,
            table_cell.Cell,
            "Find the requested cell. Copy row, header path (array), unit including scale, and numeric value.",
            "Reconstruct the table with one row object per cell, including blanks as null. Repeat all merged "
            "headers as a full header array. Copy unit and scale, printed aliases, unresolved footnotes and legibility.",
            table_cell.resolve,
        )
    )
register(
    Task(
        "marked_option",
        Empty,
        marked_option.Mark,
        "Copy only the single actively marked letter. Never solve. Multiple marks are ambiguous.",
        "List A through D with active true for visible marks, false for empty, null if unclear. Never solve.",
        marked_option.resolve,
    )
)
for name in ("passage_span", "document_qa"):
    suffix = " Copy the exact value and supporting quote. Include supersedes only for an explicit superseded page number."
    register(
        Task(
            name,
            Question,
            passage_span.Span,
            "Find the printed answer or report missing." + suffix,
            "List all candidate answers supported on this page including amendments."
            + suffix,
            passage_span.resolve,
        )
    )
register(
    Task(
        "ocr_block",
        Empty,
        passage_span.Block,
        "Copy the complete visible text exactly.",
        "Transcribe all printed lines in reading order.",
        passage_span.ocr,
    )
)


def single(task, query, reads, direct, scope):
    if len(reads) != scope or any(x is None for x in reads):
        return review("READ_FAILURE")
    if scope != 1 and task.name != "document_qa":
        return review("INVALID_SCOPE")
    if any(not x.complete for x in reads):
        return review("INCOMPLETE_SEARCH")
    if any(x.state == "ambiguous" for x in reads):
        return review("AMBIGUOUS")
    if (
        not direct
        and task.name == "marked_option"
        and {x.letter for x in reads[0].rows} != set("ABCD")
    ):
        return review("INCOMPLETE_OPTIONS")
    if task.name == "document_qa" and any(x.state == "unclear" for x in reads):
        return review("INCOMPLETE_SEARCH")
    return task.resolve(task.name, query, list(enumerate(reads, 1)))


def decide(task, query, a, b, policy="B3", scope=1):
    """No metadata, source keys, prior answers or references are accepted."""
    q = task.request(query)
    if scope < 1:
        return review("INCOMPLETE_SEARCH")
    if task.financial:
        if (
            scope != 1
            or (policy != "transcript" and (len(a) != 1 or not a[0]))
            or (policy != "direct" and (len(b) != 1 or not b[0]))
        ):
            return review("READ_FAILURE")
        return task.resolve(task.name, a[0] if a else None, b[0] if b else None, policy)
    ar = single(task, q, a, True, scope) if policy != "transcript" else None
    br = single(task, q, b, False, scope) if policy != "direct" else None
    if policy in ("direct", "transcript"):
        result = ar or br
        reads = a if ar else b
    else:
        reads = a + b
        if "READ_FAILURE" in (ar.reason, br.reason):
            return review("READ_FAILURE")
        if "INCOMPLETE_SEARCH" in (ar.reason, br.reason):
            result = review("INCOMPLETE_SEARCH")
        elif br.status == "review":
            result = br
        elif br.status == "abstain" and task.name == "card_dob" and not ar.answer:
            result = br if ar.reason != "DATE_CONFLICT" else ar
        elif ar.status == "review":
            result = ar
        elif ar.status == br.status and ar.answer == br.answer:
            result = br
        elif (
            policy == "agreement"
            and ar.answer
            and br.answer
            and ar.answer.value == br.answer.value
        ):
            result = ar
        else:
            result = review(
                "ROLE_UNCERTAIN" if task.name == "card_dob" else "READ_DISAGREEMENT"
            )
    issue = next((r.capture for r in reads if r and r.capture), None)
    if issue:
        if result.answer:
            result = review("CAPTURE_PROBLEM")
        return result.model_copy(update={"retake": issue})
    return result
