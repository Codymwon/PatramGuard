"""Typed card, certificate and form fields. Dates are validated before comparison."""

from datetime import date
import re
from typing import Literal
from .core import Strict, Text, accept, digits, norm, missing, review


class Field(Strict):
    label: Text
    value: Text | None
    legible: bool
    language: Text
    order_text: Text | None = None
    order: Literal["DMY", "MDY", "YMD"] | None = None


LABELS = {
    "card_dob": (
        "DOB",
        "Date of birth",
        "Birth date",
        "Year of birth",
        "ജനന തീയതി",
        "ജനനത്തീയതി",
        "जन्म तिथि",
    ),
    "card_name": ("Name", "Full name", "Student name", "പേര്", "नाम"),
    "card_address": ("Address", "Home address"),
    "student_registration": ("Registration code", "Registration number"),
    "student_validity": ("Valid through", "Valid until"),
    "employee_code": ("Employee code", "Employee ID"),
    "employee_department": ("Department",),
    "membership_code": ("Member code", "Membership number"),
    "membership_validity": ("Valid through", "Valid until"),
    "training_issue": ("Issue date", "Date of issue"),
    "training_expiry": ("Expiry date", "Expires on"),
    "certificate_issue": ("Issue date", "Date of issue", "Issued on"),
}
DATES = {
    "card_dob",
    "student_validity",
    "membership_validity",
    "training_issue",
    "training_expiry",
    "certificate_issue",
}
CODES = {"employee_code", "membership_code", "student_registration"}
MONTHS = "january february march april may june july august september october november december".split()


def iso_date(raw, order=None):
    """None means incomplete. An impossible or unresolved date raises ValueError."""
    s = norm(digits(raw))
    if re.fullmatch(r"\d{1,4}([ ./\-]\d{1,4})?", s) or re.search(r"[?_*…█]", s):
        return None
    named = re.fullmatch(r"(\d{1,2}) ([a-z]+) (\d{4})", s)
    if named:
        day, month, year = named.groups()
        m = next(
            (i for i, name in enumerate(MONTHS, 1) if month in (name, name[:3])), 0
        )
        return date(int(year), m, int(day)).isoformat()
    match = re.fullmatch(r"(\d{1,4})([./-])(\d{1,2})\2(\d{1,4})", s)
    if not match:
        raise ValueError("Unknown date")
    left, _, middle, right = match.groups()
    a, b, c = map(int, (left, middle, right))
    if len(left) == 4 and len(right) <= 2 and order in (None, "YMD"):
        return date(a, b, c).isoformat()
    if len(right) != 4 or len(left) > 2 or order == "YMD":
        raise ValueError("Unresolved date order")
    if not order:
        if a <= 12 and b <= 12 and a != b:
            raise ValueError("Unresolved date order")
        order = "MDY" if b > 12 else "DMY"
    return date(c, b, a).isoformat() if order == "DMY" else date(c, a, b).isoformat()


def resolve(task, query, pages):
    allowed = {norm(s) for s in LABELS.get(task, (getattr(query, "field", ""),))}
    values = set()
    partial = False
    for _, read in pages:
        for row in read.rows:
            parts = [norm(x) for x in row.label.split("/")]
            if not any(x in allowed for x in parts):
                continue
            if not all(x in allowed for x in parts):
                return review("ROLE_UNCERTAIN")
            if not row.legible or row.value is None:
                partial = True
                continue
            value = row.value
            if task in DATES:
                try:
                    if row.order:
                        printed = re.sub("[^DMY]", "", (row.order_text or "").upper())
                        if (
                            printed
                            != {
                                "DMY": "DDMMYYYY",
                                "YMD": "YYYYMMDD",
                                "MDY": "MMDDYYYY",
                            }[row.order]
                        ):
                            return review("DATE_CONFLICT")
                    value = iso_date(value, row.order)
                except ValueError:
                    return review("DATE_CONFLICT")
            elif task in CODES:
                if not re.fullmatch("[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", value):
                    value = None
            elif re.search(r"[█?*…]|\[obscured\]", value, re.I):
                value = None
            if value:
                values.add(value)
            else:
                partial = True
    if not values:
        return missing(
            "MISSING_DOB" if task == "card_dob" else "MISSING_FIELD", partial=partial
        )
    if len(values) > 1:
        return review("DATE_CONFLICT" if task in DATES else "FIELD_CONFLICT")
    if partial:
        return review("INCOMPLETE_EVIDENCE")
    return accept(
        values.pop(),
        task,
        checks={"label": True, "calendar": task in DATES},
        row=getattr(query, "field", None),
    )
