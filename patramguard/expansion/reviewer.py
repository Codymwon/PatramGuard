"""Opt-in reviewer. No arbitrary fixture response for unseen uploads."""

import json
from pathlib import Path
import uuid
import streamlit as st
from patramguard.archive import RunArchiver
from patramguard.readers.image_io import (
    MAX_FILE_BYTES,
    load_sanitized_image,
    image_sha256,
)
from patramguard.tasks import TASKS
from patramguard.tasks.core import FieldQuery, TableQuery, Question, Result, review
from .settings import settings, configure, DEFAULT
from .runner import batch_predictions
from .reader import Live, Fixture
from .pack import generate, opaque
from .capture import GUIDE
from . import VERSION

HELP = {
    "DATE_CONFLICT": "The dates conflict, are impossible or lack a clear day and month order. Check the printed date format.",
    "ROLE_UNCERTAIN": "Check that both readings refer to the requested field. An issue date cannot fill a birth date.",
    "MISSING_DOB": "No complete birth date was visible. Keep the field empty.",
    "BILINGUAL_CONFLICT": "The two labels point to different financial roles. Check both languages on the original.",
    "UNREADABLE_LABEL": "At least one label could not be mapped safely. Check each printed language.",
    "MULTIPLE_MARKS": "More than one choice appears active. Check the marks without solving the question.",
    "NO_MARK": "No active answer mark was found. Leave this item blank.",
    "MISSING_AXIS": "The requested row and complete column path were not found together.",
    "MISSING_UNIT": "Check the unit and scale against the table heading.",
    "BLANK_CELL": "The requested cell is blank. Do not enter zero.",
    "INCOMPLETE_SEARCH": "A page or table may be incomplete. Verify the page count and supply the full document.",
    "READ_FAILURE": "A reading failed validation. Check the original and refer the document for manual entry.",
    "PRIMARY_VERIFIER_DISAGREEMENT": "The primary financial verifier could not confirm the draft. Reconcile the original bill and ledger.",
    "ARITHMETIC_CONFLICT": "Printed figures do not reconcile. Check payments, credits and totals against the original.",
    "NO_SUPPORT": "No supporting passage was found in the supplied pages.",
}


def decode(files, multi):
    if not files or len(files) > 24 or sum(len(b) for b in files) > MAX_FILE_BYTES:
        raise ValueError("Upload size")
    pages = []
    for b in files:
        if b.startswith(b"%PDF-"):
            import pypdfium2 as pdfium

            if len(files) != 1:
                raise ValueError("One PDF only")
            pdf = pdfium.PdfDocument(b)
            try:
                if not 1 <= len(pdf) <= 24 or not multi and len(pdf) != 1:
                    raise ValueError("Invalid scope")
                for page in pdf:
                    w, h = page.get_size()
                    if not 1 < min(w, h) <= max(w, h) < 20000:
                        raise ValueError("Page dimensions")
                    bitmap = page.render(scale=min(3.0, 1600 / max(w, h)))
                    pages.append(load_sanitized_image(bitmap.to_pil()))
                    bitmap.close()
                    page.close()
            finally:
                pdf.close()
        else:
            pages.append(load_sanitized_image(b, max_side=1600))
    if not pages or not multi and len(pages) != 1:
        raise ValueError("Wrong page count")
    return pages


@st.cache_resource
def live():
    return Live(settings())


def demo(task, lang, choice):
    cfg = settings()
    dataset = {
        "invoice_payable": "bilingual" if lang != "en" else "financial",
        "invoice_total": "financial",
        "card_dob": "cards",
        "table_cell": "tables",
        "marksheet_marks": "tables",
        "marked_option": "marks",
        "ocr_block": "ocr",
        "form_field": "workflows",
        "document_qa": "workflows",
        "passage_span": "workflows",
    }.get(task, "fields")
    with RunArchiver(stage="smoke", tag="expand_preview", reader="fixture") as run:
        configure(run, DEFAULT, cfg)
        selected = None
        options = []
        for ex in generate(dataset, task, lang):
            if ex.condition not in options:
                options.append(ex.condition)
            if selected is None or (
                ex.condition == choice and selected.condition != choice
            ):
                selected = ex
            if (
                len(options) == 23
                or (dataset == "bilingual" and len(options) == 4)
                or (dataset == "marks" and len(options) == 4)
            ):
                break
        if dataset == "bilingual":
            for ex in generate("controls", task, lang):
                if ex.condition not in options:
                    options.append(ex.condition)
                    if ex.condition == choice:
                        selected = ex
        if selected is None:
            raise ValueError("No demonstration")
        run.finalize(
            metrics=dict(preview=True, condition=selected.condition),
            note="Fictional demonstration",
        )
        return selected, options


def benchmark():
    from .reporting import read_run

    paths = sorted(
        (Path("results/expansion") / VERSION).glob("*/result.json"), reverse=True
    )
    if not paths:
        st.info("No completed X1 exports in the default results folder.")
        return
    folder = st.selectbox(
        "Completed run", [p.parent for p in paths], format_func=lambda p: p.name
    )
    try:
        result, rows, _ = read_run(folder)
        st.caption(f"{result['reader']} · {result['stage']} · read-only")
        st.dataframe(
            json.loads((folder / "summary.json").read_text())["groups"], hide_index=True
        )
        st.subheader("Referral and error analysis")
        st.dataframe(
            [
                {
                    k: r[k]
                    for k in (
                        "task",
                        "lang",
                        "policy",
                        "condition",
                        "status",
                        "reason",
                        "category",
                    )
                }
                for r in rows
                if r["category"] != "ok"
            ],
            hide_index=True,
        )
    except Exception:
        st.error("Cannot validate the export against its archive.")


def query_controls(task, q, disabled):
    if task.query == FieldQuery:
        return {
            "field": st.text_input(
                "Printed field", q.get("field", ""), disabled=disabled
            )
        }
    if task.query == TableQuery:
        row = st.text_input("Requested row", q.get("row", ""), disabled=disabled)
        header = st.text_input(
            "Complete header path, separated by /",
            " / ".join(q.get("column", [])),
            disabled=disabled,
        )
        return dict(row=row, column=[x.strip() for x in header.split("/")])
    if task.query == Question:
        return dict(
            question=st.text_input("Question", q.get("question", ""), disabled=disabled)
        )
    return {}


def approved_result(decisions, final):
    result = Result.model_validate(decisions[final])
    if result.answer and "original" in decisions:
        guard = Result.model_validate(decisions["original"])
        if result.answer != guard.answer:
            return review("PRIMARY_VERIFIER_DISAGREEMENT")
    return result


def verify(reader, kind, task, query, pages, parent):
    rid = uuid.uuid4().hex
    cfg = settings()
    with RunArchiver(stage="smoke", tag="expand_reviewer", reader=kind) as run:
        configure(run, DEFAULT, cfg)
        if kind == "patram":
            reader = live()
            run.accounting.attach(reader.reader)
        final = "guided" if task.financial else "B3"
        names = ["direct", "transcript", final]
        if task.name == "invoice_payable":
            names.append("original")
        data, reads = next(
            batch_predictions(
                run,
                reader,
                task,
                query,
                [pages],
                [rid],
                names,
            )
        )
        result = approved_result(data["decisions"], final)
        data["reviewer"] = result.model_dump()
        run.policies["enabled"] = names
        run.model_info.update(expected_cases=1, actual_cases=1)
        run.append_local_trace("case_traces.jsonl", data)
        run.finalize(
            metrics=dict(
                status=result.status,
                reason=result.reason,
                request_id=rid,
                parent=parent,
            ),
            inspect_torch=kind == "patram",
            note="Reviewer processing",
        )
        return rid, result, reads, data, parent


def display(result, reads, data):
    if result.answer:
        st.success("Accepted · supported by both reads")
        st.metric("Verified field", result.answer.value)
        if result.answer.page:
            st.caption(f"Supported on page {result.answer.page}")
        if result.answer.unit:
            st.text(result.answer.unit)
        st.json(result.export())
    elif result.status == "review":
        st.warning(
            "Human review required. Check missing, conflicting or uncertain evidence."
        )
    else:
        st.info(
            "No supported answer. Obtain an unobscured original or leave the field blank."
        )
    st.caption(result.reason.replace("_", " ").title())
    if result.reason in HELP:
        st.write(HELP[result.reason])
    for name, label in [
        ("direct", "Pass A · Direct"),
        ("transcript", "Pass B · Independent evidence"),
    ]:
        decision = data["decisions"][name]
        st.write(
            label, decision["status"], decision["reason"].replace("_", " ").lower()
        )
        if result.answer and decision["answer"]:
            evidence = decision["answer"]
            st.text(
                " · ".join(
                    str(evidence[k])
                    for k in ("role", "value", "unit")
                    if evidence.get(k)
                )
            )
    for key, value in result.checks.items():
        st.text(f"{key.replace('_', ' ').title()}   {value}")
    with st.expander("Evidence by page", expanded=True):
        for i, page in enumerate(reads["B"], 1):
            st.caption(f"Page {i}")
            if page is None:
                st.text("Read failed")
                continue
            for row in page.rows:
                rec = row.model_dump()
                if not result.answer:
                    # Model-provided free text can itself contain a refused value.
                    rec = {k: v for k, v in rec.items() if k == "legible"}
                    rec["value"] = "Withheld"
                st.text("  ·  ".join(str(v) for v in rec.values() if v is not None))
    if result.answer:
        note = (
            "Draft only. Ledger review required."
            if data.get("financial")
            else "Draft extraction only."
        )
        st.caption(note)
        st.download_button(
            "Download approved JSON",
            json.dumps(
                dict(
                    task=data["task"],
                    reader=data["reader"],
                    answer=result.export(),
                    note=note,
                ),
                ensure_ascii=False,
                indent=2,
            ),
            "approved.json",
            "application/json",
        )


def main(lock):
    st.caption(
        f"Research expansion · {VERSION} · Experimental · Fictional cards only · No identity checks"
    )
    if (
        st.sidebar.radio("Workspace", ["Review document", "Benchmark analysis"])
        == "Benchmark analysis"
    ):
        benchmark()
        return
    kind = st.sidebar.radio(
        "Reader",
        ["fixture", "patram"],
        format_func=lambda k: "Fixture · simulated"
        if k == "fixture"
        else "Live Patram",
    )
    fixture = kind == "fixture"
    if fixture:
        st.warning("Scripted fixture readings. No live extraction.")
    else:
        st.info(
            "Live Patram · Use permitted material only. Private traces are retained locally."
        )
    task = TASKS[st.selectbox("Document task", [t for t in TASKS if t])]
    choices = {
        "invoice_payable": ["en", "en-ml", "en-hi"],
        "card_dob": ["en-ml"],
        "ocr_block": ["en", "hi", "ml"],
        "marked_option": ["hi", "ml"],
    }
    lang = st.selectbox(
        "Language",
        choices.get(task.name, ["en"])
        if fixture
        else ["en", "en-hi", "en-ml", "hi", "ml"],
    )
    prefix = (kind, task.name, lang)
    if st.session_state.get("x_prefix") != prefix:
        st.session_state.update(x_prefix=prefix, x_result=None, x_parent=None)
    if not fixture and st.session_state.get("x_parent"):
        if st.button("End retake and start a new document"):
            st.session_state.update(x_result=None, x_parent=None)
            st.rerun()
    reader = None
    try:
        if fixture:
            k = "x_demo_" + task.name + lang
            ex, options = demo(task.name, lang, st.session_state.get(k))
            st.selectbox("Example", options, key=k)
            query = query_controls(task, ex.query, True)
            pages = ex.pages
            reader = Fixture(
                {
                    opaque(image_sha256(im), task.name, query, stage): json.dumps(raw)
                    for im, p in zip(pages, ex.scripts)
                    for stage, raw in p.items()
                }
            )
        else:
            query = query_controls(task, {}, False)
            multi = task.name == "document_qa"
            files = st.file_uploader(
                "PDF or page images in reading order"
                if multi
                else "Single-page PDF or image",
                type=["png", "jpg", "jpeg", "pdf", "webp"],
                accept_multiple_files=True,
                key="x_files_" + str(st.session_state.get("x_parent")),
            )
            if not files:
                st.session_state.x_result = None
                return
            pages = decode([f.getvalue() for f in files], multi)
        task.request(query)
    except Exception:
        st.session_state.x_result = None
        st.error(
            "Check the query and page order. Use a single PDF or still images, up to 24 pages and 25 MB."
        )
        return
    key = opaque(prefix, query, [image_sha256(p) for p in pages])
    if st.session_state.get("x_key") != key:
        st.session_state.update(x_key=key, x_result=None)
    left, right = st.columns([1.15, 1])
    with left:
        st.subheader("Source document")
        index = st.selectbox("Page", range(1, len(pages) + 1))
        st.image(pages[index - 1], width="stretch")
    with right:
        st.subheader("Evidence review")
        st.caption(
            f"{task.name.replace('_', ' ').title()}   ·   {lang}   ·   {len(pages)} page(s)"
        )
        if st.button("Check evidence", type="primary", width="stretch"):
            st.session_state.x_result = None
            try:
                with lock:
                    st.session_state.x_result = verify(
                        reader,
                        kind,
                        task,
                        query,
                        pages,
                        st.session_state.get("x_parent"),
                    )
            except Exception:
                st.error("Reader unavailable. Export disabled.")
        if st.session_state.x_result:
            rid, result, reads, data, parent = st.session_state.x_result
            data.update(task=task.name, reader=kind, financial=task.financial)
            if parent:
                st.caption("Guided retake · additional human work")
            display(result, reads, data)
            if result.retake and not fixture and not parent:
                st.info(GUIDE[result.retake])
                if st.button("Request one new photo"):
                    st.session_state.update(x_parent=rid, x_result=None)
                    st.rerun()
