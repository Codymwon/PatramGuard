"""Statistical uncertainty: exact one-sided 95% binomial bound, exact McNemar, and locked audit."""

from __future__ import annotations

from math import expm1, log
from typing import Any, Sequence

from patramguard.contracts import Policy


def upper_error_95(wrong: int, accepted: int) -> float | None:
    """Exact one-sided 95% binomial upper bound on accepted error rate W/A (T40).

    - 0 / 298 -> ~0.010002 (> 1%)
    - 0 / 299 -> ~0.009969 (< 1%)
    - 0 / 300 -> ~0.009936 (< 1%)
    - 0 / 0   -> None (undefined)
    """
    if not 0 <= wrong <= accepted:
        raise ValueError("Expected 0 <= wrong <= accepted")
    if accepted == 0:
        return None
    if wrong == 0:
        return -expm1(log(0.05) / accepted)
    from scipy.stats import binomtest

    return float(
        binomtest(wrong, accepted, alternative="less")
        .proportion_ci(confidence_level=0.95, method="exact")
        .high
    )


def exact_mcnemar(b_only_first_wrong: int, c_only_second_wrong: int) -> dict[str, Any]:
    """Two-sided exact McNemar test on paired discordant binary wrong-approval indicators.

    b = count where policy 1 (e.g. B0) made a wrong approval and policy 2 (e.g. B3) did not.
    c = count where policy 2 made a wrong approval and policy 1 did not.
    """
    if b_only_first_wrong < 0 or c_only_second_wrong < 0:
        raise ValueError("Discordant counts must be non-negative")
    n_disc = b_only_first_wrong + c_only_second_wrong
    if n_disc == 0:
        return {
            "b": 0,
            "c": 0,
            "n_discordant": 0,
            "p_value": None,
            "note": "No discordant pairs between policies",
        }
    from scipy.stats import binomtest

    res = binomtest(b_only_first_wrong, n_disc, 0.5, alternative="two-sided")
    return {
        "b": int(b_only_first_wrong),
        "c": int(c_only_second_wrong),
        "n_discordant": int(n_disc),
        "p_value": float(res.pvalue),
        "note": "Exploratory paired diagnostic; interpret alongside coverage and review load",
    }


def evaluate_locked_audit(
    *,
    selected_policy: Policy,
    requested_policies: Sequence[Policy],
    policy_hash: str,
    population_name: str,
    independence_assumption: str,
    seen_ids_from_dev_or_test: set[str],
    audit_case_records: Sequence[dict[str, Any]],
    allow_threshold_sweep: bool = False,
) -> dict[str, Any]:
    """Execute one locked independent audit on a single preselected policy (T39, T40, T44)."""
    if allow_threshold_sweep:
        raise ValueError("Threshold selection or recalibration on audit data is strictly forbidden (T44)")
    if len(requested_policies) != 1 or requested_policies[0] != selected_policy:
        raise ValueError(
            f"Locked audit accepts exactly one preselected policy ({selected_policy!r}); "
            f"got {list(requested_policies)!r} (T44)"
        )

    if not audit_case_records or not policy_hash:
        raise ValueError("Missing audit cases or policy hash")
    for field in ("case_id", "base_id"):
        if len({r.get(field) for r in audit_case_records if r.get(field)}) != len(audit_case_records):
            raise ValueError(f"Missing or duplicate audit {field}")
    if any(r["status"] not in ("review", "abstain", "accept") or type(r["correct"]) is not bool
           for r in audit_case_records):
        raise ValueError("Invalid audit decision")
    # Check split leakage (T39)
    audit_ids = {str(r["case_id"]) for r in audit_case_records} | {
        str(r["base_id"]) for r in audit_case_records if "base_id" in r
    }
    collisions = sorted(audit_ids & seen_ids_from_dev_or_test)
    if collisions:
        raise ValueError(f"Audit partition collision with prior splits: {collisions[:10]}")

    n = len(audit_case_records)
    c = sum(1 for r in audit_case_records if r["status"] == "accept" and r["correct"])
    w = sum(1 for r in audit_case_records if r["status"] == "accept" and not r["correct"])
    r_cnt = sum(1 for r in audit_case_records if r["status"] == "review")
    u_cnt = sum(1 for r in audit_case_records if r["status"] == "abstain")
    a = c + w
    assert a + r_cnt + u_cnt == n

    ub95 = upper_error_95(w, a)
    return {
        "selected_policy": selected_policy,
        "policy_hash": policy_hash,
        "population": population_name,
        "independence_assumption": independence_assumption,
        "N": n,
        "correct_yield": c / n,
        "technical_failures": sum(r["status"] == "review" and r.get("reason_code") == "TECHNICAL_FAILURE"
                                  for r in audit_case_records),
        "silent_errors_per_100": 100 * w / n,
        "human_followup": (r_cnt + u_cnt) / n,
        "C": c,
        "W": w,
        "A": a,
        "R": r_cnt,
        "U": u_cnt,
        "accepted_accuracy": (c / a) if a > 0 else None,
        "accepted_error": (w / a) if a > 0 else None,
        "coverage": (a / n) if n > 0 else None,
        "review_share": (r_cnt / n) if n > 0 else None,
        "abstention_share": (u_cnt / n) if n > 0 else None,
        "upper_error_95_unrounded": ub95,
        "below_1pct_at_95_confidence": (ub95 is not None and ub95 < 0.01),
    }
