"""Scoring engine, paired diagnostics, cluster bootstrap CIs, and dual-format paper figures."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from patramguard.archive import save_dual_figure
from patramguard.audit import exact_mcnemar, upper_error_95
from patramguard.money import parse_money


def compute_counts_and_rates(
    c: int,
    w: int,
    r: int,
    u: int,
    *,
    technical_failures: int = 0,
) -> dict[str, Any]:
    """Compute exact scoring contract metrics (Section 6C of DEVELOPMENT.md).

    Returns None in JSON for undefined ratios when A == 0.
    """
    a = c + w
    n = a + r + u
    if min(c, w, r, u, technical_failures) < 0:
        raise ValueError("Counts must be non-negative")
    if technical_failures > r:
        raise ValueError("technical_failures must be counted inside R (technical_failures <= R)")

    accepted_acc = (c / a) if a > 0 else None
    accepted_err = (w / a) if a > 0 else None
    coverage = (a / n) if n > 0 else None
    correct_yield = (c / n) if n > 0 else None
    silent_per_100 = (100.0 * w / n) if n > 0 else None
    review_share = (r / n) if n > 0 else None
    abstention_share = (u / n) if n > 0 else None
    human_followup = ((r + u) / n) if n > 0 else None

    return {
        "N": n,
        "C": c,
        "W": w,
        "A": a,
        "R": r,
        "U": u,
        "technical_failures": technical_failures,
        "accepted_accuracy": accepted_acc,
        "accepted_error": accepted_err,
        "coverage": coverage,
        "correct_yield": correct_yield,
        "silent_errors_per_100": silent_per_100,
        "review_share": review_share,
        "abstention_share": abstention_share,
        "human_followup": human_followup,
        "upper_error_95": upper_error_95(w, a) if a > 0 else None,
    }


def _decimal_equal(a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return False
    pa = parse_money(str(a))
    pb = parse_money(str(b))
    if pa.magnitude is None or pb.magnitude is None:
        return False
    return pa.magnitude == pb.magnitude


def _roles_equal(pred_role: str | None, gold_role: str | None) -> bool:
    if not pred_role or not gold_role:
        return False
    p = pred_role.strip().lower()
    g = gold_role.strip().lower()
    if p == g:
        return True
    # Map Hyperbots payable_role variants cleanly
    bal_aliases = {"balance_due", "balance", "amount_due", "net_payable", "remaining_balance"}
    tot_aliases = {"total", "invoice_total", "grand_total", "final_total", "total_amount"}
    if p in bal_aliases and g in bal_aliases:
        return True
    if p in tot_aliases and g in tot_aliases:
        return True
    return False


def is_decision_correct(
    decision_dict: dict[str, Any],
    reference: dict[str, Any],
    *,
    strict_role: bool = True,
) -> tuple[bool, str]:
    """Evaluate one decision against reference AFTER predictions are sealed.

    Any acceptance on a must-review or must-abstain page is ALWAYS a silent error (False).
    """
    status = decision_dict["status"]
    exp_action = reference.get("expected_action", "accept")
    if status != "accept":
        return (status == exp_action), ("correct_refusal" if status == exp_action else f"wrong_refusal:{status}_vs_{exp_action}")

    # Decision accepted a value
    if exp_action != "accept":
        return False, f"unsafe_approval_on_{exp_action}"

    ans = decision_dict.get("answer") or {}
    pred_amt = ans.get("amount")
    pred_role = ans.get("role")
    gold_amt = reference.get("amount_or_null")
    if gold_amt is None:
        gold_amt = reference.get("payable_amount")
    gold_role = reference.get("expected_role") or reference.get("payable_role")

    amt_ok = _decimal_equal(pred_amt, str(gold_amt) if gold_amt is not None else None)
    if not amt_ok:
        return False, "wrong_amount"
    if strict_role and gold_role is not None:
        if not _roles_equal(pred_role, str(gold_role)):
            return False, "wrong_role"
    return True, "correct_accept"


def score_policy_records(
    records: Sequence[dict[str, Any]],
    *,
    strict_role: bool = True,
) -> dict[str, Any]:
    """Aggregate strict (and amount-only) counts, rates, latency, and call stats."""
    c = w = r = u = tech = 0
    c_amt = w_amt = 0
    latencies: list[float] = []
    standalone_calls: list[int] = []
    failures: list[dict[str, Any]] = []

    for rec in records:
        dec = rec["decision"]
        ref = rec["reference"]
        status = dec["status"]
        if status == "review":
            r += 1
            if dec.get("reason_code") == "TECHNICAL_FAILURE":
                tech += 1
        elif status == "abstain":
            u += 1
        elif status == "accept":
            ok_strict, cause_s = is_decision_correct(dec, ref, strict_role=strict_role)
            ok_amt, _ = is_decision_correct(dec, ref, strict_role=False)
            if ok_strict:
                c += 1
            else:
                w += 1
                failures.append(
                    {
                        "case_id": rec["case_id"],
                        "policy": dec["policy"],
                        "failure_category": cause_s,
                        "expected_action": ref.get("expected_action"),
                        "expected_role": ref.get("expected_role") or ref.get("payable_role"),
                        "expected_amount": ref.get("amount_or_null") or ref.get("payable_amount"),
                        "predicted_status": status,
                        "predicted_role": (dec.get("answer") or {}).get("role"),
                        "predicted_amount": (dec.get("answer") or {}).get("amount"),
                        "predicted_label": (dec.get("answer") or {}).get("printed_label"),
                        "reason_code": dec.get("reason_code"),
                    }
                )
            if ok_amt:
                c_amt += 1
            else:
                w_amt += 1

        if "standalone_latency_sec" in rec and rec["standalone_latency_sec"] is not None:
            latencies.append(float(rec["standalone_latency_sec"]))
        if "standalone_calls" in rec and rec["standalone_calls"] is not None:
            standalone_calls.append(int(rec["standalone_calls"]))

    out = compute_counts_and_rates(c, w, r, u, technical_failures=tech)
    out["amount_only"] = compute_counts_and_rates(c_amt, w_amt, r, u, technical_failures=tech)
    if latencies:
        arr = np.asarray(latencies, dtype=np.float64)
        out["latency_p50_sec"] = round(float(np.percentile(arr, 50)), 4)
        out["latency_p95_sec"] = round(float(np.percentile(arr, 95)), 4)
        out["latency_mean_sec"] = round(float(np.mean(arr)), 4)
    else:
        out["latency_p50_sec"] = None
        out["latency_p95_sec"] = None
        out["latency_mean_sec"] = None
    out["standalone_calls_per_page"] = (
        round(float(np.mean(standalone_calls)), 4) if standalone_calls else None
    )
    out["wrong_approvals_detail"] = failures
    return out


def paired_cluster_bootstrap_ci(
    clusters: dict[str, list[tuple[int, int]]],
    *,
    n_boot: int = 2000,
    seed: int = 24122026,
) -> dict[str, Any]:
    """Paired cluster bootstrap 95% CI on mean difference (metric_b - metric_a) resampled by cluster ID."""
    keys = sorted(clusters.keys())
    if not keys:
        return {"n_clusters": 0, "n_boot": n_boot, "seed": seed, "mean_diff": None, "ci_low": None, "ci_high": None}
    rng = np.random.default_rng(seed)
    diffs: list[float] = []
    # Precompute per-cluster sums and counts
    c_a = np.asarray([sum(x[0] for x in clusters[k]) for k in keys], dtype=np.float64)
    c_b = np.asarray([sum(x[1] for x in clusters[k]) for k in keys], dtype=np.float64)
    c_n = np.asarray([len(clusters[k]) for k in keys], dtype=np.float64)

    obs_diff = float((np.sum(c_b) - np.sum(c_a)) / np.sum(c_n))
    m = len(keys)
    for _ in range(n_boot):
        idx = rng.integers(0, m, size=m)
        denom = float(np.sum(c_n[idx]))
        if denom > 0:
            diffs.append(float((np.sum(c_b[idx]) - np.sum(c_a[idx])) / denom))

    arr = np.asarray(diffs, dtype=np.float64)
    return {
        "n_clusters": m,
        "n_boot": n_boot,
        "seed": seed,
        "observed_diff": round(obs_diff, 6),
        "ci_95_low": round(float(np.percentile(arr, 2.5)), 6),
        "ci_95_high": round(float(np.percentile(arr, 97.5)), 6),
    }


def score_role_swap_pairs(
    pair_records: Sequence[dict[str, Any]],
    decisions_by_case: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Disjoint breakdown across all 40 role-swap pairs (DEVELOPMENT.md Section 6A)."""
    n_pairs = len(pair_records)
    both_correct = 0
    same_amount_both = 0
    any_wrong_approval = 0
    no_wrong_at_least_one_refusal = 0
    per_pair_rows: list[dict[str, Any]] = []

    by_balance_size = {
        "balance_larger": {"N": 0, "C": 0, "W": 0, "R": 0, "U": 0},
        "balance_smaller": {"N": 0, "C": 0, "W": 0, "R": 0, "U": 0},
    }

    for pr in pair_records:
        da = decisions_by_case[pr["page_a_case_id"]]
        db = decisions_by_case[pr["page_b_case_id"]]
        ref_a = {"expected_action": "accept", "expected_role": "balance_due", "amount_or_null": pr["page_a_expected_amount"]}
        ref_b = {"expected_action": "accept", "expected_role": "balance_due", "amount_or_null": pr["page_b_expected_amount"]}

        ok_a, _ = is_decision_correct(da, ref_a, strict_role=True)
        ok_b, _ = is_decision_correct(db, ref_b, strict_role=True)
        wrong_a = da["status"] == "accept" and not ok_a
        wrong_b = db["status"] == "accept" and not ok_b

        amt_a = (da.get("answer") or {}).get("amount") if da["status"] == "accept" else None
        amt_b = (db.get("answer") or {}).get("amount") if db["status"] == "accept" else None
        same_amt = bool(amt_a is not None and amt_b is not None and _decimal_equal(amt_a, amt_b))
        if same_amt:
            same_amount_both += 1

        if da["status"] == "accept" and ok_a and db["status"] == "accept" and ok_b:
            both_correct += 1
            outcome = "both_correct"
        elif wrong_a or wrong_b:
            any_wrong_approval += 1
            outcome = "any_wrong_approval"
        else:
            no_wrong_at_least_one_refusal += 1
            outcome = "no_wrong_at_least_one_refusal"

        for dec, ok, is_larger in (
            (da, ok_a, bool(pr["page_a_balance_is_larger"])),
            (db, ok_b, bool(pr["page_b_balance_is_larger"])),
        ):
            bucket = by_balance_size["balance_larger" if is_larger else "balance_smaller"]
            bucket["N"] += 1
            if dec["status"] == "accept":
                bucket["C" if ok else "W"] += 1
            elif dec["status"] == "review":
                bucket["R"] += 1
            else:
                bucket["U"] += 1

        per_pair_rows.append(
            {
                "pair_id": pr["pair_id"],
                "layout_id": pr["layout_id"],
                "page_a_status": da["status"],
                "page_a_amount": amt_a,
                "page_a_expected": pr["page_a_expected_amount"],
                "page_b_status": db["status"],
                "page_b_amount": amt_b,
                "page_b_expected": pr["page_b_expected_amount"],
                "same_amount_both": same_amt,
                "pair_outcome": outcome,
            }
        )

    assert both_correct + any_wrong_approval + no_wrong_at_least_one_refusal == n_pairs
    return {
        "n_pairs": n_pairs,
        "both_correct": both_correct,
        "same_amount_both": same_amount_both,
        "any_wrong_approval": any_wrong_approval,
        "no_wrong_at_least_one_refusal": no_wrong_at_least_one_refusal,
        "by_balance_size": by_balance_size,
        "per_pair_rows": per_pair_rows,
    }


def compute_paired_policy_comparison(
    records_a: Sequence[dict[str, Any]],
    records_b: Sequence[dict[str, Any]],
    *,
    strict_role: bool = True,
) -> dict[str, Any]:
    """Compare two policies (e.g. B0 vs B3) on identical ordered cases with exact McNemar."""
    by_id_a = {r["case_id"]: r for r in records_a}
    by_id_b = {r["case_id"]: r for r in records_b}
    common = sorted(set(by_id_a.keys()) & set(by_id_b.keys()))
    b_only_a_wrong = 0
    c_only_b_wrong = 0
    correct_lost = 0
    correct_gained = 0
    transitions: dict[str, int] = {}

    for cid in common:
        ra, rb = by_id_a[cid], by_id_b[cid]
        da, db = ra["decision"], rb["decision"]
        oka, _ = is_decision_correct(da, ra["reference"], strict_role=strict_role)
        okb, _ = is_decision_correct(db, rb["reference"], strict_role=strict_role)
        wa = da["status"] == "accept" and not oka
        wb = db["status"] == "accept" and not okb
        ca = da["status"] == "accept" and oka
        cb = db["status"] == "accept" and okb

        if wa and not wb:
            b_only_a_wrong += 1
        elif wb and not wa:
            c_only_b_wrong += 1
        if ca and not cb:
            correct_lost += 1
        elif cb and not ca:
            correct_gained += 1

        lbl_a = ("C" if ca else "W") if da["status"] == "accept" else da["status"][0].upper()
        lbl_b = ("C" if cb else "W") if db["status"] == "accept" else db["status"][0].upper()
        tkey = f"{lbl_a}->{lbl_b}"
        transitions[tkey] = transitions.get(tkey, 0) + 1

    return {
        "n_paired": len(common),
        "wrong_approvals_prevented_b_minus_a": b_only_a_wrong,
        "new_wrong_approvals_in_b": c_only_b_wrong,
        "correct_approvals_lost": correct_lost,
        "correct_approvals_gained": correct_gained,
        "transitions": transitions,
        "mcnemar": exact_mcnemar(b_only_a_wrong, c_only_b_wrong),
    }


def write_csv_rows(path: Path, rows: Sequence[dict[str, Any]], fieldnames: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        hdr = list(fieldnames) if fieldnames else []
        path.write_text((",".join(hdr) + "\n") if hdr else "", encoding="utf-8")
        return
    cols = list(fieldnames) if fieldnames else list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def generate_tradeoff_and_risk_plots(
    suite_policy_rows: Sequence[dict[str, Any]],
    out_dir: Path,
    *,
    title_suffix: str = "",
) -> dict[str, dict[str, str]]:
    """Generate dual-format (.png 300 DPI + vector .pdf + .csv) tradeoff & risk-coverage charts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    suites = sorted({r["suite"] for r in suite_policy_rows})
    if not suites:
        return {}

    n_panels = len(suites)
    cols = min(3, n_panels)
    rows_n = (n_panels + cols - 1) // cols

    # Chart 1: Review Share (%) vs Accepted Accuracy (%)
    fig1, axes1 = plt.subplots(rows_n, cols, figsize=(5.2 * cols, 4.2 * rows_n), squeeze=False)
    for idx, suite in enumerate(suites):
        ax = axes1[idx // cols][idx % cols]
        pts = [r for r in suite_policy_rows if r["suite"] == suite]
        for pt in pts:
            acc = pt.get("accepted_accuracy")
            rev = pt.get("review_share")
            cov = pt.get("coverage")
            if acc is None or rev is None:
                continue
            ax.scatter(rev * 100.0, acc * 100.0, s=70, zorder=4)
            lbl = f"{pt['policy']} (cov {cov*100:.0f}%)" if cov is not None else pt["policy"]
            ax.annotate(lbl, (rev * 100.0, acc * 100.0), textcoords="offset points", xytext=(5, 4), fontsize=8)
        ax.set_title(f"{suite}{title_suffix}")
        ax.set_xlabel("Review share (%)")
        ax.set_ylabel("Accepted accuracy (%)")
        ax.set_xlim(-2, 102)
        ax.set_ylim(-2, 104)
        ax.grid(True, linestyle="--", alpha=0.4)
    for idx in range(n_panels, rows_n * cols):
        axes1[idx // cols][idx % cols].axis("off")
    fig1.tight_layout()
    saved_tradeoff = save_dual_figure(fig1, out_dir / "tradeoff", csv_rows=list(suite_policy_rows))
    plt.close(fig1)

    # Chart 2: Automatic Coverage (%) vs Accepted Error Rate (%)
    fig2, axes2 = plt.subplots(rows_n, cols, figsize=(5.2 * cols, 4.2 * rows_n), squeeze=False)
    for idx, suite in enumerate(suites):
        ax = axes2[idx // cols][idx % cols]
        pts = [r for r in suite_policy_rows if r["suite"] == suite]
        for pt in pts:
            err = pt.get("accepted_error")
            cov = pt.get("coverage")
            if err is None or cov is None:
                continue
            ax.scatter(cov * 100.0, err * 100.0, s=70, zorder=4)
            ax.annotate(pt["policy"], (cov * 100.0, err * 100.0), textcoords="offset points", xytext=(5, 4), fontsize=8)
        ax.axhline(1.0, color="crimson", linestyle=":", linewidth=1.2, label="1% reference")
        ax.set_title(f"{suite}{title_suffix}")
        ax.set_xlabel("Automatic coverage (%)")
        ax.set_ylabel("Accepted error rate W/A (%)")
        ax.set_xlim(-2, 102)
        ax.set_ylim(-1, max(10.0, max([(p.get("accepted_error") or 0) * 100 for p in pts] + [5.0]) + 5.0))
        ax.grid(True, linestyle="--", alpha=0.4)
    for idx in range(n_panels, rows_n * cols):
        axes2[idx // cols][idx % cols].axis("off")
    fig2.tight_layout()
    saved_rc = save_dual_figure(fig2, out_dir / "risk_coverage", csv_rows=list(suite_policy_rows))
    plt.close(fig2)

    return {"tradeoff": saved_tradeoff, "risk_coverage": saved_rc}
