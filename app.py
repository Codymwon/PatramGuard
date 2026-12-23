"""Streamlit Reviewer Experience for PatramGuard (Section 7 of DEVELOPMENT.md)."""

from __future__ import annotations

import argparse
import html
import json
import os
import uuid
from pathlib import Path
from typing import Any

import streamlit as st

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
def _load_patram_reader(config_path: str | None) -> Any:
    from patramguard.readers.patram import PatramConfig, PatramReader

    cfg = json.loads(Path(config_path).read_text(encoding="utf-8")) if (config_path and Path(config_path).exists()) else {}
    revision = os.environ.get("PATRAM_REVISION") or cfg.get("model", {}).get("revision", "")
    return PatramReader(
        PatramConfig(
            model_id=cfg.get("model", {}).get("model_id", "bharatgenai/Patram1.5-7B"),
            revision=revision,
            direct_format=cfg.get("pilot", {}).get("selected_direct_format", "json"),
            rows_format=cfg.get("pilot", {}).get("selected_rows_format", "json"),
        )
    )


def main() -> None:
    args = _parse_cli_args()
    st.set_page_config(page_title="PatramGuard", layout="wide")
    st.title("PatramGuard")
    st.caption("Which amount is actually due? — Verifiable single-page payment draft assistant")

    # Controls bar
    c1, c2, c3 = st.columns([2, 2, 2])
    with c1:
        task: Task = st.selectbox(  # type: ignore[assignment]
            "Document task",
            options=["invoice_payable", "receipt_total"],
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
        uploaded = st.file_uploader("Upload a single-page invoice or receipt (PNG or JPEG)", type=["png", "jpg", "jpeg"])
        if uploaded is not None:
            try:
                selected_image = load_sanitized_image(uploaded.getvalue())
                source_key = f"patram:{image_sha256(selected_image)}:{task}:{policy}"
            except ImageValidationError as exc:
                st.error(f"Unsupported or damaged image: {exc}")
                return
        try:
            reader = _load_patram_reader(args.config)
        except Exception as exc:
            st.error(f"Patram backend unavailable (no automatic fallback to fixtures): {exc}")
            return

    # Clear prior state immediately whenever image, task, policy, or backend changes
    if st.session_state.get("last_source_key") != source_key:
        st.session_state["last_source_key"] = source_key
        st.session_state["last_result"] = None
        st.session_state["retake_parent_id"] = str(uuid.uuid4())

    if selected_image is None:
        st.info("Upload a PNG or JPEG image to inspect verified evidence and routing.")
        return

    if st.button("Verify document", type="primary") or args.reader == "fixture":
        try:
            decs, trace, _, _ = evaluate_policies_for_image(selected_image, task, reader, [policy])
            st.session_state["last_result"] = (decs[policy], trace)
        except KeyError as exc:
            st.warning(str(exc))
            return
        except Exception as exc:
            st.error(f"Verification failed safely (routed to review): {exc}")
            return

    res = st.session_state.get("last_result")
    if res is None:
        return
    dec, trace = res

    left, right = st.columns([1.05, 1.0])
    with left:
        st.subheader("Source document")
        st.image(selected_image, use_container_width=True)

    with right:
        st.subheader(f"Decision ({dec.policy})")
        if dec.status == "accept" and dec.answer is not None:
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
            st.info(f"Next action: {dec.next_action}")
        elif dec.status == "review":
            st.warning(f"**SEND FOR REVIEW** · `{dec.reason_code}`")
            st.markdown("Export disabled (`answer: null`). Inspect competing rows below.")
            st.info(f"Next action: {dec.next_action}")
        else:
            st.error(f"**ABSTAIN** · `{dec.reason_code}`")
            st.markdown("Export disabled (`answer: null`). A calculated remainder cannot substitute for missing print.")
            st.info(f"Next action: {dec.next_action}")
            st.caption(f"Guided retake parent ID (if rescanning capture issue): `{st.session_state.get('retake_parent_id')}`")

        st.markdown("**Verification checks**")
        st.json(dec.to_public_dict()["checks"])

        if dec.evidence:
            st.markdown("**Transcribed financial rows (Pass B)**")
            st.table(
                [
                    {
                        "Row": e.row,
                        "Printed label": e.label or "[unreadable]",
                        "Printed value": e.value_text or "[unreadable]",
                        "Legible": "Yes" if e.legible else "No",
                    }
                    for e in dec.evidence
                ]
            )

        with st.expander("Inspect raw Pass A & Pass B readings (diagnostic)"):
            st.markdown("**Pass A (Direct read)**")
            st.json(trace.direct.model_dump())
            if trace.rows is not None:
                st.markdown("**Pass B (Row transcript)**")
                st.json(trace.rows.model_dump())


if __name__ == "__main__":
    main()
