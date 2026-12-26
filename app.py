"""Streamlit Reviewer Experience for PatramGuard (Section 7 of DEVELOPMENT.md)."""

from __future__ import annotations

import argparse
import html
import json
from threading import RLock
import uuid
from pathlib import Path
from typing import Any

import streamlit as st

from patramguard.archive import RunArchiver
from patramguard.integrity import reader_config, validate_frozen
from patramguard.photos import retake_eligible
from patramguard.contracts import Policy, Task
from patramguard.pipeline import evaluate_policies_for_image
from patramguard.readers.fixture import FixtureReader, build_default_smoke_fixtures
from patramguard.readers.image_io import ImageValidationError, image_sha256, load_sanitized_image
from patramguard.stress import build_smoke_specs, render_invoice


def _parse_cli_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--reader", default="fixture", choices=["fixture", "patram"])
    parser.add_argument("--config", default=None)
    args, _ = parser.parse_known_args()
    return args


@st.cache_resource
def _load_smoke_bundle() -> tuple[FixtureReader, dict[str, Any]]:
    reader = FixtureReader(direct_format="json", rows_format="json")
    entries = build_default_smoke_fixtures()
    bundle: dict[str, Any] = {}
    for spec in build_smoke_specs():
        img, _ = render_invoice(spec)
        reader.register(img, entries[spec.case_id])
        bundle[spec.case_id] = {
            "title": entries[spec.case_id].title,
            "image": img,
            "spec": spec,
        }
    return reader, bundle


@st.cache_resource
def _load_patram_reader(config):
    from patramguard.readers.patram import PatramReader
    return PatramReader(config)


@st.cache_resource
def _reader_lock():
    # Model metrics and token alignment belong to a single request at a time.
    return RLock()


def _clear_result():
    st.session_state.pop("last_result", None)
    st.session_state.pop("last_source_key", None)
    st.session_state.pop("retake_for", None)


def _pair_view():
    from decimal import Decimal
    from patramguard.challenges import render_role_swap_pair
    pairs = json.loads(Path("data/manifests/roles.json").read_text())["pairs"]
    idx = st.selectbox("Label pair", range(len(pairs)), format_func=lambda i: pairs[i]["pair_id"])
    pair = pairs[idx]
    with RunArchiver(stage="smoke", tag="pair_preview", reader="fixture") as run:
        a, b, record = render_role_swap_pair(
            pair_idx=idx, layout_id=pair["layout_id"], invoice_total=Decimal(pair["invoice_total"]),
            val_middle=Decimal(pair["middle_amount"]), val_bottom=Decimal(pair["bottom_amount"]))
        if (record.page_a_sha256, record.page_b_sha256) != (pair["page_a_sha256"], pair["page_b_sha256"]):
            raise ValueError("Unexpected render")
        run.finalize(metrics={"pair": idx, "pixel_match": True}, note="Read-only synthetic label comparison")
    st.info("Read-only synthetic pair. Compare the labels beside the two amounts. No model was run.")
    for column, page, name in zip(st.columns(2), (a, b), ("A", "B")):
        column.image(page, caption=f"Page {name}", width="stretch")


def _verify(args, task, policy, image, source_key, fixture_reader):
    with _reader_lock(), RunArchiver(stage="smoke", tag="reviewer", reader=args.reader) as run:
        reader = fixture_reader
        if args.reader == "patram":
            data = {}
            if args.config:
                path = Path(args.config)
                data = json.loads(path.read_text())
                run.configure(path, data)
                if data.get("frozen"):
                    validate_frozen(data)
            reader = _load_patram_reader(reader_config(data))
        run.accounting.attach(reader)
        config = getattr(reader, "config", reader)
        decs, trace, _, _ = evaluate_policies_for_image(
            image, task, reader, [policy], direct_format=config.direct_format, rows_format=config.rows_format)
        request = str(uuid.uuid4())
        parent = st.session_state.pop("retake_for", None)
        parent_id = parent[0] if parent and parent[1:] == (task, policy) else None
        run.record_case("reviewer", request, trace, decs)
        run.finalize(metrics={"request_id": request, "retake_parent_id": parent_id,
                              "decision": decs[policy].to_publication_dict()}, note="Reviewer request")
        st.session_state["last_source_key"] = source_key
        st.session_state["last_result"] = (decs[policy], trace, request, parent_id)


def main() -> None:
    args = _parse_cli_args()
    st.set_page_config(page_title="PatramGuard", layout="wide")
    st.title("PatramGuard")
    if st.sidebar.toggle("Research expansion", value=False):
        from patramguard.expansion.reviewer import main as expansion_reviewer
        expansion_reviewer(_reader_lock())
        return
    st.caption("Which amount is actually due? — Verifiable single-page payment draft assistant")

    if st.checkbox("Compare a pair of synthetic invoices"):
        _clear_result()
        try:
            _pair_view()
        except Exception:
            st.error("Could not verify the example images. Check the installed fonts and manifest.")
        return

    # Controls bar
    c1, c2, c3 = st.columns([2, 2, 2])
    with c1:
        task: Task = st.selectbox(  # type: ignore[assignment]
            "Document task",
            options=["invoice_payable"] if args.reader == "fixture" else ["invoice_payable", "receipt_total"],
            format_func=lambda t: "Invoice payable now (invoice_payable)" if t == "invoice_payable" else "Receipt sale total (receipt_total)",
        )
    with c2:
        policy: Policy = st.selectbox("Active policy", options=["B3", "B0", "B1", "B2", "B4"], index=0)  # type: ignore[assignment]
    with c3:
        if args.reader == "fixture":
            st.warning("**Simulated readings · software test only** (`fixture` backend)")
        else:
            st.success("**Live Patram 1.5-7B** (`patram` backend)")

    selected_image = None
    source_key = ""

    if args.reader == "fixture":
        reader, bundle = _load_smoke_bundle()
        chosen_id = st.selectbox(
            "Select synthetic demonstration invoice (arbitrary uploads disabled in fixture mode)",
            options=list(bundle.keys()),
            format_func=lambda k: bundle[k]["title"],
        )
        selected_image = bundle[chosen_id]["image"]
        source_key = f"fixture:{chosen_id}:{task}:{policy}"
    else:
        reader = None
        if st.session_state.get("retake_for"):
            st.info("Upload a clearer photo of the same document. The first decision will be preserved.")
            if st.button("Cancel retake"):
                _clear_result()
                st.rerun()
        uploaded = st.file_uploader("Upload one still invoice or receipt",
                                    type=["png", "jpg", "jpeg", "webp", "tif", "tiff", "bmp"],
                                    key=f"upload_{st.session_state.get('capture_number', 0)}")
        if uploaded is not None:
            try:
                selected_image = load_sanitized_image(uploaded.getvalue())
                source_key = f"patram:{image_sha256(selected_image)}:{task}:{policy}"
            except ImageValidationError:
                _clear_result()
                st.error("Use a supported, single-frame image under 25 MB and 64 megapixels.")
                return

    if st.session_state.get("last_source_key") != source_key:
        st.session_state["last_result"] = None
    if selected_image is None:
        st.info("Upload one page to inspect its financial rows.")
        return

    if st.button("Verify document", type="primary") or (
            args.reader == "fixture" and not st.session_state.get("last_result")):
        st.session_state["last_result"] = None
        try:
            _verify(args, task, policy, selected_image, source_key, reader)
        except Exception:
            _clear_result()
            st.error("Verification could not finish. Send this document for review. Export is disabled.")
            return

    res = st.session_state.get("last_result")
    if res is None:
        return
    dec, trace, request_id, parent_id = res

    left, right = st.columns([1.05, 1.0])
    with left:
        st.subheader("Source document")
        st.image(selected_image, width="stretch")

    with right:
        st.subheader(f"Decision ({dec.policy})")
        if parent_id:
            st.caption(f"Requested retake of {parent_id}. Counts as human follow-up.")
        if dec.policy in ("B0", "B1", "B2"):
            st.warning(f"Comparison only · {dec.status.upper()} · {dec.reason_code}. Draft export disabled.")
        elif dec.status == "accept" and dec.answer is not None:
            st.success(f"**ACCEPT** · `{dec.reason_code}`")
            if task == "invoice_payable":
                st.markdown("**Draft payment entry · ledger check required**")
                st.metric(
                    label=f"Printed payable amount ({html.escape(dec.answer.printed_label)})",
                    value=f"{dec.answer.currency_mark or ''}{dec.answer.amount}",
                )
                st.caption(
                    "Keep the invoice total and any recorded advance separate in your purchase voucher. "
                    "Verify supplier ledger and subsequent payments before authorizing payment."
                )
            else:
                st.metric(
                    label=f"Verified sale total ({html.escape(dec.answer.printed_label)})",
                    value=f"{dec.answer.currency_mark or ''}{dec.answer.amount}",
                )
            st.code(dec.answer.amount, language=None)
            st.download_button("Download approved draft", json.dumps({"task":task,"reader":args.reader,"answer":dec.answer.model_dump(),"draft_only":True}), "approved.json","application/json")
            st.info(f"Next action: {dec.next_action}")
        elif dec.status == "review":
            st.warning(f"**SEND FOR REVIEW** · `{dec.reason_code}`")
            st.markdown("Export disabled (`answer: null`). Inspect competing rows below.")
            st.info(f"Next action: {dec.next_action}")
        else:
            st.error(f"**ABSTAIN** · `{dec.reason_code}`")
            st.markdown("Export disabled (`answer: null`). A calculated remainder cannot substitute for missing print.")
            st.info(f"Next action: {dec.next_action}")

        if (args.reader == "patram" and not parent_id and policy in ("B3", "B4")
                and retake_eligible(dec.status, dec.reason_code) and st.button("Request one clearer photo")):
            st.session_state["retake_for"] = (request_id, task, policy)
            st.session_state["capture_number"] = st.session_state.get("capture_number", 0) + 1
            st.rerun()

        if dec.checks.arithmetic == "not_applicable":
            st.caption("No complete equation was checked.")
        else:
            st.caption(f"Arithmetic check · {dec.checks.arithmetic}")
        st.markdown("**Verification checks**")
        if dec.status=="accept":
            st.json(dec.to_public_dict()["checks"])
        else:
            st.caption("No value can be copied or downloaded. Compare the original labels and the check above.")

        if dec.evidence:
            st.markdown("**Transcribed financial rows (Pass B)**")
            st.table(
                [
                    {
                        "Row": e.row,
                        "Printed label": (e.label or "[unreadable]") if dec.status == "accept" else "Withheld",
                        "Printed value": (e.value_text or "[unreadable]") if dec.status=="accept" else "Withheld",
                        "Legible": "Yes" if e.legible else "No",
                    }
                    for e in dec.evidence
                ]
            )

        if args.reader == "fixture" and dec.status=="accept":
            with st.expander("Inspect raw Pass A & Pass B readings (diagnostic)"):
                st.markdown("**Pass A (Direct read)**")
                st.json(trace.direct.model_dump())
                if trace.rows is not None:
                    st.markdown("**Pass B (Row transcript)**")
                    st.json(trace.rows.model_dump())


if __name__ == "__main__":
    main()
