import json
import pytest
from pydantic import ValidationError
from patramguard.tasks import TASKS, decide
from patramguard.tasks.core import Result, Answer
from patramguard.tasks.fields import iso_date
from patramguard.tasks.finance import translate, money_text
from patramguard.tasks.table_cell import expand_headers
from patramguard.expansion.examples import (
    cards,
    financial,
    bilingual,
    other_fields,
    tables,
    workflows,
    marked,
    script,
    field_row,
)
from patramguard.expansion.runner import combine
from patramguard.expansion.reader import parse


def read(task, scripts):
    return {s: [task.parse(json.dumps(p[s]), s) for p in scripts] for s in scripts[0]}


def evaluate(ex, policy="B3"):
    task = TASKS[ex.task]
    return combine(task, ex.query, read(task, ex.scripts), policy, len(ex.pages))


@pytest.mark.parametrize("factory", [cards, other_fields, tables, workflows])
def test_generated_routes(factory):
    for ex in factory():
        d = evaluate(ex)
        assert (d.status, d.answer) == (ex.route, ex.answer), (ex.task, ex.condition, d)
        if d.answer:
            assert d.export()["value"] == ex.answer.value
        else:
            with pytest.raises(ValueError):
                d.export()


@pytest.mark.parametrize(
    "bad",
    ["31/04/2001", "29/02/2001", "04/07/2000", "00-01-2000", "01/01/01", "2000-13-10"],
)
def test_bad_date(bad):
    with pytest.raises(ValueError):
        iso_date(bad)


@pytest.mark.parametrize(
    ("raw", "order", "expected"),
    [
        ("2000", None, None),
        ("04/2001", None, None),
        ("04/07/2000", "DMY", "2000-07-04"),
        ("04/07/2000", "MDY", "2000-04-07"),
        ("29/02/2000", None, "2000-02-29"),
        ("01 May 2000", None, "2000-05-01"),
        ("२००१-०९-०६", None, "2001-09-06"),
    ],
)
def test_calendar(raw, order, expected):
    assert iso_date(raw, order) == expected


def test_dob_missing_and_wrong_role():
    t = TASKS["card_dob"]
    dob = field_row("DOB", "2001-04-12")
    issue = field_row("Issue date", "2019-04-12")
    for rows, expected in [([dob, issue], "review"), ([issue], "abstain")]:
        pair = read(t, [script(rows, issue)])
        d = decide(t, {}, pair["A"], pair["B"])
        assert d.status == expected and not d.answer
    assert decide(t, {}, [None], pair["B"]).reason == "READ_FAILURE"


@pytest.mark.parametrize(
    "issue", ["glare", "blur", "obstruction", "tilt", "cropped", "low_light"]
)
def test_capture_problem_never_promotes(issue):
    t = TASKS["card_dob"]
    dob = field_row("DOB", "2001-04-12")
    data = read(t, [script([dob], dob, capture=issue)])
    decision = decide(t, {}, data["A"], data["B"])
    assert decision.retake == issue and not decision.answer


def test_invalid_model_output():
    for task in TASKS.values():
        for bad in (
            "{}",
            '{"state":"found","state":"missing"}',
            "null",
            "[]",
            "{",
            "extra {}",
            "",
        ):
            assert parse(task, "A", bad, {})[0] is None
        assert parse(task, "B", "{}", {"truncated": True}) == (None, "truncated")
        with pytest.raises(ValidationError):
            task.prompt({"gold": "secret"}, "A")
    assert (
        parse(
            TASKS["invoice_total"],
            "short",
            '{"r":[{"v":null,"ok":true,"l":"Total"}],"cut":false}',
            {},
        )[0]
        is None
    )
    with pytest.raises(ValidationError):
        Result(
            status="abstain", answer=Answer(value="0", role="total"), reason="invalid"
        )


def test_finance_same_pixels_distinct_targets_and_recovery():
    examples = list(financial())
    for x, y in zip(examples[::2], examples[1::2]):
        assert x.pages[0] is y.pages[0]
        if x.condition == "advance":
            assert evaluate(x).answer.value != evaluate(y).answer.value
        for ex in (x, y):
            d = evaluate(ex)
            if d.answer:
                assert d.answer == ex.answer, ex.condition
            if ex.route != "accept":
                assert not d.answer
            if ex.condition == "off_box" and ex.task == "invoice_payable":
                assert d.status == "review"
                assert evaluate(ex, "recovery").answer == ex.answer
            if ex.condition == "wrong_role" and ex.task == "invoice_payable":
                assert d.status == "review"


@pytest.mark.parametrize(
    "name",
    ["Balance due / മുൻകൂർ നൽകിയ തുക", "Invoice total / शेष देय राशि", "Balance due / ?"],
)
def test_contradictory_language(name):
    with pytest.raises(ValueError):
        translate(name)


def test_indic_native():
    assert money_text("൧,൨൩൪.൦൫ രൂപ") == "1,234.05 ₹"
    assert money_text("१२३ रुपये") == "123 ₹"
    assert translate("शेष देय राशि") == "Balance due"


def test_languages_and_swap_pixels():
    from itertools import islice
    from PIL import ImageChops

    examples = list(islice(bilingual(), 24))
    for i in range(0, len(examples), 4):
        a, b, c, d = examples[i : i + 4]
        assert ImageChops.difference(a.pages[0], b.pages[0]).getbbox()[2] < 745
        assert a.answer.value != b.answer.value
        for ex in (a, b, c, d):
            result = evaluate(ex)
            assert (result.answer, result.status) == (ex.answer, ex.route)
    for ex in bilingual(True):
        assert evaluate(ex).status == "review"


def test_moved_marks_and_wrong_key():
    from PIL import ImageChops

    items = list(marked(0, "hi", "एक", ["1", "2", "3", "4"], "A"))
    for x in items:
        assert evaluate(x).answer == x.answer
    rect = ImageChops.difference(items[0].pages[0], items[1].pages[0]).getbbox()
    assert rect[0] >= 85 and rect[2] <= 128
    assert items[0].answer.value != "A"


def test_table_units_and_merged_headers():
    assert expand_headers(
        [[("District", 2, 1), ("2025", 1, 2)], [("Actual", 1, 1), ("Revised", 1, 1)]]
    ) == [["District"], ["2025", "Actual"], ["2025", "Revised"]]
    ex = next(tables())
    for field, wrong in [
        ("header", ["2024", "Actual"]),
        ("unit", "crore"),
        ("row", "Other"),
    ]:
        ex = next(tables())
        ex.scripts[0]["A"]["rows"][0] = dict(
            ex.scripts[0]["A"]["rows"][0], **{field: wrong}
        )
        assert evaluate(ex).status == "review"


def test_page_scope():
    t = TASKS["document_qa"]
    p = read(t, [script([])])
    assert decide(t, {"question": "What?"}, p["A"], p["B"], scope=2).status == "review"
    assert decide(t, {"question": "What?"}, p["A"], p["B"], scope=1).status == "abstain"
    span = {"value": "false", "quote": "unsupported"}
    v = read(t, [script([span], span)])
    assert decide(t, {"question": "Where?"}, v["A"], v["B"]).status == "review"


def test_date_order_evidence_is_required():
    t = TASKS["card_dob"]
    dob = dict(field_row("DOB", "04/07/2000"), order="DMY")
    for text, status in (
        (None, "review"),
        ("MM/DD/YYYY", "review"),
        ("DD/MM/YYYY", "accept"),
    ):
        dob["order_text"] = text
        v = read(t, [script([dob], dob)])
        assert decide(t, {}, v["A"], v["B"]).status == status


def test_margin_and_guided_capture():
    for e in financial():
        if e.condition in ("cropped", "blur", "glare"):
            assert evaluate(e, "guided").retake == e.condition
        if e.condition == "conflict":
            assert not evaluate(e, "guided").retake
        if e.condition == "off_box" and e.task == "invoice_payable":
            e.scripts[0]["margin"]["r"][0]["v"] = "₹1.00"
            assert not evaluate(e, "recovery").answer
        if e.layout == "dense":
            break


def test_cell_annotations():
    from patramguard.benchmarks.structures import pubtables_cells, pubtables_xml

    cell = dict(
        row_nums=[0], column_nums=[0, 1], is_column_header=True, pdf_text_content="2025"
    )
    obj = dict(cells=[cell], exclude_for_structure=False, structure_id="demo")
    assert len(pubtables_cells(obj)) == 2
    obj["cells"].append(cell)
    with pytest.raises(ValueError):
        pubtables_cells(obj)
    with pytest.raises(ValueError):
        pubtables_xml(b"<annotation/>")


def test_nonfinancial_prompt_templates_self_validate():
    queries = {
        "form_field": {"field": "Applicant name"},
        "table_cell": {"row": "Kannur", "column": ["2025-26", "Revised"]},
        "marksheet_marks": {"row": "Physics", "column": ["Sem 1", "Marks obtained"]},
        "passage_span": {"question": "What year?"},
        "document_qa": {"question": "What is the current fee?"},
    }
    for name, task in TASKS.items():
        if task.financial:
            assert task.version == "1.1.0"
            continue
        assert task.version == "1.2.0"
        q = queries.get(name, {})
        for stage in ("A", "B"):
            p = task.prompt(q, stage)
            assert "Top-level keys must be EXACTLY: state, complete, capture, rows." in p
            assert "\nSchema example:\n" in p
            example_json = p.split("\nSchema example:\n", 1)[1]
            parsed = task.parse(example_json, stage)
            assert parsed.state == "found" and parsed.complete is True and len(parsed.rows) == 1
