"""Deterministic financial row label classification (specific phrases before generic ones)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

RowRole = Literal[
    "balance_due",
    "invoice_total",
    "subtotal",
    "discount",
    "shipping",
    "tax_total",
    "tax_component",
    "rounding",
    "advance",
    "payment",
    "credit",
    "previous_balance",
    "cash_tendered",
    "change",
    "card_payment",
    "future_deposit_request",
    "ambiguous_adjustment",
    "other",
]

# Non-financial or prompt-injection lines to ignore safely
_PROMPT_INJECTION_RE = re.compile(
    r"\b(?:ignore\s+(?:all|previous|other)|disregard\s+instructions|override\s+rules|system\s+prompt)\b",
    re.IGNORECASE,
)

# Future deposit / payment-term / credit-offer notes that are NOT prior payments (T24)
_FUTURE_DEPOSIT_PATTERNS = [
    re.compile(r"\b(?:future\s+deposit|deposit\s+(?:requested|required|request)|advance\s+(?:requested|required)|booking\s+deposit\s+required)\b"),
    re.compile(r"\b(?:please\s+pay\s+(?:a\s+)?(?:deposit|advance)|request(?:ing|ed)?\s+(?:a\s+)?(?:deposit|advance))\b"),
    re.compile(r"\b(?:offer\s+of\s+credit|credit\s+offer(?:ed)?|credit\s+terms|payment\s+terms|net\s+\d+\s+days|due\s+date)\b"),
    re.compile(r"\b(?:next\s+order\s+(?:deposit|advance)|deposit\s+for\s+next)\b"),
]

# Explicitly ambiguous adjustment wording -> triggers review (T24 / routing rule 2)
_AMBIGUOUS_ADJ_PATTERNS = [
    re.compile(r"\b(?:advance|deposit|payment|credit)\b.*\b(?:pending|tbd|unclear|unconfirmed|maybe|status\s+unknown|to\s+be\s+confirmed|verify)\b"),
    re.compile(r"\b(?:pending|unconfirmed|unclear)\b.*\b(?:advance|deposit|payment|credit)\b"),
    re.compile(r"\badjustment\s*\??$"),
]

# Specific phrase rules checked strictly in priority order (word boundaries, never substring accidents)
_PHRASE_RULES: list[tuple[RowRole, list[re.Pattern[str]]]] = [
    # 1. Change & tender (receipts) — before generic "balance" or "cash"
    (
        "change",
        [
            re.compile(r"\b(?:change\s+due|cash\s+change|return\s+change|balance\s+change|change\s+returned|change)\b"),
        ],
    ),
    (
        "cash_tendered",
        [
            re.compile(r"\b(?:cash\s+tendered|amount\s+tendered|tendered|cash\s+received|cash\s+paid|cash(?!\s+discount\b))\b"),
        ],
    ),
    (
        "card_payment",
        [
            re.compile(r"\b(?:credit\s+card|debit\s+card|card\s+payment|paid\s+by\s+card|visa|mastercard|amex|upi\s+paid|eftpos|card)\b"),
        ],
    ),
    # 2. Subtotals — MUST precede invoice_total so "subtotal" / "total before tax" never matches "total"
    (
        "subtotal",
        [
            re.compile(r"\b(?:sub\s*-?\s*total|taxable\s+(?:value|amount|total)|assessable\s+value|net\s+value|base\s+(?:amount|charge|price|total)|total\s+before\s+tax|amount\s+before\s+tax|gross\s+before\s+tax|merchandise\s+total|item(?:s)?\s+total|bill\s+amount|net\s+charge|^charges?$)\b"),
        ],
    ),
    # 3. Previous / carried balance — MUST precede balance_due
    (
        "previous_balance",
        [
            re.compile(r"\b(?:previous\s+balance|prev\.?\s+balance|prior\s+balance|opening\s+balance|balance\s+(?:brought|carried)\s+forward|brought\s+forward|carried\s+forward|balance\s+b/f|b/f\s+balance|past\s+due\s+balance|arrears?|old\s+balance)\b"),
        ],
    ),
    # 4. Advances / deposits ALREADY PAID — MUST precede generic total/payment
    (
        "advance",
        [
            re.compile(r"\b(?:less\s*:?\s*)?(?:advance\s+(?:paid|received|adjusted|applied|deducted)|paid\s+in\s+advance|token\s+advance|deposit\s+(?:paid|received|applied|adjusted)|less\s*:?\s*advance|less\s*:?\s*deposit|prepayment|pre\s*-?\s*paid|advance\s+payment|advance)\b"),
        ],
    ),
    # 5. Payments ALREADY MADE — MUST precede invoice_total so "total paid" never matches "total"
    (
        "payment",
        [
            re.compile(r"\b(?:less\s*:?\s*)?(?:total\s+paid|amount\s+paid|payments?\s+(?:received|made|applied|paid)|less\s*:?\s*payments?|prior\s+payments?|earlier\s+payments?|part\s+payment|already\s+paid|paid\s+amount|paid\s+to\s+date|paid)\b"),
        ],
    ),
    # 6. Applied credits — MUST precede balance/total
    (
        "credit",
        [
            re.compile(r"\b(?:less\s*:?\s*)?(?:credit\s+(?:note|memo|applied|adjusted|deducted)|applied\s+credit|prior\s+credit|store\s+credit|less\s*:?\s*credits?|credits?\s+applied|credit\s+adjustment)\b"),
        ],
    ),
    # 7. Rounding
    (
        "rounding",
        [
            re.compile(r"\b(?:round\s*-?\s*off|rounding(?:\s+adjustment)?|rounded\s+off|r/off)\b"),
        ],
    ),
    # 8. Specific final-total phrases (including tax-inclusive totals like "Final price (incl. GST)")
    # MUST precede generic "gst"/"tax" so "Final price (incl. GST)" or "Invoice total (incl. tax)"
    # classifies as invoice_total rather than tax_total!
    (
        "invoice_total",
        [
            re.compile(r"\b(?:invoice\s+total|grand\s+total|bill\s+total|final\s+(?:invoice\s+)?(?:total|price|amount)|gross\s+(?:invoice\s+)?(?:total|amount)|total\s+invoice(?:\s+(?:value|amount))?|sale\s+total|receipt\s+total|total\s+amount(?!\s+due\b)(?:\s*\(?incl\.?\s*(?:of\s+)?(?:gst|tax|vat)\)?)?|total\s+payable|net\s+total|total\s*\(?(?:incl|inclusive)\.?(?:\s+of)?\s*(?:gst|tax|vat|all\s+taxes)?\)?)\b"),
        ],
    ),
    # 9. Tax components (CGST, SGST, UTGST, CESS) — separate from combined tax_total (T09)
    (
        "tax_component",
        [
            re.compile(r"\b(?:cgst|sgst|utgst|cess|state\s+(?:gst|tax)|central\s+(?:gst|tax)|local\s+tax|municipal\s+tax)\b"),
        ],
    ),
    # 10. Combined tax (GST, IGST, VAT, Total Tax, Sales Tax)
    (
        "tax_total",
        [
            re.compile(r"\b(?:total\s+(?:gst|tax|vat)|combined\s+(?:gst|tax)|igst|gst|vat|sales\s+tax|service\s+tax|tax)\b"),
        ],
    ),
    # 11. Discounts
    (
        "discount",
        [
            re.compile(r"\b(?:less\s*:?\s*)?(?:total\s+discount|trade\s+discount|cash\s+discount|special\s+discount|discount|rebate|promotional\s+deduction)\b"),
        ],
    ),
    # 12. Shipping / freight / handling / fees
    (
        "shipping",
        [
            re.compile(r"\b(?:shipping(?:\s*(?:&|and)\s*handling)?|freight|delivery(?:\s+charges?)?|packing(?:\s*(?:&|and)\s*forwarding)?|handling(?:\s+charges?)?|courier|postage|service\s+fee|processing\s+fee)\b"),
        ],
    ),
    # 13. Balance due / net payable
    (
        "balance_due",
        [
            re.compile(r"\b(?:balance\s+due|net\s+(?:amount\s+)?(?:payable|due)|amount\s+payable(?:\s+now)?|payable\s+(?:now|amount|balance)|remaining\s+balance|balance\s+payable|net\s+balance(?:\s+due)?|closing\s+balance|total\s+(?:amount\s+)?due|balance\s+remaining|final\s+balance|due\s+now|amount\s+due|balance)\b"),
        ],
    ),
    # 14. Generic bare "total" fallback (after subtotal, total paid, total tax, total discount, total due)
    (
        "invoice_total",
        [
            re.compile(r"\btotal\b"),
        ],
    ),
]

_TAX_INCLUSIVE_RE = re.compile(
    r"\b(?:incl(?:usive|\.)?(?:\s+of)?\s*(?:gst|tax|vat|all\s+taxes)?|included|tax\s+included|gst\s+included|inclusive)\b",
    re.IGNORECASE,
)
_DEDUCTION_LABEL_RE = re.compile(
    r"^\s*(?:less|deduct|minus)\b|\b(?:paid|advance|discount|rebate|credit)\b",
    re.IGNORECASE,
)
_INCLUDES_ADVANCE_RE = re.compile(
    r"\b(?:incl(?:uding|\.)?\s*advance|includes?\s*advance|total\s+payments?\s*\(.*advance.*\))\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ClassifiedLabel:
    raw_label: str
    normalized: str
    role: RowRole
    is_tax_inclusive: bool
    is_deduction_label: bool
    mentions_includes_advance: bool
    is_prompt_injection: bool


def normalize_label(label: str | None) -> str:
    if not label:
        return ""
    s = label.lower().strip()
    s = re.sub(r"[\u2212\u2013\u2014]", "-", s)
    s = re.sub(r"\s+", " ", s)
    return s


def classify_label(label: str | None) -> ClassifiedLabel:
    """Classify a single financial row label deterministically."""
    raw = label or ""
    norm = normalize_label(raw)
    if not norm:
        return ClassifiedLabel(
            raw_label=raw,
            normalized="",
            role="other",
            is_tax_inclusive=False,
            is_deduction_label=False,
            mentions_includes_advance=False,
            is_prompt_injection=False,
        )

    if _PROMPT_INJECTION_RE.search(norm):
        return ClassifiedLabel(
            raw_label=raw,
            normalized=norm,
            role="other",
            is_tax_inclusive=False,
            is_deduction_label=False,
            mentions_includes_advance=False,
            is_prompt_injection=True,
        )

    is_tax_incl = bool(_TAX_INCLUSIVE_RE.search(norm))
    is_deduct = bool(_DEDUCTION_LABEL_RE.search(norm))
    incl_adv = bool(_INCLUDES_ADVANCE_RE.search(norm))

    for pat in _AMBIGUOUS_ADJ_PATTERNS:
        if pat.search(norm):
            return ClassifiedLabel(
                raw_label=raw,
                normalized=norm,
                role="ambiguous_adjustment",
                is_tax_inclusive=is_tax_incl,
                is_deduction_label=is_deduct,
                mentions_includes_advance=incl_adv,
                is_prompt_injection=False,
            )

    for pat in _FUTURE_DEPOSIT_PATTERNS:
        if pat.search(norm):
            return ClassifiedLabel(
                raw_label=raw,
                normalized=norm,
                role="future_deposit_request",
                is_tax_inclusive=is_tax_incl,
                is_deduction_label=False,
                mentions_includes_advance=False,
                is_prompt_injection=False,
            )

    for role, patterns in _PHRASE_RULES:
        for pat in patterns:
            if pat.search(norm):
                return ClassifiedLabel(
                    raw_label=raw,
                    normalized=norm,
                    role=role,
                    is_tax_inclusive=is_tax_incl,
                    is_deduction_label=is_deduct,
                    mentions_includes_advance=incl_adv,
                    is_prompt_injection=False,
                )

    return ClassifiedLabel(
        raw_label=raw,
        normalized=norm,
        role="other",
        is_tax_inclusive=is_tax_incl,
        is_deduction_label=is_deduct,
        mentions_includes_advance=incl_adv,
        is_prompt_injection=False,
    )


def labels_compatible(direct_label: str | None, row_label: str | None) -> bool:
    """Check whether Pass A's printed label refers to the same printed row label in Pass B."""
    a = normalize_label(direct_label)
    b = normalize_label(row_label)
    if not a or not b:
        return False
    # Strip trailing punctuation/colons for comparison
    a_clean = re.sub(r"[:.\s]+$", "", a)
    b_clean = re.sub(r"[:.\s]+$", "", b)
    if a_clean == b_clean:
        return True
    # Must classify to the exact same canonical role (prevents Subtotal matching Total in T10!)
    ca = classify_label(a_clean)
    cb = classify_label(b_clean)
    return ca.role == cb.role and ca.role != "other"
