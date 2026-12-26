"""Fictional inputs only. Regression checks for post-freeze verifier behavior."""
import io
import json
from itertools import permutations

from PIL import Image
import pytest

from patramguard.contracts import DirectRead, RowRead
from patramguard.data import screen_sroie_record
from patramguard.money import parse_money
from patramguard.pipeline import run_base_reads, evaluate_policies_for_image
from patramguard.readers import image_io
from patramguard.readers.fixture import FixtureReader, build_default_smoke_fixtures
from patramguard.readers.patram import CallMetrics
from patramguard.roles import classify_label
from patramguard.telemetry import read_issue
from patramguard.verify import decide


def invoice(rows, policy="B3", mark=None, role="total"):
    label, value = rows[-1]
    direct = DirectRead(state="found", label=label, value_text=value, role=role, currency_mark=mark)
    transcript = RowRead(rows=[dict(label=k, value_text=v) for k, v in rows])
    return decide("invoice_payable", direct, transcript, policy)


@pytest.mark.parametrize("policy", ["B0", "B1", "B2", "B3", "B4"])
@pytest.mark.parametrize("mark", ["$", "USD", "garbage", "₹$"])
def test_conflicting_currency_never_exported(policy, mark):
    d = invoice([("Subtotal", "₹100"), ("GST", "₹18"), ("Invoice total", "₹118")], policy, mark)
    assert d.status == "review" and d.answer is None


@pytest.mark.parametrize("policy", ["B3", "B4"])
def test_competing_gross_order_independent(policy):
    for operands in permutations([("Invoice total", "200"), ("Invoice total", "100"), ("Advance paid", "10")]):
        d = invoice([*operands, ("Balance due", "90")], policy, role="balance_due")
        assert d.reason_code == "MULTIPLE_CANDIDATES" and d.answer is None
        assert d.checks.arithmetic != "pass"


@pytest.mark.parametrize("label", ["Amount Due", "Total Due", "Total amount due"])
def test_unadjusted_due_must_reconcile(label):
    breakdown = [("Subtotal", "₹100"), ("GST", "₹18")]
    for policy in ("B3", "B4"):
        d = invoice(breakdown + [(label, "₹95")], policy, role="balance_due")
        assert d.reason_code == "ARITHMETIC_CONFLICT" and d.answer is None
        ok = invoice(breakdown + [(label, "₹118")], policy, mark="INR", role="balance_due")
        assert ok.answer.role == "total" and ok.answer.printed_label == label
        assert ok.checks.arithmetic == "pass"
        assert invoice([(label, "₹118")], policy, role="balance_due").answer is None


def test_specific_charge_and_discount_labels():
    for label in ("Delivery charges", "Shipping charges"):
        assert classify_label(label).role == "shipping"
        assert classify_label("Cash discount").role == "discount"
        d = invoice([("Subtotal", "100"), (label, "5"), ("Cash discount", "10"), ("Total", "95")])
        assert d.checks.arithmetic == "pass" and d.answer.amount == "95.00"


def test_duplicate_components_and_negative_signs():
    assert invoice([("Subtotal", "100"), ("Subtotal", "100"), ("Total", "200")]).answer is None
    assert invoice([("Subtotal", "100"), ("GST", "-10"), ("Total", "110")]).answer is None
    assert invoice([("Invoice total", "100"), ("Advance", "10"), ("Advance", "10"),
                    ("Balance due", "80")], role="balance_due").answer is None
    assert invoice([("Invoice total", "100"), ("Advance paid", "0"), ("Balance due", "100")],
                   role="balance_due").answer.role == "balance_due"
    assert invoice([("Total", "₹100/-")]).answer.amount == "100.00"
    assert parse_money("₹100-").value == -100
    assert parse_money("RM12.30").currency_family == "MYR"
    for value in ["FORM12.30", "12 30", "10₹20", "1"*60, "+₹-10"]:
        assert parse_money(value).ambiguous


def test_no_reference_text_leak_and_extended_screening():
    r = {"entities": {"total": "RM10.00"}, "image": object()}
    assert screen_sroie_record(r) == (True, None)
    assert not screen_sroie_record({**r, "ocr": ["Patient ID"]})[0]
    assert "private" not in screen_sroie_record({**r, "entities": {"total": "private"}})[1]


def test_publication_omits_values_and_evidence():
    d = invoice([("Subtotal", "777.95"), ("Total", "777.95")])
    assert d.answer and d.evidence
    public = d.to_publication_dict()
    assert "777.95" not in json.dumps(public)
    assert "evidence" not in public and "equation" not in public["checks"]
    assert len(public["decision_sha256"]) == 64


def test_multi_frame_and_pixel_limit_before_decode(monkeypatch):
    buf = io.BytesIO()
    img = Image.new("RGB", (8, 8))
    img.save(buf, format="TIFF", save_all=True, append_images=[img])
    with pytest.raises(image_io.ImageValidationError, match="single"):
        image_io.load_sanitized_image(buf.getvalue())
    monkeypatch.setattr(image_io, "MAX_DECODED_PIXELS", 15)
    monkeypatch.setattr(image_io.ImageOps, "exif_transpose", lambda *_: pytest.fail("decoded"))
    with pytest.raises(image_io.ImageValidationError, match="dimensions"):
        image_io.load_sanitized_image(img)


def test_cached_read_is_bound_to_pixels_task_formats_and_parsed_state():
    img = Image.new("RGB", (8, 8))
    reader = FixtureReader(direct_format="json", rows_format="json")
    reader.register(img, build_default_smoke_fixtures()["T01"])
    trace = run_base_reads(img, "invoice_payable", reader)
    for page, task, fmt in [(img, "receipt_total", "json"), (img, "invoice_payable", "table"),
                            (Image.new("RGB", (9, 9)), "invoice_payable", "json")]:
        with pytest.raises(ValueError, match="Cached"):
            evaluate_policies_for_image(page, task, reader, ["B3"], rows_format=fmt, existing_trace=trace)
    trace.direct.value_text = "666"
    with pytest.raises(ValueError, match="Cached"):
        evaluate_policies_for_image(img, "invoice_payable", reader, ["B3"], existing_trace=trace)


def test_truncated_valid_json_is_still_a_failure():
    img = Image.new("RGB", (8, 8))
    reader = FixtureReader(direct_format="json", rows_format="json")
    reader.register(img, build_default_smoke_fixtures()["T01"])
    reader.last_call_metrics = CallMetrics("direct", 0.1, truncated=True)
    decs, trace, *_ = evaluate_policies_for_image(img, "invoice_payable", reader, ["B3"])
    assert decs["B3"].reason_code == "TECHNICAL_FAILURE"
    assert read_issue(trace.rows_raw, trace.rows, trace.token_stats["rows"]) == "truncated"
    assert read_issue("{", trace.rows, {}) == "syntax"
    assert read_issue("{}", trace.rows, {}) == "schema"
    assert read_issue("", trace.rows, {}) == "empty"
    assert read_issue(None, trace.rows, {}) == "runtime"
