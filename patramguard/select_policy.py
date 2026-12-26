"""Frozen policy selection on the separate 200-page comparison split."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from patramguard.archive import RunArchiver, sha256_json
from patramguard.contracts import Policy

CANDIDATE_ORDER: tuple[Policy, ...] = ("B3", "B3E", "B3R", "B3ER")


def select_preferred_policy(
    policy_summaries: dict[str, dict[str, Any]],
    *,
    max_coverage_drop: float = 0.05,
) -> dict[str, Any]:
    """Apply the predeclared selection rule on the 200-page compare split.

    - Keep B3 as the control.
    - An extension qualifies only if it strictly reduces wrong approvals (W < W_b3)
      with coverage drop <= 5 percentage points vs B3.
    - Prefer fewer wrong approvals; break ties by higher C, then fewer standalone model calls.
    - If B3 has W == 0 or no extension qualifies, retain B3.
    """
    if "B3" not in policy_summaries:
        raise ValueError("Policy comparison requires B3 summary as the control")
    b3 = policy_summaries["B3"]
    w_b3 = int(b3["W"])
    cov_b3 = float(b3["coverage"])

    if w_b3 == 0:
        return {
            "selected_policy": "B3",
            "reason": "B3 had 0 wrong approvals on the comparison split; no evidence of gain from extensions",
            "b3_control": b3,
            "candidates": policy_summaries,
            "rejected_policies": {
                p: "No error reduction possible (B3 W=0)"
                for p in policy_summaries
                if p != "B3"
            },
        }

    qualifying: list[tuple[str, dict[str, Any]]] = []
    rejected: dict[str, str] = {}

    for pol in ("B3E", "B3R", "B3ER"):
        if pol not in policy_summaries:
            rejected[pol] = "Policy unavailable or not evaluated"
            continue
        s = policy_summaries[pol]
        if not s.get("available", True):
            rejected[pol] = str(s.get("unavailable_reason") or "Policy unavailable")
            continue
        w = int(s["W"])
        cov = float(s["coverage"])
        cov_drop = cov_b3 - cov
        if w >= w_b3:
            rejected[pol] = f"Did not reduce wrong approvals (W={w} vs B3 W={w_b3})"
            continue
        if cov_drop > max_coverage_drop + 1e-12:
            rejected[pol] = (
                f"Coverage drop {cov_drop * 100:.2f}pp exceeded limit {max_coverage_drop * 100:.2f}pp"
            )
            continue
        qualifying.append((pol, s))

    if not qualifying:
        return {
            "selected_policy": "B3",
            "reason": "No extension met both strict wrong-approval reduction and <=5pp coverage loss",
            "b3_control": b3,
            "candidates": policy_summaries,
            "rejected_policies": rejected,
        }

    # Lower W -> higher C -> fewer avg standalone calls
    qualifying.sort(
        key=lambda item: (
            int(item[1]["W"]),
            -int(item[1]["C"]),
            float(item[1].get("standalone_calls_per_page", 99.0)),
        )
    )
    winner, winner_stats = qualifying[0]
    for pol, _ in qualifying[1:]:
        rejected[pol] = f"Outranked by {winner} on predeclared tie-break criteria"

    return {
        "selected_policy": winner,
        "reason": (
            f"Selected {winner}: reduced wrong approvals from {w_b3} to {winner_stats['W']} "
            f"with coverage {winner_stats['coverage'] * 100:.2f}% (vs B3 {cov_b3 * 100:.2f}%)"
        ),
        "b3_control": b3,
        "candidates": policy_summaries,
        "rejected_policies": rejected,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Select preferred policy on compare split")
    parser.add_argument("--config", required=True)
    parser.add_argument("--split", default="compare")
    parser.add_argument("--summary", required=False, help="JSON mapping policy -> summary counts")
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    if args.split != "compare":
        print("Error: select_policy may ONLY run on the 'compare' split (never audit/test).", file=sys.stderr)
        return 2
    if not args.summary or not Path(args.summary).exists():
        print("Missing --summary JSON from compare split evaluation.", file=sys.stderr)
        return 2

    with RunArchiver(stage="select", tag=args.split, reader="patram", scientific_status="dev") as run:
        return _select(args, run)


def _select(args, archiver):
    from patramguard.integrity import validate_split_inputs, validate_development, put_new
    cfg = json.loads(Path(args.config).read_text())
    archiver.configure(Path(args.config), cfg)
    validate_development(cfg)
    payload = json.loads(Path(args.summary).read_text(encoding="utf-8"))
    if payload.get("split") != "compare":
        raise ValueError("A comparison summary with per-case split membership is required")
    validate_split_inputs(cfg, "compare", payload["cases"])
    summaries = payload["summaries"]
    if any(s.get("available", True) and s.get("N") != len(payload["cases"]) for s in summaries.values()):
        raise ValueError("Comparison population mismatch")
    result = select_preferred_policy(summaries)
    result["selection_hash"] = sha256_json(result)

    out_path = Path(args.out) if args.out else Path("work") / archiver.run_id / "selection.json"
    put_new(out_path, result)
    archiver.copy_into_artifacts(out_path)
    archiver.finalize(
        exit_code=0,
        run_status="complete",
        metrics=result,
        note=result["reason"],
        log_milestone=True,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
