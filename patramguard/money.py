"""Deterministic Decimal money parsing supporting Indian, US/UK, and European formats."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

NumberConvention = Literal["dot_decimal", "comma_decimal", "integer", "ambiguous"]

_MINUS_CHARS = ("\u2212", "\u2013", "\u2014", "-")

# Ambiguous magnitude/unit words that should trigger AMBIGUOUS_FORMAT review
_AMBIGUOUS_UNIT_RE = re.compile(
    r"\b(?:k|m|mn|bn|lakh|lakhs|lac|lacs|cr|crore|crores|thousand|million|approx|about|per\s+unit|each)\b",
    re.IGNORECASE,
)

# Currency tokens (order: longer/more specific first)
_CURRENCY_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"₹"), "₹", "INR"),
    (re.compile(r"\bINR(?=\b|\d)", re.IGNORECASE), "INR", "INR"),
    (re.compile(r"\bRs\.?", re.IGNORECASE), "Rs.", "INR"),
    (re.compile(r"€"), "€", "EUR"),
    (re.compile(r"\bEUR\b", re.IGNORECASE), "EUR", "EUR"),
    (re.compile(r"£"), "£", "GBP"),
    (re.compile(r"\bGBP\b", re.IGNORECASE), "GBP", "GBP"),
    (re.compile(r"\bUS\$", re.IGNORECASE), "US$", "USD"),
    (re.compile(r"\bUSD\b", re.IGNORECASE), "USD", "USD"),
    (re.compile(r"\bCAD\b", re.IGNORECASE), "CAD", "CAD"),
    (re.compile(r"\bAUD\b", re.IGNORECASE), "AUD", "AUD"),
    (re.compile(r"\bSGD\b", re.IGNORECASE), "SGD", "SGD"),
    (re.compile(r"\bMYR(?=\b|\d)", re.IGNORECASE), "MYR", "MYR"),
    (re.compile(r"\bRM(?=\b|\d)", re.IGNORECASE), "RM", "MYR"),
    (re.compile(r"\bAED\b", re.IGNORECASE), "AED", "AED"),
    (re.compile(r"\bJPY\b", re.IGNORECASE), "JPY", "JPY"),
    (re.compile(r"¥"), "¥", "JPY_OR_CNY"),
    (re.compile(r"\$"), "$", "$"),  # Never infer ISO USD from bare '$'
]

_INDIAN_INT_RE = re.compile(r"^\d{1,2}(?:,\d{2})*,\d{3}$")
_WESTERN_COMMA_INT_RE = re.compile(r"^\d{1,3}(?:,\d{3})+$")
_EURO_DOT_INT_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_PLAIN_INT_RE = re.compile(r"^\d+$")


@dataclass(frozen=True)
class ParsedMoney:
    raw_text: str
    value: Decimal | None
    magnitude: Decimal | None
    currency_mark: str | None
    currency_family: str | None
    has_explicit_minus: bool
    has_explicit_plus: bool
    is_parenthesized: bool
    has_less_prefix: bool
    precision: int | None
    convention: NumberConvention
    ambiguous: bool
    ambiguity_reason: str | None = None

    @property
    def is_explicitly_negative(self) -> bool:
        return self.has_explicit_minus or self.is_parenthesized or self.has_less_prefix

    def signed_amount(self, deduction_role: bool = False) -> Decimal | None:
        """Apply deduction at most once — never double-negate a negative or bracketed deduction."""
        if self.magnitude is None:
            return None
        if self.is_explicitly_negative or deduction_role:
            return -self.magnitude
        return self.magnitude


def format_decimal(value: Decimal, min_places: int = 2) -> str:
    """Format Decimal as canonical string (e.g. 9800.00, 0.00, 1234.56)."""
    exp = value.as_tuple().exponent
    places = max(min_places, -exp if isinstance(exp, int) and exp < 0 else 0)
    quant = Decimal("1").scaleb(-places)
    return f"{value.quantize(quant):f}"


def _normalize_dashes(s: str) -> str:
    for ch in _MINUS_CHARS:
        s = s.replace(ch, "-")
    return s


def _detect_currency(text: str) -> tuple[str | None, str | None, str, str | None]:
    """Return (currency_mark, currency_family, stripped_text, conflict_reason)."""
    found_marks: list[tuple[str, str]] = []
    remaining = text
    for pat, canonical_mark, fam in _CURRENCY_PATTERNS:
        m = pat.search(remaining)
        if m:
            found_marks.append((m.group(0), fam))
            remaining = pat.sub(" ", remaining)
    families = {fam for _, fam in found_marks}
    if len(families) > 1:
        return (
            found_marks[0][0],
            None,
            remaining,
            f"Multiple incompatible currencies in value: {sorted(families)}",
        )
    if found_marks:
        return found_marks[0][0], found_marks[0][1], remaining, None
    return None, None, remaining, None


def currency_family(mark: str) -> str | None:
    """Only accept one recognized, standalone currency mark, never arbitrary text."""
    return next((family for pattern, _, family in _CURRENCY_PATTERNS
                 if pattern.fullmatch(mark.strip())), None)


def _valid_int_part(int_part: str, sep: str) -> bool:
    if _PLAIN_INT_RE.fullmatch(int_part):
        return True
    if sep == ",":
        return bool(_WESTERN_COMMA_INT_RE.fullmatch(int_part) or _INDIAN_INT_RE.fullmatch(int_part))
    if sep == ".":
        return bool(_EURO_DOT_INT_RE.fullmatch(int_part))
    return False


def parse_money(
    raw_text: str | None,
    page_convention: Literal["dot_decimal", "comma_decimal"] | None = None,
) -> ParsedMoney:
    """Parse a printed financial amount string with strict format checks."""
    if raw_text is None or not isinstance(raw_text, str) or not raw_text.strip():
        return ParsedMoney(
            raw_text=raw_text or "",
            value=None,
            magnitude=None,
            currency_mark=None,
            currency_family=None,
            has_explicit_minus=False,
            has_explicit_plus=False,
            is_parenthesized=False,
            has_less_prefix=False,
            precision=None,
            convention="ambiguous",
            ambiguous=True,
            ambiguity_reason="Empty amount text",
        )

    s = _normalize_dashes(raw_text.strip())

    # Reject ambiguous units / approximations immediately
    if _AMBIGUOUS_UNIT_RE.search(s):
        return ParsedMoney(
            raw_text=raw_text,
            value=None,
            magnitude=None,
            currency_mark=None,
            currency_family=None,
            has_explicit_minus=False,
            has_explicit_plus=False,
            is_parenthesized=False,
            has_less_prefix=False,
            precision=None,
            convention="ambiguous",
            ambiguous=True,
            ambiguity_reason=f"Ambiguous unit or qualifier in amount: {raw_text!r}",
        )

    # Check "Less:" prefix inside value text
    has_less = False
    m_less = re.match(r"^\s*less\s*:?\s*", s, re.IGNORECASE)
    if m_less:
        has_less = True
        s = s[m_less.end() :].strip()

    # Check parentheses for accounting negative: (2,000.00) or (₹2,000)
    is_paren = False
    if s.startswith("(") and s.endswith(")"):
        is_paren = True
        s = s[1:-1].strip()
    elif "(" in s or ")" in s:
        return ParsedMoney(
            raw_text=raw_text,
            value=None,
            magnitude=None,
            currency_mark=None,
            currency_family=None,
            has_explicit_minus=False,
            has_explicit_plus=False,
            is_parenthesized=False,
            has_less_prefix=has_less,
            precision=None,
            convention="ambiguous",
            ambiguous=True,
            ambiguity_reason=f"Unbalanced parentheses in amount: {raw_text!r}",
        )

    # Check trailing CR / DR markers
    has_cr = False
    m_cr = re.search(r"\bCR\.?$", s, re.IGNORECASE)
    if m_cr:
        has_cr = True
        s = s[: m_cr.start()].strip()
    s = re.sub(r"\bDR\.?$", "", s, flags=re.IGNORECASE).strip()

    # Check leading or post-currency signs
    has_minus = has_cr
    has_plus = False
    if s.startswith("-"):
        has_minus = True
        s = s[1:].strip()
    elif s.startswith("+"):
        has_plus = True
        s = s[1:].strip()

    curr_mark, curr_fam, s, curr_err = _detect_currency(s)
    if curr_err is not None:
        return ParsedMoney(
            raw_text=raw_text,
            value=None,
            magnitude=None,
            currency_mark=curr_mark,
            currency_family=None,
            has_explicit_minus=has_minus,
            has_explicit_plus=has_plus,
            is_parenthesized=is_paren,
            has_less_prefix=has_less,
            precision=None,
            convention="ambiguous",
            ambiguous=True,
            ambiguity_reason=curr_err,
        )

    s = s.strip()
    if s.startswith("-"):
        has_minus = True
        s = s[1:].strip()
    elif s.startswith("+"):
        has_plus = True
        s = s[1:].strip()

    # A terminal /- denotes whole rupees, not an accounting minus.
    if s.endswith("/-") and curr_fam in (None, "INR"):
        s = s[:-2].rstrip()
    elif s.endswith("-"):
        has_minus = True
        s = s[:-1].strip()

    if has_plus and (has_minus or is_paren or has_less):
        return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                      "Conflicting signs")
    # Never concatenate separate amounts or accept an embedded currency token.
    if re.fullmatch(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?", s) and not curr_mark:
        s = re.sub(r"\s+", "", s)
    if len(s) > 24:
        return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                      "Amount exceeds supported precision")

    if not s or not re.fullmatch(r"[\d.,]+", s):
        return ParsedMoney(
            raw_text=raw_text,
            value=None,
            magnitude=None,
            currency_mark=curr_mark,
            currency_family=curr_fam,
            has_explicit_minus=has_minus,
            has_explicit_plus=has_plus,
            is_parenthesized=is_paren,
            has_less_prefix=has_less,
            precision=None,
            convention="ambiguous",
            ambiguous=True,
            ambiguity_reason=f"Unparseable numeric characters in amount: {raw_text!r}",
        )

    dot_count = s.count(".")
    comma_count = s.count(",")

    convention: NumberConvention
    normalized: str | None = None
    precision = 0

    if dot_count == 0 and comma_count == 0:
        convention = "integer"
        normalized = s
        precision = 0
    elif dot_count > 0 and comma_count > 0:
        last_dot = s.rfind(".")
        last_comma = s.rfind(",")
        if last_dot > last_comma:
            # e.g., 1,23,456.78 or 1,234.56
            if dot_count != 1:
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Multiple dots with commas: {raw_text!r}")
            int_part, frac_part = s.split(".")
            if not _valid_int_part(int_part, ",") or not re.fullmatch(r"\d{1,4}", frac_part):
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Invalid grouping with dot decimal: {raw_text!r}")
            convention = "dot_decimal"
            normalized = int_part.replace(",", "") + "." + frac_part
            precision = len(frac_part)
        else:
            # e.g., 1.234,56
            if comma_count != 1:
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Multiple commas with dots: {raw_text!r}")
            int_part, frac_part = s.split(",")
            if not _valid_int_part(int_part, ".") or not re.fullmatch(r"\d{1,4}", frac_part):
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Invalid grouping with comma decimal: {raw_text!r}")
            convention = "comma_decimal"
            normalized = int_part.replace(".", "") + "." + frac_part
            precision = len(frac_part)
    elif dot_count > 0:
        # Only dots
        if dot_count == 1:
            int_part, frac_part = s.split(".")
            if not int_part or not frac_part:
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Leading or trailing dot: {raw_text!r}")
            if len(frac_part) == 3:
                # Could be 1.234 (Euro thousand) OR 1.234 (3-decimal precision)
                if page_convention == "comma_decimal" and _EURO_DOT_INT_RE.fullmatch(s):
                    convention = "comma_decimal"
                    normalized = s.replace(".", "")
                    precision = 0
                elif page_convention == "dot_decimal":
                    convention = "dot_decimal"
                    normalized = s
                    precision = 3
                else:
                    return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                                  f"Ambiguous single dot with 3 digits: {raw_text!r}")
            elif len(frac_part) in (1, 2):
                convention = "dot_decimal"
                normalized = s
                precision = len(frac_part)
            else:
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Unexpected decimal digit count: {raw_text!r}")
        else:
            # Multiple dots: must be valid European thousands grouping e.g. 1.234.567
            if _EURO_DOT_INT_RE.fullmatch(s):
                convention = "comma_decimal"
                normalized = s.replace(".", "")
                precision = 0
            else:
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Invalid multi-dot number: {raw_text!r}")
    else:
        # Only commas
        if comma_count == 1:
            int_part, frac_part = s.split(",")
            if not int_part or not frac_part:
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Leading or trailing comma: {raw_text!r}")
            if len(frac_part) == 3 and _WESTERN_COMMA_INT_RE.fullmatch(s):
                if page_convention == "comma_decimal":
                    return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                                  f"Ambiguous comma with 3 digits under comma_decimal convention: {raw_text!r}")
                convention = "dot_decimal"
                normalized = s.replace(",", "")
                precision = 0
            elif len(frac_part) in (1, 2):
                # e.g., 12,50 (European decimal) — reject if page is dot_decimal!
                if page_convention == "dot_decimal":
                    return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                                  f"Comma decimal conflicts with dot_decimal page: {raw_text!r}")
                convention = "comma_decimal"
                normalized = int_part + "." + frac_part
                precision = len(frac_part)
            else:
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Invalid single-comma grouping: {raw_text!r}")
        else:
            # Multiple commas: valid Western (1,234,567) or Indian (1,23,456)
            if _WESTERN_COMMA_INT_RE.fullmatch(s) or _INDIAN_INT_RE.fullmatch(s):
                convention = "dot_decimal"
                normalized = s.replace(",", "")
                precision = 0
            else:
                return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                              f"Invalid multi-comma grouping: {raw_text!r}")

    try:
        mag = Decimal(normalized)
    except (InvalidOperation, TypeError):
        return _ambig(raw_text, curr_mark, curr_fam, has_minus, has_plus, is_paren, has_less,
                      f"Decimal conversion failed for: {raw_text!r}")

    signed = -mag if (has_minus or is_paren or has_less) else mag
    return ParsedMoney(
        raw_text=raw_text,
        value=signed,
        magnitude=mag,
        currency_mark=curr_mark,
        currency_family=curr_fam,
        has_explicit_minus=has_minus,
        has_explicit_plus=has_plus,
        is_parenthesized=is_paren,
        has_less_prefix=has_less,
        precision=precision,
        convention=convention,
        ambiguous=False,
        ambiguity_reason=None,
    )


def _ambig(
    raw_text: str,
    curr_mark: str | None,
    curr_fam: str | None,
    has_minus: bool,
    has_plus: bool,
    is_paren: bool,
    has_less: bool,
    reason: str,
) -> ParsedMoney:
    return ParsedMoney(
        raw_text=raw_text,
        value=None,
        magnitude=None,
        currency_mark=curr_mark,
        currency_family=curr_fam,
        has_explicit_minus=has_minus,
        has_explicit_plus=has_plus,
        is_parenthesized=is_paren,
        has_less_prefix=has_less,
        precision=None,
        convention="ambiguous",
        ambiguous=True,
        ambiguity_reason=reason,
    )


def infer_page_convention(
    raw_values: list[str | None],
) -> tuple[Literal["dot_decimal", "comma_decimal"] | None, bool]:
    """Infer consistent decimal separator across a page.

    Returns (convention, has_conflict).
    """
    seen: set[str] = set()
    for rv in raw_values:
        if not rv:
            continue
        p = parse_money(rv, page_convention=None)
        if not p.ambiguous and p.convention in ("dot_decimal", "comma_decimal"):
            seen.add(p.convention)
    if len(seen) > 1:
        return None, True
    if len(seen) == 1:
        val = next(iter(seen))
        return val, False  # type: ignore[return-value]
    return None, False


def detect_currency_conflict(parsed_items: list[ParsedMoney]) -> tuple[bool, list[str]]:
    """Return True if incompatible currency families appear across relevant rows."""
    fams = sorted({p.currency_family for p in parsed_items if p.currency_family})
    # Bare '$' vs explicit 'USD'/'CAD'/'AUD' or 'INR' vs 'EUR'
    if len(fams) > 1:
        return True, fams
    return False, fams
