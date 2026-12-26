"""Strict versioned data contracts and deterministic output parsers."""

from __future__ import annotations

import json
import re
from typing import Any, Literal, Protocol, runtime_checkable

from PIL.Image import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = "1.0.0"
PARSER_VERSION = "2.0.0"
VERIFIER_VERSION = "2.0.0"

Task = Literal["invoice_payable", "receipt_total"]
Policy = Literal["B0", "B0C", "B1", "B2", "B3", "B4", "B3E", "B3R", "B3ER"]
DecisionStatus = Literal["accept", "review", "abstain"]
DirectState = Literal["found", "missing", "unclear", "ambiguous"]
DirectRole = Literal["balance_due", "total", "sale_total", "unknown"]
AnswerRole = Literal["balance_due", "total", "sale_total"]
CheckStatus = Literal["pass", "fail", "incomplete", "not_applicable"]
DirectFormat = Literal["json", "plain"]
RowsFormat = Literal["json", "table"]

ALLOWED_ROLES_BY_TASK: dict[Task, set[str]] = {
    "invoice_payable": {"balance_due", "total"},
    "receipt_total": {"sale_total"},
}


@runtime_checkable
class Reader(Protocol):
    def direct(self, image: Image, task: Task) -> str: ...
    def rows(self, image: Image, task: Task) -> str: ...


class DirectRead(BaseModel):
    """Normalized output from Pass A (direct target extraction)."""

    model_config = ConfigDict(extra="forbid")

    state: DirectState
    label: str | None = None
    value_text: str | None = None
    currency_mark: str | None = None
    role: DirectRole = "unknown"
    reason: str | None = None
    confidence: float | None = None
    confidence_source: str | None = None
    confidence_scale: str | None = None
    parse_error: str | None = None
    raw_format: str | None = None
    contract_version: str = CONTRACT_VERSION

    @model_validator(mode="after")
    def _validate_state_invariants(self) -> "DirectRead":
        if self.parse_error is not None:
            return self
        if self.state == "found":
            if not self.label or not self.label.strip():
                raise ValueError("DirectRead(state='found') requires non-empty label")
            if not self.value_text or not self.value_text.strip():
                raise ValueError("DirectRead(state='found') requires non-empty value_text")
            if self.role == "unknown":
                raise ValueError("DirectRead(state='found') requires a known role")
        else:
            if self.label is not None or self.value_text is not None or self.currency_mark is not None:
                raise ValueError("Non-found DirectRead must have null label, value_text, currency_mark")
            if self.role != "unknown":
                raise ValueError("Non-found DirectRead must have role='unknown'")
        return self

    def is_task_role_compatible(self, task: Task) -> bool:
        if self.state != "found":
            return True
        return self.role in ALLOWED_ROLES_BY_TASK[task]


class TranscriptRow(BaseModel):
    """One transcribed financial row from Pass B."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = None
    value_text: str | None = None
    legible: bool = True

    @model_validator(mode="after")
    def _validate_legible_value(self) -> "TranscriptRow":
        if self.legible and self.value_text is not None and not isinstance(self.value_text, str):
            raise ValueError("Legible value_text must be a string")
        return self


class RowRead(BaseModel):
    """Normalized output from Pass B (full financial summary transcription)."""

    model_config = ConfigDict(extra="forbid")

    rows: list[TranscriptRow] = Field(default_factory=list)
    summary_cut_off: bool = False
    raw_summary_cut_off: str | bool | None = None
    parse_error: str | None = None
    raw_format: str | None = None
    contract_version: str = CONTRACT_VERSION


class Answer(BaseModel):
    """Validated exportable answer (only present when status == 'accept')."""

    model_config = ConfigDict(extra="forbid")

    amount: str
    currency_mark: str | None = None
    role: AnswerRole
    printed_label: str
    value_text: str


class EvidenceRow(BaseModel):
    """Row reference included in a Decision."""

    model_config = ConfigDict(extra="forbid")

    row: int
    label: str | None = None
    value_text: str | None = None
    legible: bool = True


class Checks(BaseModel):
    """Structured verification check summary."""

    model_config = ConfigDict(extra="forbid")

    amount_match: bool | None = None
    role_match: bool | None = None
    arithmetic: CheckStatus = "not_applicable"
    equation: str | None = None
    secondary_reasons: list[str] = Field(default_factory=list)
    observed: dict[str, Any] = Field(default_factory=dict)


class Decision(BaseModel):
    """Unified decision contract across CLI, evaluator, and Streamlit UI."""

    model_config = ConfigDict(extra="forbid")

    task: Task
    policy: Policy
    status: DecisionStatus
    answer: Answer | None = None
    evidence: list[EvidenceRow] = Field(default_factory=list)
    checks: Checks = Field(default_factory=Checks)
    reason_code: str
    next_action: str
    base_status: DecisionStatus | None = None
    final_status: DecisionStatus | None = None
    policy_id: Policy | None = None
    extra_calls: int = 0
    trace_hash: str | None = None
    contract_version: str = CONTRACT_VERSION

    @model_validator(mode="after")
    def _enforce_null_answer_on_refusal(self) -> "Decision":
        if self.status == "accept":
            if self.answer is None:
                raise ValueError("Decision(status='accept') requires a non-null answer")
            if self.answer.role not in ALLOWED_ROLES_BY_TASK[self.task]:
                raise ValueError(
                    f"Answer role '{self.answer.role}' incompatible with task '{self.task}'"
                )
        else:
            if self.answer is not None:
                raise ValueError(
                    f"Decision(status='{self.status}') must have answer=None"
                )
        if self.final_status is None:
            self.final_status = self.status
        if self.policy_id is None:
            self.policy_id = self.policy
        return self

    def to_publication_dict(self) -> dict[str, Any]:
        """Paper-safe decision. No model strings, amounts or equations, even for approvals."""
        from patramguard.archive import sha256_json

        return {"task": self.task, "policy": self.policy, "status": self.status,
                "reason_code": self.reason_code, "role": self.answer.role if self.answer else None,
                "checks": {"amount_match": self.checks.amount_match, "role_match": self.checks.role_match,
                           "arithmetic": self.checks.arithmetic},
                "decision_sha256": sha256_json(self.to_public_dict())}

    def to_public_dict(self) -> dict[str, Any]:
        """Exact reference API response shape (section 3 of DEVELOPMENT.md)."""
        return {
            "task": self.task,
            "policy": self.policy,
            "status": self.status,
            "answer": self.answer.model_dump() if self.answer else None,
            "evidence": [
                {"row": e.row, "label": e.label, "value_text": e.value_text}
                for e in self.evidence
            ],
            "checks": {
                "amount_match": self.checks.amount_match,
                "role_match": self.checks.role_match,
                "arithmetic": self.checks.arithmetic,
                "equation": self.checks.equation,
            },
            "reason_code": self.reason_code,
            "next_action": self.next_action,
        }


class BBox(BaseModel):
    """Pixel-space bounding box [x1, y1, x2, y2]."""

    model_config = ConfigDict(extra="forbid")

    x1: int
    y1: int
    x2: int
    y2: int

    @model_validator(mode="after")
    def _check_ordering(self) -> "BBox":
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError(f"Invalid box dimensions: {(self.x1, self.y1, self.x2, self.y2)}")
        return self

    @property
    def width(self) -> int:
        return self.x2 - self.x1

    @property
    def height(self) -> int:
        return self.y2 - self.y1

    @property
    def area(self) -> int:
        return self.width * self.height


class EvidenceResult(BaseModel):
    """Typed output from the B3E visual-evidence pipeline."""

    model_config = ConfigDict(extra="forbid")

    task: Task = "invoice_payable"
    trace_hash: str | None = None
    called_stages: list[str] = Field(default_factory=list)
    passed: bool = False
    crop_passed: bool | None = None
    control_stable: bool | None = None
    target_withheld: bool | None = None
    duplicate_detected: bool = False
    reason_code: str = "EVIDENCE_UNLOCALISED"
    candidate_label_box: BBox | None = None
    candidate_value_box: BBox | None = None
    control_box: BBox | None = None
    crop_hash: str | None = None
    control_mask_hash: str | None = None
    target_mask_hash: str | None = None
    crop_read: dict[str, Any] | None = None
    control_read: DirectRead | None = None
    target_read: DirectRead | None = None
    stage_timings_sec: dict[str, float] = Field(default_factory=dict)
    raw_calls: int = 0
    logical_calls: int = 0


class RiskResult(BaseModel):
    """Typed output from the B3R residual risk ranker."""

    model_config = ConfigDict(extra="forbid")

    task: Task = "invoice_payable"
    trace_hash: str | None = None
    available: bool = False
    risk_score: float | None = None
    threshold: float | None = None
    passed: bool = False
    reason_code: str = "RISK_UNAVAILABLE"
    model_hash: str | None = None
    features: dict[str, float | None] = Field(default_factory=dict)


class FrozenPolicy(BaseModel):
    """Immutable specification passed to extend()."""

    model_config = ConfigDict(extra="forbid")

    policy_id: Policy
    task: Task = "invoice_payable"
    policy_hash: str = "dev-unfrozen"
    b3e_enabled: bool = False
    b3r_enabled: bool = False
    risk_threshold: float | None = None
    risk_model_hash: str | None = None
    expected_trace_hash: str | None = None


# ---------------------------------------------------------------------------
# Strict deterministic parsers (JSON, plain-text A, Markdown table B)
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n(.*?)\n\s*```\s*$", re.DOTALL | re.IGNORECASE)

_REFUSAL_MISSING_RE = re.compile(
    r"\b(?:missing|absent|blank|empty|not\s+(?:printed|shown|present|visible|found|provided|available|legible|readable)"
    r"|no\s+(?:payable|balance|total|amount|value)|cannot\s+(?:find|determine|read|be\s+read|verify)"
    r"|unable\s+to\s+(?:read|find|determine)"
    r"|unreadable|illegible|obscured|blurred|masked|redacted|blacked\s*out|black\s+box|covered|blocked|crossed\s*out|cut\s*off|cropped|hidden)\b",
    re.IGNORECASE,
)
_REFUSAL_UNCLEAR_RE = re.compile(
    r"\b(?:unreadable|illegible|not\s+legible|not\s+readable|cannot\s+be\s+read|obscured|blurred|masked|redacted|blacked\s*out|black\s+box|covered|blocked|smudged|faint|cut\s*off|cropped|hidden)\b",
    re.IGNORECASE,
)
_REFUSAL_CONFLICT_RE = re.compile(
    r"\b(?:ambiguous|conflict(?:s|ing)?|contradict(?:s|ory|ion)?|discrepanc(?:y|ies)"
    r"|two\s+(?:different|plausible|conflicting)|multiple\s+(?:totals|balances|amounts|candidates)"
    r"|mismatch(?:es|ed)?|inconsistent)\b",
    re.IGNORECASE,
)
_AMOUNT_LIKE_RE = re.compile(r"(?:[₹$€£]|rs\.?|inr|usd|eur|gbp)?\s*\d[\d,.]*", re.IGNORECASE)
_CAUTIONARY_REASON_RE = re.compile(
    r"\b(?:uncertain|unsure|ambiguous|conflict|contradict|obscured|blur|unclear|illegible|guess|approx|low\s+confidence|multiple)\b",
    re.IGNORECASE,
)


def _strip_single_json_fence(raw: str) -> str:
    m = _FENCE_RE.match(raw)
    return m.group(1).strip() if m else raw.strip()


def _strict_json_loads(raw: str) -> dict[str, Any]:
    """Parse exactly one JSON object; reject duplicate keys, NaN/Infinity, extra prose."""

    def _no_dupes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"Duplicate JSON key: {k!r}")
            out[k] = v
        return out

    def _reject_const(val: str) -> Any:
        raise ValueError(f"Non-standard JSON constant: {val!r}")

    text = _strip_single_json_fence(raw)
    if not text.startswith("{") or not text.endswith("}"):
        raise ValueError("Expected one complete JSON object with no extra prose")
    obj = json.loads(text, object_pairs_hook=_no_dupes, parse_constant=_reject_const)
    if not isinstance(obj, dict):
        raise ValueError("Top-level JSON must be an object")
    return obj


def _extract_native_refusal(raw: str) -> DirectRead | None:
    """Detect an explicit native refusal with NO competing proposed answer."""
    stripped = raw.strip()
    if not stripped:
        return None
    # Do not intercept valid JSON objects or valid pipe lines
    if stripped.startswith("{") or stripped.startswith("```"):
        return None
    # Check if there is a competing pipe-formatted answer line
    pipe_lines = [ln.strip() for ln in stripped.splitlines() if ln.count("|") == 2]
    if pipe_lines:
        return None
    has_conflict = bool(_REFUSAL_CONFLICT_RE.search(stripped))
    has_missing = bool(_REFUSAL_MISSING_RE.search(stripped))
    if not has_conflict and not has_missing:
        return None
    # If a refusal also proposes a concrete numeric answer ("cannot verify, answer is ₹9,800"),
    # treat as ambiguous (routes to review) rather than a clean refusal.
    if re.search(r"\b(?:answer\s+is|payable\s+is|amount\s+is|use|pay)\s+" + _AMOUNT_LIKE_RE.pattern, stripped, re.IGNORECASE):
        return DirectRead(
            state="ambiguous",
            role="unknown",
            reason=stripped[:300],
            raw_format="native_refusal",
        )
    if has_conflict:
        return DirectRead(
            state="ambiguous",
            role="unknown",
            reason=stripped[:300],
            raw_format="native_refusal",
        )
    state: DirectState = "unclear" if _REFUSAL_UNCLEAR_RE.search(stripped) else "missing"
    return DirectRead(
        state=state,
        role="unknown",
        reason=stripped[:300],
        raw_format="native_refusal",
    )


def has_cautionary_reason(reason: str | None) -> bool:
    if not reason:
        return False
    return bool(_CAUTIONARY_REASON_RE.search(reason))


def parse_direct_response(
    raw: str,
    task: Task,
    fmt: DirectFormat = "json",
) -> DirectRead:
    """Parse Pass A output deterministically into a validated DirectRead.

    On malformed/truncated/unrecognized output, returns a DirectRead with
    parse_error set (so verifier routes to TECHNICAL_FAILURE review, NEVER abstention).
    """
    if raw is None or not isinstance(raw, str) or not raw.strip():
        return DirectRead(
            state="unclear",
            role="unknown",
            parse_error="Empty or whitespace-only Pass A output",
            raw_format=fmt,
        )

    # First detect explicit native refusal without a competing answer
    native = _extract_native_refusal(raw)
    if native is not None:
        return native

    if fmt == "json":
        try:
            obj = _strict_json_loads(raw)
            allowed_keys = {
                "state",
                "label",
                "value_text",
                "currency_mark",
                "role",
                "reason",
                "confidence",
                "confidence_source",
                "confidence_scale",
            }
            extra = set(obj.keys()) - allowed_keys
            if extra:
                raise ValueError(f"Unexpected keys in DirectRead JSON: {sorted(extra)}")
            required_keys = {"state", "label", "value_text", "currency_mark", "role"}
            missing_k = required_keys - set(obj.keys())
            if missing_k:
                raise ValueError(f"Missing required keys in DirectRead JSON: {sorted(missing_k)}")
            for text_k in ("label", "value_text", "currency_mark", "reason"):
                if text_k in obj and obj[text_k] is not None and not isinstance(obj[text_k], str):
                    raise ValueError(f"Field '{text_k}' must be string or null")
            dr = DirectRead(**obj, raw_format="json")
            if dr.state == "found" and not dr.is_task_role_compatible(task):
                raise ValueError(f"Role '{dr.role}' incompatible with task '{task}'")
            return dr
        except Exception as exc:
            return DirectRead(
                state="unclear",
                role="unknown",
                parse_error=f"JSON parse/validation error: {exc}",
                raw_format="json",
            )

    if fmt == "plain":
        lines = [ln.strip() for ln in raw.strip().splitlines() if ln.strip()]
        pipe_lines = [ln for ln in lines if ln.count("|") == 2]
        # Mixed refusal + proposed answer -> review (ambiguous)
        has_refusal_text = any(
            _REFUSAL_MISSING_RE.search(ln) or _REFUSAL_CONFLICT_RE.search(ln)
            for ln in lines
            if ln not in pipe_lines
        )
        if pipe_lines and has_refusal_text:
            return DirectRead(
                state="ambiguous",
                role="unknown",
                reason="Mixed refusal and proposed answer in plain Pass A output",
                raw_format="plain",
            )
        if len(pipe_lines) != 1:
            return DirectRead(
                state="unclear",
                role="unknown",
                parse_error=f"Expected 1 pipe-delimited answer line, found {len(pipe_lines)}",
                raw_format="plain",
            )
        parts = [p.strip() for p in pipe_lines[0].split("|")]
        label, value_text, role_raw = parts
        role_norm = role_raw.lower().strip().strip("`'\". ").replace(" ", "_").replace("-", "_")
        if role_norm not in ("balance_due", "total", "sale_total", "unknown"):
            return DirectRead(
                state="unclear",
                role="unknown",
                parse_error=f"Unrecognized plain role: {role_raw!r}",
                raw_format="plain",
            )
        # Extract currency mark conservatively from value_text if present
        curr_m = re.search(r"(₹|€|£|\$|Rs\.?|INR|USD|EUR|GBP)", value_text, re.IGNORECASE)
        curr = curr_m.group(1) if curr_m else None
        try:
            dr = DirectRead(
                state="found",
                label=label,
                value_text=value_text,
                currency_mark=curr,
                role=role_norm,  # type: ignore[arg-type]
                raw_format="plain",
            )
            if not dr.is_task_role_compatible(task):
                raise ValueError(f"Role '{dr.role}' incompatible with task '{task}'")
            return dr
        except Exception as exc:
            return DirectRead(
                state="unclear",
                role="unknown",
                parse_error=f"Plain validation error: {exc}",
                raw_format="plain",
            )

    return DirectRead(
        state="unclear",
        role="unknown",
        parse_error=f"Unsupported Pass A format: {fmt!r}",
        raw_format=fmt,
    )


def _parse_cutoff_flag(raw_val: Any) -> tuple[bool, str | bool]:
    """Map unknown cut-off flag conservatively to True while retaining raw_val."""
    if isinstance(raw_val, bool):
        return raw_val, raw_val
    if isinstance(raw_val, str):
        norm = raw_val.strip().lower().rstrip(".")
        if norm in ("no", "false"):
            return False, raw_val.strip()
        if norm in ("yes", "true"):
            return True, raw_val.strip()
        if norm == "unknown":
            return True, "unknown"
    raise ValueError(f"Invalid summary_cut_off value: {raw_val!r}")


def parse_rows_response(raw: str, fmt: RowsFormat = "json") -> RowRead:
    """Parse Pass B output deterministically into a validated RowRead."""
    if raw is None or not isinstance(raw, str) or not raw.strip():
        return RowRead(
            rows=[],
            summary_cut_off=True,
            parse_error="Empty or whitespace-only Pass B output",
            raw_format=fmt,
        )

    if fmt == "json":
        try:
            obj = _strict_json_loads(raw)
            allowed_keys = {"rows", "summary_cut_off"}
            if set(obj.keys()) != allowed_keys:
                raise ValueError(
                    f"Expected keys {sorted(allowed_keys)}, got {sorted(obj.keys())}"
                )
            if not isinstance(obj["rows"], list):
                raise ValueError("'rows' must be a JSON array")
            if not isinstance(obj["summary_cut_off"], bool):
                raise ValueError("'summary_cut_off' must be a boolean")
            parsed_rows: list[TranscriptRow] = []
            for idx, item in enumerate(obj["rows"]):
                if not isinstance(item, dict):
                    raise ValueError(f"Row {idx} is not an object")
                if set(item.keys()) != {"label", "value_text", "legible"}:
                    raise ValueError(f"Row {idx} has invalid keys: {sorted(item.keys())}")
                if not isinstance(item["legible"], bool):
                    raise ValueError(f"Row {idx} legible must be boolean")
                for k in ("label", "value_text"):
                    if item[k] is not None and not isinstance(item[k], str):
                        raise ValueError(f"Row {idx} field {k} must be string or null")
                parsed_rows.append(TranscriptRow(**item))
            return RowRead(
                rows=parsed_rows,
                summary_cut_off=obj["summary_cut_off"],
                raw_summary_cut_off=obj["summary_cut_off"],
                raw_format="json",
            )
        except Exception as exc:
            return RowRead(
                rows=[],
                summary_cut_off=True,
                parse_error=f"JSON rows parse error: {exc}",
                raw_format="json",
            )

    if fmt == "table":
        try:
            lines = [ln.strip() for ln in raw.strip().splitlines() if ln.strip()]
            cutoff_line = None
            table_lines: list[str] = []
            for ln in lines:
                m_cut = re.match(r"^summary\s+cut\s+off\s*:?\s*(yes|no|unknown)\.?$", ln, re.IGNORECASE)
                if m_cut:
                    cutoff_line = m_cut.group(1)
                elif "|" in ln:
                    table_lines.append(ln)
                else:
                    raise ValueError(f"Unexpected non-table line in table B output: {ln!r}")

            if cutoff_line is None:
                raise ValueError("Missing 'Summary cut off' line in table B output")
            cutoff_bool, raw_cutoff = _parse_cutoff_flag(cutoff_line)

            if len(table_lines) < 2:
                raise ValueError("Markdown table must include header and separator rows")

            def _split_md_row(line: str) -> list[str]:
                inner = line.strip()
                if not (inner.startswith("|") and inner.endswith("|")):
                    raise ValueError(f"Malformed Markdown table row: {line!r}")
                cells = [c.strip() for c in inner[1:-1].split("|")]
                if len(cells) != 3:
                    raise ValueError(f"Expected 3 columns, got {len(cells)} in {line!r}")
                return cells

            header = [c.lower() for c in _split_md_row(table_lines[0])]
            if header != ["label", "value", "legible"]:
                raise ValueError(f"Unexpected table header: {header}")
            sep = _split_md_row(table_lines[1])
            if not all(re.fullmatch(r":?-{3,}:?", c) for c in sep):
                raise ValueError(f"Malformed Markdown separator row: {sep}")

            parsed_rows = []
            for row_ln in table_lines[2:]:
                lbl, val, leg = _split_md_row(row_ln)
                leg_l = leg.lower()
                if leg_l in ("yes", "true"):
                    legible = True
                elif leg_l in ("no", "false"):
                    legible = False
                else:
                    raise ValueError(f"Invalid Legible cell: {leg!r}")

                def _norm_cell(c: str) -> str | None:
                    if c.lower() in ("[unreadable]", "unreadable", "null", ""):
                        return None
                    return c

                lbl_n = _norm_cell(lbl)
                val_n = _norm_cell(val)
                parsed_rows.append(
                    TranscriptRow(label=lbl_n, value_text=val_n, legible=legible)
                )

            return RowRead(
                rows=parsed_rows,
                summary_cut_off=cutoff_bool,
                raw_summary_cut_off=raw_cutoff,
                raw_format="table",
            )
        except Exception as exc:
            return RowRead(
                rows=[],
                summary_cut_off=True,
                parse_error=f"Markdown table rows parse error: {exc}",
                raw_format="table",
            )

    return RowRead(
        rows=[],
        summary_cut_off=True,
        parse_error=f"Unsupported Pass B format: {fmt!r}",
        raw_format=fmt,
    )
