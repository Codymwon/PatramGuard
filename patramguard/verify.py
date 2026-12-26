"""Pure verification engine implementing policies B0–B4 and extend() for B3E/B3R/B3ER."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from patramguard.contracts import (
    Answer,
    Checks,
    CheckStatus,
    Decision,
    DirectRead,
    EvidenceResult,
    EvidenceRow,
    FrozenPolicy,
    Policy,
    RiskResult,
    RowRead,
    Task,
    has_cautionary_reason,
)
from patramguard.money import (
    ParsedMoney,
    currency_family,
    format_decimal,
    infer_page_convention,
    parse_money,
)
from patramguard.roles import ClassifiedLabel, classify_label, labels_compatible

NEXT_ACTION_ACCEPT_INVOICE = "Copy to draft payment entry for ledger review"
NEXT_ACTION_ACCEPT_RECEIPT = "Record verified sale total"
NEXT_ACTION_REVIEW = "Send to bookkeeper review queue; do not export amount"
NEXT_ACTION_ABSTAIN = "Request a clearer or complete original document; do not calculate missing amount"


class PolicyUnavailableError(RuntimeError):
    """Raised when an unavailable optional policy (e.g. B0C without verified score) is invoked."""


@dataclass
class _AnalyzedRow:
    row_num: int
    raw_label: str | None
    raw_value: str | None
    legible: bool
    classified: ClassifiedLabel
    parsed: ParsedMoney | None


def _evidence_from_rows(rows: RowRead | None) -> list[EvidenceRow]:
    if rows is None:
        return []
    return [
        EvidenceRow(
            row=i + 1,
            label=r.label,
            value_text=r.value_text,
            legible=r.legible,
        )
        for i, r in enumerate(rows.rows)
    ]


def _next_action_for(task: Task, status: str) -> str:
    if status == "accept":
        return NEXT_ACTION_ACCEPT_INVOICE if task == "invoice_payable" else NEXT_ACTION_ACCEPT_RECEIPT
    if status == "abstain":
        return NEXT_ACTION_ABSTAIN
    return NEXT_ACTION_REVIEW


def _decide_b0(task: Task, direct: DirectRead, policy: Policy = "B0") -> Decision:
    if direct.parse_error is not None:
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=[],
            checks=Checks(observed={"direct_parse_error": direct.parse_error}),
            reason_code="TECHNICAL_FAILURE",
            next_action=NEXT_ACTION_REVIEW,
        )
    if direct.state == "missing":
        return Decision(
            task=task,
            policy=policy,
            status="abstain",
            answer=None,
            evidence=[],
            checks=Checks(observed={"direct_reason": direct.reason}),
            reason_code="MISSING_TARGET",
            next_action=NEXT_ACTION_ABSTAIN,
        )
    if direct.state == "unclear":
        return Decision(
            task=task,
            policy=policy,
            status="abstain",
            answer=None,
            evidence=[],
            checks=Checks(observed={"direct_reason": direct.reason}),
            reason_code="UNREADABLE_TARGET",
            next_action=NEXT_ACTION_ABSTAIN,
        )
    if direct.state == "ambiguous":
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=[],
            checks=Checks(observed={"direct_reason": direct.reason}),
            reason_code="MULTIPLE_CANDIDATES",
            next_action=NEXT_ACTION_REVIEW,
        )
    # state == "found"
    if not direct.is_task_role_compatible(task):
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=[],
            checks=Checks(role_match=False),
            reason_code="ROLE_CONFLICT",
            next_action=NEXT_ACTION_REVIEW,
        )
    parsed = parse_money(direct.value_text)
    explicit = currency_family(direct.currency_mark) if direct.currency_mark else None
    bad_currency = bool(direct.currency_mark and
                        (not explicit or parsed.currency_family not in (None, explicit)))
    if bad_currency or parsed.ambiguous or parsed.value is None or parsed.magnitude is None:
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=[],
            checks=Checks(observed={"money_error": parsed.ambiguity_reason}),
            reason_code="AMBIGUOUS_FORMAT",
            next_action=NEXT_ACTION_REVIEW,
        )
    if parsed.value < Decimal("0"):
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=[],
            checks=Checks(observed={"negative_value": str(parsed.value)}),
            reason_code="NEGATIVE_OR_REFUND",
            next_action=NEXT_ACTION_REVIEW,
        )
    return Decision(
        task=task,
        policy=policy,
        status="accept",
        answer=Answer(
            amount=format_decimal(parsed.magnitude),
            currency_mark=direct.currency_mark or parsed.currency_mark,
            role=direct.role,  # type: ignore[arg-type]
            printed_label=direct.label or "",
            value_text=direct.value_text or "",
        ),
        evidence=[],
        checks=Checks(observed={"direct_reason": direct.reason}),
        reason_code="DIRECT_FOUND",
        next_action=_next_action_for(task, "accept"),
    )


def _decide_b0c(
    task: Task,
    direct: DirectRead,
    *,
    b0c_available: bool,
    b0c_cutoff: float = 0.90,
) -> Decision:
    if not b0c_available:
        raise PolicyUnavailableError(
            "B0C unavailable: pinned Patram adapter does not expose a verified direct per-value confidence score"
        )
    base = _decide_b0(task, direct, policy="B0C")
    if base.status != "accept":
        return base
    if has_cautionary_reason(direct.reason):
        return Decision(
            task=task,
            policy="B0C",
            status="review",
            answer=None,
            evidence=[],
            checks=Checks(observed={"direct_reason": direct.reason, "confidence": direct.confidence}),
            reason_code="CAUTIONARY_REASON",
            next_action=NEXT_ACTION_REVIEW,
        )
    conf = direct.confidence
    if conf is None or not isinstance(conf, (int, float)) or not (0.0 <= float(conf) <= 1.0):
        return Decision(
            task=task,
            policy="B0C",
            status="review",
            answer=None,
            evidence=[],
            checks=Checks(observed={"confidence": conf, "cutoff": b0c_cutoff}),
            reason_code="MISSING_CONFIDENCE",
            next_action=NEXT_ACTION_REVIEW,
        )
    if float(conf) < b0c_cutoff:
        return Decision(
            task=task,
            policy="B0C",
            status="review",
            answer=None,
            evidence=[],
            checks=Checks(observed={"confidence": float(conf), "cutoff": b0c_cutoff}),
            reason_code="LOW_CONFIDENCE",
            next_action=NEXT_ACTION_REVIEW,
        )
    return base.model_copy(
        update={
            "reason_code": "VERIFIED_DIRECT_CONFIDENCE",
            "checks": Checks(
                observed={
                    "confidence": float(conf),
                    "confidence_source": direct.confidence_source,
                    "confidence_scale": direct.confidence_scale,
                    "cutoff": b0c_cutoff,
                }
            ),
        }
    )


def _analyze_rows(
    direct: DirectRead,
    rows: RowRead,
) -> tuple[list[_AnalyzedRow], ParsedMoney | None, bool, list[str], list[str]]:
    """Analyze all rows in Pass B and direct read under consistent page conventions."""
    raw_values: list[str | None] = [r.value_text for r in rows.rows if r.legible and r.value_text]
    if direct.state == "found" and direct.value_text:
        raw_values.append(direct.value_text)
    page_conv, conv_conflict = infer_page_convention(raw_values)

    analyzed: list[_AnalyzedRow] = []
    relevant_parsed: list[ParsedMoney] = []
    format_issues: list[str] = []
    if conv_conflict:
        format_issues.append("Conflicting decimal separator conventions on page")

    for i, r in enumerate(rows.rows):
        cl = classify_label(r.label)
        if cl.is_prompt_injection:
            continue
        parsed: ParsedMoney | None = None
        if r.legible and r.value_text is not None and cl.role not in ("other", "future_deposit_request"):
            parsed = parse_money(r.value_text, page_convention=page_conv)
            if parsed.ambiguous:
                format_issues.append(parsed.ambiguity_reason or f"Ambiguous money in row {i+1}")
            else:
                relevant_parsed.append(parsed)
        analyzed.append(
            _AnalyzedRow(
                row_num=i + 1,
                raw_label=r.label,
                raw_value=r.value_text,
                legible=r.legible,
                classified=cl,
                parsed=parsed,
            )
        )

    direct_parsed: ParsedMoney | None = None
    if direct.state == "found" and direct.value_text:
        direct_parsed = parse_money(direct.value_text, page_convention=page_conv)
        if direct_parsed.ambiguous:
            format_issues.append(direct_parsed.ambiguity_reason or "Ambiguous Pass A amount")
        else:
            relevant_parsed.append(direct_parsed)

    families = {p.currency_family for p in relevant_parsed if p.currency_family}
    if direct.currency_mark:
        family = currency_family(direct.currency_mark)
        if family is None:
            format_issues.append("Unknown Pass A currency mark")
        else:
            families.add(family)
    curr_fams = sorted(families)
    if len(curr_fams) > 1:
        format_issues.append(f"Incompatible currencies on page: {curr_fams}")

    return analyzed, direct_parsed, bool(format_issues), format_issues, curr_fams


def _evaluate_equations(
    task: Task,
    analyzed: list[_AnalyzedRow],
    requires_balance: bool,
    target_row: _AnalyzedRow | None,
) -> tuple[CheckStatus, str | None, dict[str, Any]]:
    """Evaluate all applicable visible financial equations in exact Decimal arithmetic."""
    obs: dict[str, Any] = {}

    # A duplicated operand cannot be silently counted twice. Payment and
    # discount magnitudes are deductions even when already printed negative.
    seen_operands: set[tuple[str, str]] = set()
    for row in analyzed:
        role = row.classified.role
        if role in ("other", "future_deposit_request", "ambiguous_adjustment"):
            continue
        if row.parsed and row.parsed.is_explicitly_negative and role not in (
            "discount", "payment", "advance", "credit", "rounding",
        ):
            return "incomplete", None, {"unsupported_negative_operand": role}
        if role in ("invoice_total", "balance_due"):
            continue
        key = (role, row.classified.normalized if role in ("tax_component", "shipping") else "")
        if key in seen_operands:
            return "incomplete", None, {"duplicate_operand": role}
        seen_operands.add(key)

    if task == "receipt_total":
        cash_rows = [r for r in analyzed if r.classified.role == "cash_tendered"]
        change_rows = [r for r in analyzed if r.classified.role == "change"]
        card_rows = [r for r in analyzed if r.classified.role == "card_payment"]
        if not cash_rows or not change_rows or card_rows:
            return "not_applicable", None, obs
        if len(cash_rows) > 1 or len(change_rows) > 1:
            return "not_applicable", None, obs
        c_row, ch_row = cash_rows[0], change_rows[0]
        if target_row is None or target_row.parsed is None or target_row.parsed.magnitude is None:
            return "incomplete", None, obs
        if not c_row.legible or c_row.parsed is None or c_row.parsed.magnitude is None:
            return "incomplete", None, obs
        if not ch_row.legible or ch_row.parsed is None or ch_row.parsed.magnitude is None:
            return "incomplete", None, obs
        cash_v = c_row.parsed.magnitude
        change_v = ch_row.parsed.magnitude
        total_v = target_row.parsed.magnitude
        eq = f"{format_decimal(cash_v)} - {format_decimal(change_v)} = {format_decimal(total_v)}"
        if cash_v - change_v == total_v:
            return "pass", eq, obs
        obs["receipt_expected"] = format_decimal(cash_v - change_v)
        return "fail", eq, obs

    # Invoice equations
    # 1) Equation A: subtotal - discount + shipping + tax + signed_rounding = invoice_total
    inv_totals = [r for r in analyzed if r.classified.role == "invoice_total"]
    subtotals = [r for r in analyzed if r.classified.role == "subtotal"]
    discounts = [r for r in analyzed if r.classified.role == "discount"]
    shippings = [r for r in analyzed if r.classified.role == "shipping"]
    tax_totals = [r for r in analyzed if r.classified.role == "tax_total"]
    tax_comps = [r for r in analyzed if r.classified.role == "tax_component"]
    roundings = [r for r in analyzed if r.classified.role == "rounding"]

    if not requires_balance and not inv_totals and target_row is not None:
        # Unadjusted “Amount Due” can be the printed gross result. A bare
        # residual balance, without its gross or adjustment, is unresolved.
        if "balance" in target_row.classified.normalized:
            return "incomplete", None, {"unresolved_balance": True}
        inv_totals = [target_row]
        if not subtotals:
            return "incomplete", None, {"unresolved_due": True}
    if any(not r.legible or not r.parsed for r in inv_totals):
        return "incomplete", None, {"unreadable_gross": True}

    eq_a_status: CheckStatus = "not_applicable"
    eq_a_str: str | None = None

    has_breakdown = bool(subtotals or discounts or shippings or tax_totals or tax_comps or roundings)
    if has_breakdown and inv_totals:
        legible_inv = [r for r in inv_totals if r.legible and r.parsed and r.parsed.magnitude is not None]
        if not legible_inv:
            eq_a_status = "incomplete"
        elif not subtotals:
            # e.g. Tax-inclusive single total with included GST note and no separate taxable/subtotal line
            if any(r.classified.is_tax_inclusive for r in inv_totals + tax_totals + tax_comps):
                eq_a_status = "not_applicable"
            elif any(not r.legible for r in discounts + shippings + tax_totals + tax_comps + roundings):
                eq_a_status = "incomplete"
            else:
                eq_a_status = "not_applicable"
        else:
            all_comp_rows = subtotals + discounts + shippings + tax_totals + tax_comps + roundings
            if any(not r.legible or r.parsed is None or r.parsed.magnitude is None for r in all_comp_rows):
                eq_a_status = "incomplete"
            else:
                # Choose primary invoice_total (if multiple identical, use value; conflict handled in Rule 2)
                inv_val = legible_inv[-1].parsed.magnitude  # type: ignore[union-attr]
                sub_val = sum((r.parsed.magnitude for r in subtotals), Decimal("0"))  # type: ignore[union-attr]
                disc_val = sum((r.parsed.magnitude for r in discounts), Decimal("0"))  # type: ignore[union-attr]
                ship_val = sum((r.parsed.magnitude for r in shippings), Decimal("0"))  # type: ignore[union-attr]

                # Tax deduplication (T09): CGST+SGST vs combined GST
                comp_tax_sum = sum((r.parsed.magnitude for r in tax_comps), Decimal("0"))  # type: ignore[union-attr]
                comb_tax_sum = sum((r.parsed.magnitude for r in tax_totals), Decimal("0"))  # type: ignore[union-attr]
                tax_conflict = False
                if tax_comps and tax_totals:
                    if comp_tax_sum == comb_tax_sum:
                        tax_val = comb_tax_sum
                    else:
                        tax_val = comb_tax_sum
                        tax_conflict = True
                elif tax_comps:
                    tax_val = comp_tax_sum
                else:
                    tax_val = comb_tax_sum

                # Tax-inclusive handling (T22): if subtotal itself says tax-inclusive, do not add tax again
                subtotal_is_inclusive = any(r.classified.is_tax_inclusive for r in subtotals)
                effective_tax = Decimal("0") if subtotal_is_inclusive else tax_val

                # Signed rounding (T21)
                round_val = Decimal("0")
                for rr in roundings:
                    p = rr.parsed
                    assert p is not None and p.magnitude is not None
                    if p.is_explicitly_negative or rr.classified.is_deduction_label:
                        round_val -= p.magnitude
                    else:
                        round_val += p.magnitude

                expected_inv = sub_val - disc_val + ship_val + effective_tax + round_val
                terms = [format_decimal(sub_val)]
                if disc_val:
                    terms.append(f"- {format_decimal(disc_val)}")
                if ship_val:
                    terms.append(f"+ {format_decimal(ship_val)}")
                if effective_tax:
                    terms.append(f"+ {format_decimal(effective_tax)}")
                if round_val > 0:
                    terms.append(f"+ {format_decimal(round_val)}")
                elif round_val < 0:
                    terms.append(f"- {format_decimal(-round_val)}")
                eq_a_str = f"{' '.join(terms)} = {format_decimal(inv_val)}"
                obs["eq_a_expected"] = format_decimal(expected_inv)
                obs["eq_a_printed"] = format_decimal(inv_val)
                obs["eq_a_operands"] = len(all_comp_rows)

                if tax_conflict:
                    eq_a_status = "fail"
                    obs["tax_component_mismatch"] = (
                        f"components={format_decimal(comp_tax_sum)} != combined={format_decimal(comb_tax_sum)}"
                    )
                elif expected_inv == inv_val:
                    eq_a_status = "pass"
                else:
                    eq_a_status = "fail"

    # 2) Equation B: invoice_total + previous_balance - payments - credits = balance_due
    eq_b_status: CheckStatus = "not_applicable"
    eq_b_str: str | None = None

    if requires_balance:
        advances = [r for r in analyzed if r.classified.role == "advance"]
        payments = [r for r in analyzed if r.classified.role == "payment"]
        credits = [r for r in analyzed if r.classified.role == "credit"]
        prev_bals = [r for r in analyzed if r.classified.role == "previous_balance"]
        balances = [r for r in analyzed if r.classified.role == "balance_due"]

        legible_bals = [r for r in balances if r.legible and r.parsed and r.parsed.magnitude is not None]
        legible_invs = [r for r in inv_totals if r.legible and r.parsed and r.parsed.magnitude is not None]
        adj_rows = advances + payments + credits + prev_bals

        if not legible_bals:
            # Absent result CANNOT create an arithmetic conflict!
            eq_b_status = "incomplete"
        elif not legible_invs or not adj_rows or any(not r.legible or r.parsed is None or r.parsed.magnitude is None for r in adj_rows):
            eq_b_status = "incomplete"
        else:
            inv_val = legible_invs[-1].parsed.magnitude  # type: ignore[union-attr]
            bal_val = legible_bals[-1].parsed.magnitude  # type: ignore[union-attr]
            prev_val = sum((r.parsed.magnitude for r in prev_bals), Decimal("0"))  # type: ignore[union-attr]
            cred_val = sum((r.parsed.magnitude for r in credits), Decimal("0"))  # type: ignore[union-attr]
            adv_val = sum((r.parsed.magnitude for r in advances), Decimal("0"))  # type: ignore[union-attr]
            pay_val = sum((r.parsed.magnitude for r in payments), Decimal("0"))  # type: ignore[union-attr]

            # Avoid double-subtracting advance if payments explicitly states it includes advance
            if advances and payments and any(r.classified.mentions_includes_advance for r in payments):
                deduct_pay_adv = pay_val
                obs["advance_included_in_payments"] = True
            else:
                deduct_pay_adv = adv_val + pay_val

            expected_bal = inv_val + prev_val - deduct_pay_adv - cred_val
            terms_b = [format_decimal(inv_val)]
            if prev_val:
                terms_b.append(f"+ {format_decimal(prev_val)}")
            if deduct_pay_adv:
                terms_b.append(f"- {format_decimal(deduct_pay_adv)}")
            if cred_val:
                terms_b.append(f"- {format_decimal(cred_val)}")
            eq_b_str = f"{' '.join(terms_b)} = {format_decimal(bal_val)}"
            obs["eq_b_expected"] = format_decimal(expected_bal)
            obs["eq_b_printed"] = format_decimal(bal_val)
            obs["eq_b_operands"] = 1 + len(adj_rows)

            if expected_bal == bal_val:
                eq_b_status = "pass"
            else:
                eq_b_status = "fail"

    # Combine Eq A and Eq B status
    if eq_b_status == "fail":
        return "fail", eq_b_str, obs
    if eq_a_status == "fail":
        return "fail", eq_a_str, obs
    if requires_balance:
        if eq_b_status == "incomplete" or eq_a_status == "incomplete":
            return "incomplete", eq_b_str or eq_a_str, obs
        if eq_b_status == "pass":
            return "pass", eq_b_str, obs
        return eq_a_status, eq_a_str, obs
    return eq_a_status, eq_a_str, obs


def _credible_b_targets(
    task: Task,
    analyzed: list[_AnalyzedRow],
    requires_balance: bool,
) -> tuple[list[_AnalyzedRow], list[_AnalyzedRow]]:
    """Return (legible_target_rows, unreadable_target_rows) for the requested task."""
    if task == "receipt_total":
        cands = [r for r in analyzed if r.classified.role == "invoice_total"]
        if not cands:
            cands = [r for r in analyzed if r.classified.role == "balance_due"]
    elif requires_balance:
        cands = [r for r in analyzed if r.classified.role == "balance_due"]
    else:
        cands = [r for r in analyzed if r.classified.role in ("balance_due", "invoice_total")]

    legible = [r for r in cands if r.legible and r.parsed is not None and r.parsed.magnitude is not None]
    unreadable = [r for r in cands if not r.legible or r.raw_value is None]
    return legible, unreadable


def _direct_is_credible_target(
    task: Task,
    direct: DirectRead,
    direct_parsed: ParsedMoney | None,
    requires_balance: bool,
) -> tuple[bool, bool]:
    """Return (is_credible_for_task, is_gross_only_when_balance_required)."""
    if direct.state != "found" or direct_parsed is None or direct_parsed.magnitude is None:
        return False, False
    if not direct.is_task_role_compatible(task):
        return False, False
    label_cl = classify_label(direct.label)
    if task == "invoice_payable":
        if requires_balance:
            # When an adjustment requires a balance, invoice_total or subtotal is NEVER a credible net target
            if direct.role != "balance_due" or label_cl.role in ("invoice_total", "subtotal"):
                return False, True
            return True, False
        else:
            if label_cl.role == "subtotal":
                return False, False
            return True, False
    # receipt_total
    if label_cl.role in ("cash_tendered", "change", "card_payment", "subtotal"):
        return False, False
    return True, False


def _decide_b1(task: Task, direct: DirectRead, rows: RowRead | None) -> Decision:
    b0 = _decide_b0(task, direct, policy="B1")
    if b0.status != "accept":
        return b0
    if rows is None or rows.parse_error is not None:
        return Decision(
            task=task,
            policy="B1",
            status="review",
            answer=None,
            evidence=_evidence_from_rows(rows),
            checks=Checks(observed={"rows_parse_error": rows.parse_error if rows else "rows is None"}),
            reason_code="TECHNICAL_FAILURE",
            next_action=NEXT_ACTION_REVIEW,
        )
    analyzed, direct_parsed, _, _, _ = _analyze_rows(direct, rows)
    if not direct_parsed or direct_parsed.magnitude is None:
        return b0.model_copy(update={"status": "review", "answer": None,
                                     "reason_code": "AMBIGUOUS_FORMAT", "next_action": NEXT_ACTION_REVIEW})
    legible_amounts = {
        r.parsed.magnitude
        for r in analyzed
        if r.legible and r.parsed is not None and r.parsed.magnitude is not None
    }
    if direct_parsed.magnitude in legible_amounts:
        return b0.model_copy(
            update={
                "evidence": _evidence_from_rows(rows),
                "checks": Checks(amount_match=True),
                "reason_code": "AMOUNT_AGREEMENT",
            }
        )
    return Decision(
        task=task,
        policy="B1",
        status="review",
        answer=None,
        evidence=_evidence_from_rows(rows),
        checks=Checks(amount_match=False),
        reason_code="READ_DISAGREEMENT",
        next_action=NEXT_ACTION_REVIEW,
    )


def _decide_b2(task: Task, direct: DirectRead, rows: RowRead | None) -> Decision:
    b0 = _decide_b0(task, direct, policy="B2")
    if b0.status != "accept":
        return b0
    if rows is None or rows.parse_error is not None:
        return Decision(
            task=task,
            policy="B2",
            status="review",
            answer=None,
            evidence=_evidence_from_rows(rows),
            checks=Checks(observed={"rows_parse_error": rows.parse_error if rows else "rows is None"}),
            reason_code="TECHNICAL_FAILURE",
            next_action=NEXT_ACTION_REVIEW,
        )
    analyzed, direct_parsed, has_fmt_err, fmt_issues, _ = _analyze_rows(direct, rows)
    evidence = _evidence_from_rows(rows)
    if has_fmt_err:
        return Decision(
            task=task,
            policy="B2",
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(observed={"format_issues": fmt_issues}),
            reason_code="AMBIGUOUS_FORMAT",
            next_action=NEXT_ACTION_REVIEW,
        )
    has_explicit_balance_row = task == "invoice_payable" and any(
        r.classified.role == "balance_due" for r in analyzed
    )
    has_obscured_balance_row = task == "invoice_payable" and any(
        r.classified.role == "balance_due" and (not r.legible or r.raw_value is None)
        for r in analyzed
    )
    requires_balance = task == "invoice_payable" and (
        any(
            r.classified.role in ("advance", "payment", "credit", "previous_balance")
            for r in analyzed
        )
        or has_obscured_balance_row
    )
    # Also if both an invoice_total AND an explicit legible balance_due appear with different values
    # (e.g., an off-box advance note was missed by Pass B), never treat gross invoice_total as a
    # competing net payable target — let balance_due represent the net payable claim while flagging
    # incomplete adjustment evidence if needed!
    if task == "invoice_payable" and has_explicit_balance_row and not requires_balance:
        inv_vals = {
            r.parsed.magnitude
            for r in analyzed
            if r.classified.role == "invoice_total" and r.legible and r.parsed and r.parsed.magnitude is not None
        }
        bal_vals = {
            r.parsed.magnitude
            for r in analyzed
            if r.classified.role == "balance_due" and r.legible and r.parsed and r.parsed.magnitude is not None
        }
        if inv_vals and bal_vals and inv_vals != bal_vals:
            requires_balance = True
    legible_b, _ = _credible_b_targets(task, analyzed, requires_balance)
    distinct_b_vals = {r.parsed.magnitude for r in legible_b if r.parsed and r.parsed.magnitude is not None}
    if len(distinct_b_vals) > 1:
        return Decision(
            task=task,
            policy="B2",
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(observed={"competing_values": sorted(str(v) for v in distinct_b_vals)}),
            reason_code="MULTIPLE_CANDIDATES",
            next_action=NEXT_ACTION_REVIEW,
        )
    direct_ok, _ = _direct_is_credible_target(task, direct, direct_parsed, requires_balance)
    if not direct_ok:
        return Decision(
            task=task,
            policy="B2",
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(role_match=False),
            reason_code="ROLE_CONFLICT",
            next_action=NEXT_ACTION_REVIEW,
        )
    if not legible_b:
        return Decision(
            task=task,
            policy="B2",
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(amount_match=False),
            reason_code="READ_DISAGREEMENT",
            next_action=NEXT_ACTION_REVIEW,
        )
    assert direct_parsed is not None and direct_parsed.magnitude is not None
    # Match label/role and amount
    matched_label = [r for r in legible_b if labels_compatible(direct.label, r.raw_label)]
    if not matched_label:
        return Decision(
            task=task,
            policy="B2",
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(role_match=False),
            reason_code="ROLE_CONFLICT",
            next_action=NEXT_ACTION_REVIEW,
        )
    if any(r.parsed and r.parsed.magnitude == direct_parsed.magnitude for r in matched_label):
        return b0.model_copy(
            update={
                "evidence": evidence,
                "checks": Checks(amount_match=True, role_match=True),
                "reason_code": "FIELD_AGREEMENT",
            }
        )
    return Decision(
        task=task,
        policy="B2",
        status="review",
        answer=None,
        evidence=evidence,
        checks=Checks(amount_match=False, role_match=True),
        reason_code="READ_DISAGREEMENT",
        next_action=NEXT_ACTION_REVIEW,
    )


def _decide_b3(task: Task, direct: DirectRead, rows: RowRead | None, policy: Policy = "B3") -> Decision:
    """Exact 10-step routing precedence table (Section 4 of DEVELOPMENT.md)."""
    evidence = _evidence_from_rows(rows)

    # Order 1: Required read fails or remains invalid after runtime retry -> review TECHNICAL_FAILURE
    if direct.parse_error is not None or rows is None or rows.parse_error is not None:
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(
                observed={
                    "direct_parse_error": direct.parse_error,
                    "rows_parse_error": rows.parse_error if rows else "rows is None",
                }
            ),
            reason_code="TECHNICAL_FAILURE",
            next_action=NEXT_ACTION_REVIEW,
        )

    analyzed, direct_parsed, has_fmt_err, fmt_issues, curr_fams = _analyze_rows(direct, rows)

    has_explicit_balance_row = task == "invoice_payable" and any(
        r.classified.role == "balance_due" for r in analyzed
    )
    has_obscured_balance_row = task == "invoice_payable" and any(
        r.classified.role == "balance_due" and (not r.legible or r.raw_value is None)
        for r in analyzed
    )
    requires_balance = task == "invoice_payable" and (
        any(
            r.classified.role in ("advance", "payment", "credit", "previous_balance")
            for r in analyzed
        )
        or has_obscured_balance_row
    )
    # Also if both an invoice_total AND an explicit legible balance_due appear with different values
    # (e.g., an off-box advance note was missed by Pass B), never treat gross invoice_total as a
    # competing net payable target — let balance_due represent the net payable claim while flagging
    # incomplete adjustment evidence if needed!
    if task == "invoice_payable" and has_explicit_balance_row and not requires_balance:
        inv_vals = {
            r.parsed.magnitude
            for r in analyzed
            if r.classified.role == "invoice_total" and r.legible and r.parsed and r.parsed.magnitude is not None
        }
        bal_vals = {
            r.parsed.magnitude
            for r in analyzed
            if r.classified.role == "balance_due" and r.legible and r.parsed and r.parsed.magnitude is not None
        }
        if inv_vals and bal_vals and inv_vals != bal_vals:
            requires_balance = True
    has_ambig_adj = any(r.classified.role == "ambiguous_adjustment" for r in analyzed)
    legible_b, unreadable_b = _credible_b_targets(task, analyzed, requires_balance)
    direct_credible, direct_gross_only = _direct_is_credible_target(
        task, direct, direct_parsed, requires_balance
    )

    # A competing gross result remains unsafe even with one agreed net.
    # Never pick the last readable operand to make an equation pass.
    for role in ("invoice_total", "balance_due"):
        values = {r.parsed.value for r in analyzed if r.classified.role == role
                  and r.parsed and r.parsed.value is not None}
        if len(values) > 1:
            return Decision(task=task, policy=policy, status="review", answer=None,
                            evidence=evidence, checks=Checks(arithmetic="incomplete",
                            observed={"competing_role": role, "competing_values": sorted(map(str, values))}),
                            reason_code="MULTIPLE_CANDIDATES", next_action=NEXT_ACTION_REVIEW)

    # Compute equation status early so observed checks are ALWAYS preserved
    primary_b_target = legible_b[-1] if legible_b else None
    arith_status, equation_str, eq_obs = _evaluate_equations(
        task, analyzed, requires_balance, primary_b_target
    )

    distinct_b_vals = {
        r.parsed.magnitude for r in legible_b if r.parsed is not None and r.parsed.magnitude is not None
    }
    negative_target = any(
        r.parsed is not None and r.parsed.value is not None and r.parsed.value < Decimal("0")
        for r in legible_b
    ) or (
        direct_parsed is not None
        and direct_parsed.value is not None
        and direct_parsed.value < Decimal("0")
    )

    observed: dict[str, Any] = {
        "requires_balance": requires_balance,
        "summary_cut_off": rows.summary_cut_off,
        "raw_summary_cut_off": rows.raw_summary_cut_off,
        "currency_families": curr_fams,
        "b_target_count": len(legible_b),
        "b_unreadable_target_count": len(unreadable_b),
        **eq_obs,
    }
    if direct.reason:
        observed["direct_reason"] = direct.reason

    # Order 2: Multiple plausible targets, explicit ambiguity, unclear adjustment meaning,
    # incompatible currencies, unresolved number format, or out-of-scope negative balance
    if direct.state == "ambiguous" or len(distinct_b_vals) > 1:
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(
                arithmetic=arith_status,
                equation=equation_str,
                observed={
                    **observed,
                    "competing_values": sorted(str(v) for v in distinct_b_vals),
                },
            ),
            reason_code="MULTIPLE_CANDIDATES",
            next_action=NEXT_ACTION_REVIEW,
        )
    if has_fmt_err or has_ambig_adj or negative_target:
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(
                arithmetic=arith_status,
                equation=equation_str,
                observed={
                    **observed,
                    "format_issues": fmt_issues,
                    "ambiguous_adjustment": has_ambig_adj,
                    "negative_target": negative_target,
                },
            ),
            reason_code="AMBIGUOUS_FORMAT",
            next_action=NEXT_ACTION_REVIEW,
        )

    # Order 3: Complete, relevant printed equation contradicts printed result -> review ARITHMETIC_CONFLICT
    if arith_status == "fail":
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(
                amount_match=(
                    direct_parsed is not None
                    and primary_b_target is not None
                    and primary_b_target.parsed is not None
                    and direct_parsed.magnitude == primary_b_target.parsed.magnitude
                ),
                role_match=direct_credible and bool(legible_b),
                arithmetic="fail",
                equation=equation_str,
                observed=observed,
            ),
            reason_code="ARITHMETIC_CONFLICT",
            next_action=NEXT_ACTION_REVIEW,
        )

    # Order 4: Adjustment requires a balance, B shows no legible net balance,
    # and A reports missing, unclear, or only a gross figure -> abstain (T05, T19, T23 masked)
    if (
        task == "invoice_payable"
        and requires_balance
        and not legible_b
        and (direct.state in ("missing", "unclear") or direct_gross_only)
    ):
        is_obscured = bool(unreadable_b) or direct.state == "unclear"
        return Decision(
            task=task,
            policy=policy,
            status="abstain",
            answer=None,
            evidence=evidence,
            checks=Checks(
                amount_match=False,
                role_match=False,
                arithmetic=arith_status,
                equation=equation_str,
                observed=observed,
            ),
            reason_code="UNREADABLE_TARGET" if is_obscured else "MISSING_TARGET",
            next_action=NEXT_ACTION_ABSTAIN,
        )

    # Order 5: Neither read supplies a credible target for the task -> abstain
    if not direct_credible and not legible_b:
        is_obscured = bool(unreadable_b) or direct.state == "unclear"
        return Decision(
            task=task,
            policy=policy,
            status="abstain",
            answer=None,
            evidence=evidence,
            checks=Checks(
                amount_match=False,
                role_match=False,
                arithmetic=arith_status,
                equation=equation_str,
                observed=observed,
            ),
            reason_code="UNREADABLE_TARGET" if is_obscured else "MISSING_TARGET",
            next_action=NEXT_ACTION_ABSTAIN,
        )

    # Order 6: B contains a legible target, but A selects another role or printed row
    # (even if digits match — T06, T10!)
    if legible_b and direct.state == "found":
        if not direct_credible:
            return Decision(
                task=task,
                policy=policy,
                status="review",
                answer=None,
                evidence=evidence,
                checks=Checks(
                    amount_match=(
                        direct_parsed is not None
                        and any(
                            r.parsed and r.parsed.magnitude == direct_parsed.magnitude
                            for r in legible_b
                        )
                    ),
                    role_match=False,
                    arithmetic=arith_status,
                    equation=equation_str,
                    observed=observed,
                ),
                reason_code="ROLE_CONFLICT",
                next_action=NEXT_ACTION_REVIEW,
            )
        # Check label/row match: e.g. Subtotal 500 vs Total 500 (T10)
        matched_rows = [r for r in legible_b if labels_compatible(direct.label, r.raw_label)]
        # Also allow "Amount Due" (balance_due) matching sole unadjusted total when no adjustment exists
        if not matched_rows and not requires_balance and task == "invoice_payable":
            a_cl = classify_label(direct.label)
            if a_cl.role in ("balance_due", "invoice_total"):
                matched_rows = [
                    r for r in legible_b if r.classified.role in ("balance_due", "invoice_total")
                ]
        if not matched_rows:
            return Decision(
                task=task,
                policy=policy,
                status="review",
                answer=None,
                evidence=evidence,
                checks=Checks(
                    amount_match=(
                        direct_parsed is not None
                        and any(
                            r.parsed and r.parsed.magnitude == direct_parsed.magnitude
                            for r in legible_b
                        )
                    ),
                    role_match=False,
                    arithmetic=arith_status,
                    equation=equation_str,
                    observed=observed,
                ),
                reason_code="ROLE_CONFLICT",
                next_action=NEXT_ACTION_REVIEW,
            )
    else:
        matched_rows = legible_b

    # Order 7: Exactly one read finds a credible target, or the two target amounts differ (T13, T20)
    if (direct_credible and not legible_b) or (legible_b and not direct_credible):
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(
                amount_match=False,
                role_match=False,
                arithmetic=arith_status,
                equation=equation_str,
                observed=observed,
            ),
            reason_code="READ_DISAGREEMENT",
            next_action=NEXT_ACTION_REVIEW,
        )

    assert direct_parsed is not None and direct_parsed.magnitude is not None
    matching_amount_rows = [
        r for r in matched_rows if r.parsed is not None and r.parsed.magnitude == direct_parsed.magnitude
    ]
    if not matching_amount_rows:
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(
                amount_match=False,
                role_match=True,
                arithmetic=arith_status,
                equation=equation_str,
                observed=observed,
            ),
            reason_code="READ_DISAGREEMENT",
            next_action=NEXT_ACTION_REVIEW,
        )

    # Order 8: Target is visible & agreed, but necessary supporting inputs are unreadable/incomplete/cropped (T15)
    if arith_status == "incomplete" or rows.summary_cut_off or unreadable_b:
        return Decision(
            task=task,
            policy=policy,
            status="review",
            answer=None,
            evidence=evidence,
            checks=Checks(
                amount_match=True,
                role_match=True,
                arithmetic="incomplete" if arith_status == "incomplete" else arith_status,
                equation=equation_str,
                observed=observed,
            ),
            reason_code="INCOMPLETE_EVIDENCE",
            next_action=NEXT_ACTION_REVIEW,
        )

    # Order 9: One printed target, matching role and amount, all applicable checks pass -> accept
    chosen_row = matching_amount_rows[-1]
    if task == "invoice_payable":
        if requires_balance:
            ans_role = "balance_due"
            reason_code = "VERIFIED_BALANCE"
        else:
            ans_role = "total"
            reason_code = "VERIFIED_TOTAL"
    else:
        ans_role = "sale_total"
        reason_code = "VERIFIED_TOTAL"

    observed["printed_row_role"] = chosen_row.classified.role
    observed["direct_role"] = direct.role

    return Decision(
        task=task,
        policy=policy,
        status="accept",
        answer=Answer(
            amount=format_decimal(direct_parsed.magnitude),
            currency_mark=direct.currency_mark or direct_parsed.currency_mark or (
                chosen_row.parsed.currency_mark if chosen_row.parsed else None
            ),
            role=ans_role,  # type: ignore[arg-type]
            printed_label=direct.label or chosen_row.raw_label or "",
            value_text=direct.value_text or chosen_row.raw_value or "",
        ),
        evidence=evidence,
        checks=Checks(
            amount_match=True,
            role_match=True,
            arithmetic=arith_status,
            equation=equation_str,
            observed=observed,
        ),
        reason_code=reason_code,
        next_action=_next_action_for(task, "accept"),
    )


def decide(
    task: Task,
    direct: DirectRead,
    rows: RowRead | None,
    policy: Policy,
    *,
    b0c_available: bool = False,
    b0c_cutoff: float = 0.90,
) -> Decision:
    """Pure base policy decision engine for B0, B0C, B1, B2, B3, B4."""
    if policy == "B0":
        return _decide_b0(task, direct, policy="B0")
    if policy == "B0C":
        return _decide_b0c(task, direct, b0c_available=b0c_available, b0c_cutoff=b0c_cutoff)
    if policy == "B1":
        return _decide_b1(task, direct, rows)
    if policy == "B2":
        return _decide_b2(task, direct, rows)
    if policy == "B3":
        return _decide_b3(task, direct, rows, policy="B3")
    if policy == "B4":
        b3 = _decide_b3(task, direct, rows, policy="B4")
        if b3.status == "accept" and b3.checks.arithmetic != "pass":
            return Decision(
                task=task,
                policy="B4",
                status="review",
                answer=None,
                evidence=b3.evidence,
                checks=b3.checks,
                reason_code="NO_APPLICABLE_EQUATION",
                next_action=NEXT_ACTION_REVIEW,
            )
        return b3
    raise ValueError(f"decide() handles base policies B0–B4 only; use extend() for {policy!r}")


def extend(
    base: Decision,
    policy: Policy,
    evidence: EvidenceResult | None,
    risk: RiskResult | None,
    spec: FrozenPolicy,
) -> Decision:
    """Apply post-B3 filters (B3E, B3R, B3ER) without mutating base or increasing first-pass coverage."""
    if policy not in ("B3E", "B3R", "B3ER"):
        raise ValueError(f"extend() applies only to B3E, B3R, B3ER; got {policy!r}")
    if base.policy != "B3":
        raise ValueError(f"extend() requires a B3 base decision; got base.policy={base.policy!r}")
    if base.task != "invoice_payable" or spec.task != "invoice_payable":
        raise ValueError("Advanced policies B3E/B3R/B3ER apply to invoice_payable only")
    if spec.policy_id != policy:
        raise ValueError(f"FrozenPolicy.policy_id={spec.policy_id!r} != requested policy={policy!r}")
    if spec.expected_trace_hash and base.trace_hash and spec.expected_trace_hash != base.trace_hash:
        raise ValueError("Trace hash mismatch between base Decision and FrozenPolicy")
    if evidence is not None and evidence.trace_hash and base.trace_hash and evidence.trace_hash != base.trace_hash:
        raise ValueError("Trace hash mismatch between base Decision and EvidenceResult")
    if risk is not None and risk.trace_hash and base.trace_hash and risk.trace_hash != base.trace_hash:
        raise ValueError("Trace hash mismatch between base Decision and RiskResult")

    # T29: Never alter a prior B3 review or abstention; zero extra calls
    if base.status != "accept":
        return Decision(
            task=base.task,
            policy=policy,
            status=base.status,
            answer=None,
            evidence=list(base.evidence),
            checks=base.checks.model_copy(deep=True),
            reason_code=base.reason_code,
            next_action=base.next_action,
            base_status=base.status,
            final_status=base.status,
            policy_id=policy,
            extra_calls=0,
            trace_hash=base.trace_hash,
        )

    def _reject(reason_code: str, extra_calls: int, extra_obs: dict[str, Any]) -> Decision:
        new_checks = base.checks.model_copy(deep=True)
        new_checks.observed = {**new_checks.observed, **extra_obs}
        return Decision(
            task=base.task,
            policy=policy,
            status="review",
            answer=None,
            evidence=list(base.evidence),
            checks=new_checks,
            reason_code=reason_code,
            next_action=NEXT_ACTION_REVIEW,
            base_status="accept",
            final_status="review",
            policy_id=policy,
            extra_calls=extra_calls,
            trace_hash=base.trace_hash,
        )

    def _accept(extra_calls: int, extra_obs: dict[str, Any]) -> Decision:
        new_checks = base.checks.model_copy(deep=True)
        new_checks.observed = {**new_checks.observed, **extra_obs}
        return Decision(
            task=base.task,
            policy=policy,
            status="accept",
            answer=base.answer.model_copy(deep=True) if base.answer else None,
            evidence=list(base.evidence),
            checks=new_checks,
            reason_code=base.reason_code,
            next_action=base.next_action,
            base_status="accept",
            final_status="accept",
            policy_id=policy,
            extra_calls=extra_calls,
            trace_hash=base.trace_hash,
        )

    # Risk check helper (used first in B3R and B3ER)
    if policy in ("B3R", "B3ER"):
        if not spec.b3r_enabled or risk is None or not risk.available or risk.risk_score is None or spec.risk_threshold is None:
            return _reject("RISK_UNAVAILABLE", extra_calls=0, extra_obs={"risk_available": False})
        if risk.risk_score > spec.risk_threshold:
            # T43: B3ER stops at risk stage -> 0 standalone evidence calls
            return _reject(
                "RISK_THRESHOLD",
                extra_calls=0,
                extra_obs={"risk_score": risk.risk_score, "risk_threshold": spec.risk_threshold},
            )
        if policy == "B3R":
            return _accept(
                extra_calls=0,
                extra_obs={"risk_score": risk.risk_score, "risk_threshold": spec.risk_threshold},
            )

    # Evidence check (B3E, or second stage of B3ER)
    if not spec.b3e_enabled or evidence is None:
        return _reject("EVIDENCE_UNLOCALISED", extra_calls=0, extra_obs={"evidence_available": False})
    ev_obs = {
        "evidence_stages": list(evidence.called_stages),
        "evidence_reason": evidence.reason_code,
        "crop_passed": evidence.crop_passed,
        "control_stable": evidence.control_stable,
        "target_withheld": evidence.target_withheld,
        "duplicate_detected": evidence.duplicate_detected,
    }
    if risk is not None and risk.risk_score is not None:
        ev_obs["risk_score"] = risk.risk_score
        ev_obs["risk_threshold"] = spec.risk_threshold
    if not evidence.passed:
        return _reject(evidence.reason_code, extra_calls=evidence.logical_calls, extra_obs=ev_obs)
    # T30: Preserve exact original B3 answer; never export a probe response
    return _accept(extra_calls=evidence.logical_calls, extra_obs=ev_obs)
