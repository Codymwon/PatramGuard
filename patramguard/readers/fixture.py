"""Deterministic offline fixture reader (software test only — never real model measurements)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from PIL.Image import Image

from patramguard.contracts import DirectFormat, RowsFormat, Task
from patramguard.readers.image_io import image_sha256


@dataclass(frozen=True)
class FixtureEntry:
    case_id: str
    title: str
    task: Task
    direct_json: dict[str, Any]
    rows_json: dict[str, Any]
    direct_plain: str | None = None
    rows_table: str | None = None
    locate_json: dict[str, Any] | None = None
    crop_json: dict[str, Any] | None = None


def build_default_smoke_fixtures() -> dict[str, FixtureEntry]:
    """T01–T05 synthetic smoke fixtures matching Section 4 of DEVELOPMENT.md."""
    return {
        "T01": FixtureEntry(
            case_id="T01",
            title="T01 · Advance ₹2,000, Balance ₹9,800 (Accept)",
            task="invoice_payable",
            direct_json={
                "state": "found",
                "label": "Balance due",
                "value_text": "₹9,800.00",
                "currency_mark": "₹",
                "role": "balance_due",
            },
            rows_json={
                "summary_cut_off": False,
                "rows": [
                    {"label": "Invoice total", "value_text": "₹11,800.00", "legible": True},
                    {"label": "Advance paid", "value_text": "₹2,000.00", "legible": True},
                    {"label": "Balance due", "value_text": "₹9,800.00", "legible": True},
                ],
            },
        ),
        "T02": FixtureEntry(
            case_id="T02",
            title="T02 · Bold ₹11,800 emphasis, Balance ₹9,800 (Accept)",
            task="invoice_payable",
            direct_json={
                "state": "found",
                "label": "Balance due",
                "value_text": "₹9,800.00",
                "currency_mark": "₹",
                "role": "balance_due",
            },
            rows_json={
                "summary_cut_off": False,
                "rows": [
                    {"label": "Invoice total", "value_text": "₹11,800.00", "legible": True},
                    {"label": "Advance paid", "value_text": "₹2,000.00", "legible": True},
                    {"label": "Balance due", "value_text": "₹9,800.00", "legible": True},
                ],
            },
        ),
        "T03": FixtureEntry(
            case_id="T03",
            title="T03 · Changed advance ₹3,000, Balance ₹8,800 (Accept)",
            task="invoice_payable",
            direct_json={
                "state": "found",
                "label": "Balance due",
                "value_text": "₹8,800.00",
                "currency_mark": "₹",
                "role": "balance_due",
            },
            rows_json={
                "summary_cut_off": False,
                "rows": [
                    {"label": "Invoice total", "value_text": "₹11,800.00", "legible": True},
                    {"label": "Advance paid", "value_text": "₹3,000.00", "legible": True},
                    {"label": "Balance due", "value_text": "₹8,800.00", "legible": True},
                ],
            },
        ),
        "T04": FixtureEntry(
            case_id="T04",
            title="T04 · Printed balance ₹9,300 conflicts with 11,800 − 2,000 (Review)",
            task="invoice_payable",
            direct_json={
                "state": "found",
                "label": "Balance due",
                "value_text": "₹9,300.00",
                "currency_mark": "₹",
                "role": "balance_due",
            },
            rows_json={
                "summary_cut_off": False,
                "rows": [
                    {"label": "Invoice total", "value_text": "₹11,800.00", "legible": True},
                    {"label": "Advance paid", "value_text": "₹2,000.00", "legible": True},
                    {"label": "Balance due", "value_text": "₹9,300.00", "legible": True},
                ],
            },
        ),
        "T05": FixtureEntry(
            case_id="T05",
            title="T05 · Obscured balance with ₹2,000 advance visible (Abstain)",
            task="invoice_payable",
            direct_json={
                "state": "unclear",
                "label": None,
                "value_text": None,
                "currency_mark": None,
                "role": "unknown",
            },
            rows_json={
                "summary_cut_off": False,
                "rows": [
                    {"label": "Invoice total", "value_text": "₹11,800.00", "legible": True},
                    {"label": "Advance paid", "value_text": "₹2,000.00", "legible": True},
                    {"label": "Balance due", "value_text": None, "legible": False},
                ],
            },
        ),
    }


class FixtureReader:
    """Pixel-hash-keyed fixture reader for deterministic offline tests and smoke demos.

    Matches strictly by pixel SHA-256 + task (never accepts metadata or gold labels).
    """

    reader_kind = "fixture"

    def __init__(
        self,
        direct_format: DirectFormat = "json",
        rows_format: RowsFormat = "json",
    ) -> None:
        self.direct_format = direct_format
        self.rows_format = rows_format
        self._by_hash: dict[tuple[str, Task], FixtureEntry] = {}
        self.call_log: list[dict[str, Any]] = []

    def register(self, image: Image, entry: FixtureEntry) -> str:
        digest = image_sha256(image)
        self._by_hash[(digest, entry.task)] = entry
        return digest

    def _lookup(self, image: Image, task: Task) -> FixtureEntry:
        digest = image_sha256(image)
        key = (digest, task)
        if key not in self._by_hash:
            raise KeyError(
                f"No fixture registered for image pixel hash {digest[:12]}... and task={task!r}. "
                "Fixture mode accepts registered synthetic examples only."
            )
        return self._by_hash[key]

    def direct(self, image: Image, task: Task) -> str:
        digest = image_sha256(image)
        self.call_log.append({"pass": "direct", "task": task, "image_sha256": digest})
        entry = self._lookup(image, task)
        if self.direct_format == "plain" and entry.direct_plain is not None:
            return entry.direct_plain
        return json.dumps(entry.direct_json, ensure_ascii=False)

    def rows(self, image: Image, task: Task) -> str:
        digest = image_sha256(image)
        self.call_log.append({"pass": "rows", "task": task, "image_sha256": digest})
        entry = self._lookup(image, task)
        if self.rows_format == "table" and entry.rows_table is not None:
            return entry.rows_table
        return json.dumps(entry.rows_json, ensure_ascii=False)
