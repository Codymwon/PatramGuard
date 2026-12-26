"""B3R residual risk ranker: fit-only L2 logistic regression, sharpness baseline, and curve sweeps."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PIL import Image

from patramguard.archive import RunArchiver, sha256_json
from patramguard.contracts import Decision, DirectRead, RiskResult, RowRead
from patramguard.money import parse_money

SHARPNESS_PREPROC_VERSION = "gray1024_laplacian_var_v1"
MIN_CLASS_COUNT = 30
DEFAULT_SEED = 24122026

BASE_FEATURE_NAMES = [
    "num_rows",
    "num_alternative_numeric_rows",
    "repeated_target_value_count",
    "raw_punctuation_diff",
    "has_arithmetic_support",
    "reconciled_operands",
    "is_balance_due_role",
    "image_sharpness",
]
TOKEN_FEATURE_NAMES = [
    "token_logprob_mean",
    "token_logprob_min",
]


def compute_sharpness(image: Image.Image) -> float:
    """Deterministic variance of Laplacian on fixed-size (max side 1024) greyscale image."""
    gray = image.convert("L")
    w, h = gray.size
    max_side = max(w, h)
    if max_side != 1024 and max_side > 0:
        scale = 1024.0 / float(max_side)
        nw = max(3, int(round(w * scale)))
        nh = max(3, int(round(h * scale)))
        gray = gray.resize((nw, nh), Image.Resampling.BICUBIC)
    arr = np.asarray(gray, dtype=np.float64)
    if arr.shape[0] < 3 or arr.shape[1] < 3:
        return 0.0
    lap = (
        arr[:-2, 1:-1]
        + arr[2:, 1:-1]
        + arr[1:-1, :-2]
        + arr[1:-1, 2:]
        - 4.0 * arr[1:-1, 1:-1]
    )
    return float(np.var(lap))


def extract_risk_features(
    image: Image.Image,
    direct: DirectRead,
    rows: RowRead | None,
    b3: Decision,
    token_stats: dict[str, Any] | None = None,
    *,
    include_token_features: bool = False,
) -> dict[str, float | None]:
    """Extract strictly pixel + verifier features for B3-accepted invoices (zero gold/ID leakage)."""
    target_mag = parse_money(b3.answer.amount).magnitude if b3.answer else None
    row_list = rows.rows if rows is not None else []
    parsed_vals = []
    matched_raw_texts: list[str] = []
    for r in row_list:
        if r.legible and r.value_text:
            pm = parse_money(r.value_text)
            if pm.magnitude is not None:
                parsed_vals.append(pm.magnitude)
                if target_mag is not None and pm.magnitude == target_mag:
                    matched_raw_texts.append(r.value_text.strip())

    alt_distinct = len({v for v in parsed_vals if v != target_mag})
    repeated_target = sum(1 for v in parsed_vals if v == target_mag)
    direct_raw = (direct.value_text or "").strip()
    punct_diff = 0.0
    if direct_raw and matched_raw_texts:
        punct_diff = 0.0 if any(t == direct_raw for t in matched_raw_texts) else 1.0

    obs = b3.checks.observed or {}
    operands = float(obs.get("eq_b_operands") or obs.get("eq_a_operands") or 0.0)
    feats: dict[str, float | None] = {
        "num_rows": float(len(row_list)),
        "num_alternative_numeric_rows": float(alt_distinct),
        "repeated_target_value_count": float(repeated_target),
        "raw_punctuation_diff": punct_diff,
        "has_arithmetic_support": 1.0 if b3.checks.arithmetic == "pass" else 0.0,
        "reconciled_operands": operands,
        "is_balance_due_role": 1.0 if (b3.answer and b3.answer.role == "balance_due") else 0.0,
        "image_sharpness": compute_sharpness(image),
    }
    if include_token_features:
        d_stats = (token_stats or {}).get("direct", {})
        lp_mean = d_stats.get("aligned_amount_logprob_mean")
        lp_min = d_stats.get("aligned_amount_logprob_min")
        feats["token_logprob_mean"] = float(lp_mean) if lp_mean is not None else None
        feats["token_logprob_min"] = float(lp_min) if lp_min is not None else None
    return feats


@dataclass
class RiskModelArtifact:
    """Data-only deterministic L2 logistic regression artifact with integrity checksum."""

    available: bool
    unavailable_reason: str | None
    include_token_features: bool
    feature_names: list[str]
    expanded_columns: list[str]
    medians: dict[str, float]
    means: list[float]
    scales: list[float]
    coefficients: list[float]
    intercept: float
    seed: int
    fit_manifest_hash: str
    n_fit_total: int
    n_fit_wrong: int
    n_fit_correct: int
    sharpness_version: str = SHARPNESS_PREPROC_VERSION
    model_hash: str = ""

    def compute_hash(self) -> str:
        payload = self.to_dict(include_hash=False)
        return sha256_json(payload)

    def to_dict(self, include_hash: bool = True) -> dict[str, Any]:
        d = {
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "include_token_features": self.include_token_features,
            "feature_names": self.feature_names,
            "expanded_columns": self.expanded_columns,
            "medians": self.medians,
            "means": self.means,
            "scales": self.scales,
            "coefficients": self.coefficients,
            "intercept": self.intercept,
            "seed": self.seed,
            "fit_manifest_hash": self.fit_manifest_hash,
            "n_fit_total": self.n_fit_total,
            "n_fit_wrong": self.n_fit_wrong,
            "n_fit_correct": self.n_fit_correct,
            "sharpness_version": self.sharpness_version,
        }
        if include_hash:
            d["model_hash"] = self.model_hash or sha256_json(d)
        return d

    def save(self, path: Path) -> None:
        self.model_hash = self.compute_hash()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(True), indent=2, sort_keys=True) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "RiskModelArtifact":
        data = json.loads(path.read_text(encoding="utf-8"))
        stored_hash = data.pop("model_hash", "")
        art = cls(**data, model_hash=stored_hash)
        expected = art.compute_hash()
        if not stored_hash or stored_hash != expected:
            raise ValueError(f"Corrupt risk model artifact checksum at {path}: {stored_hash} != {expected}")
        art.model_hash = expected
        return art

    def _vectorize_one(self, feats: dict[str, float | None]) -> np.ndarray:
        vals: list[float] = []
        for col in self.expanded_columns:
            if col.endswith("__isnan"):
                base = col[: -len("__isnan")]
                raw = feats.get(base)
                vals.append(1.0 if (raw is None or math.isnan(float(raw))) else 0.0)
            else:
                raw = feats.get(col)
                if raw is None or math.isnan(float(raw)):
                    vals.append(float(self.medians[col]))
                else:
                    vals.append(float(raw))
        arr = np.asarray(vals, dtype=np.float64)
        means = np.asarray(self.means, dtype=np.float64)
        scales = np.asarray(self.scales, dtype=np.float64)
        return (arr - means) / scales

    def score_features(self, feats: dict[str, float | None]) -> float | None:
        if not self.available or not self.expanded_columns:
            return None
        z = float(np.dot(self._vectorize_one(feats), np.asarray(self.coefficients, dtype=np.float64)) + self.intercept)
        z = max(-500.0, min(500.0, z))
        return float(1.0 / (1.0 + math.exp(-z)))

    def required_score(self, features):
        score = self.score_features(features)
        if score is None or not math.isfinite(score):
            raise ValueError("Risk score unavailable")
        return score

    def score_case(
        self,
        image: Image.Image,
        direct: DirectRead,
        rows: RowRead | None,
        b3: Decision,
        token_stats: dict[str, Any] | None = None,
    ) -> RiskResult:
        if not self.available:
            return RiskResult(
                task=b3.task,
                trace_hash=b3.trace_hash,
                available=False,
                risk_score=None,
                passed=False,
                reason_code="RISK_UNAVAILABLE",
                model_hash=self.model_hash,
            )
        feats = extract_risk_features(
            image,
            direct,
            rows,
            b3,
            token_stats=token_stats,
            include_token_features=self.include_token_features,
        )
        score = self.score_features(feats)
        if score is None or math.isnan(score):
            return RiskResult(
                task=b3.task,
                trace_hash=b3.trace_hash,
                available=False,
                risk_score=None,
                passed=False,
                reason_code="RISK_UNAVAILABLE",
                model_hash=self.model_hash,
                features=feats,
            )
        return RiskResult(
            task=b3.task,
            trace_hash=b3.trace_hash,
            available=True,
            risk_score=round(score, 8),
            passed=True,
            reason_code="RISK_SCORED",
            model_hash=self.model_hash,
            features=feats,
        )


def fit_risk_model(
    feature_dicts: Sequence[dict[str, float | None]],
    labels: Sequence[int],
    *,
    fit_manifest_hash: str,
    include_token_features: bool = False,
    seed: int = DEFAULT_SEED,
    min_class_count: int = MIN_CLASS_COUNT,
    c_reg: float = 1.0,
) -> RiskModelArtifact:
    """Fit L2-regularized logistic regression strictly on B3-accepted fit partition (T37)."""
    if len(feature_dicts) != len(labels):
        raise ValueError("feature_dicts and labels must have identical length")
    y = np.asarray(labels, dtype=np.int64)
    n_wrong = int(np.sum(y == 1))
    n_correct = int(np.sum(y == 0))
    fnames = list(BASE_FEATURE_NAMES) + (list(TOKEN_FEATURE_NAMES) if include_token_features else [])

    if n_wrong < min_class_count or n_correct < min_class_count:
        art = RiskModelArtifact(
            available=False,
            unavailable_reason=(
                f"Insufficient B3-accepted fit classes: wrong={n_wrong}, correct={n_correct} "
                f"(required >= {min_class_count} each)"
            ),
            include_token_features=include_token_features,
            feature_names=fnames,
            expanded_columns=[],
            medians={},
            means=[],
            scales=[],
            coefficients=[],
            intercept=0.0,
            seed=seed,
            fit_manifest_hash=fit_manifest_hash,
            n_fit_total=len(labels),
            n_fit_wrong=n_wrong,
            n_fit_correct=n_correct,
        )
        art.model_hash = art.compute_hash()
        return art

    # Fit-only median imputation + missingness indicators + drop constant columns
    medians: dict[str, float] = {}
    cols_data: list[tuple[str, np.ndarray]] = []
    for name in fnames:
        raw_vals = [fd.get(name) for fd in feature_dicts]
        missing = np.asarray(
            [1.0 if (v is None or math.isnan(float(v))) else 0.0 for v in raw_vals],
            dtype=np.float64,
        )
        valid = [float(v) for v in raw_vals if v is not None and not math.isnan(float(v))]
        med = float(np.median(valid)) if valid else 0.0
        medians[name] = med
        filled = np.asarray(
            [med if (v is None or math.isnan(float(v))) else float(v) for v in raw_vals],
            dtype=np.float64,
        )
        if np.std(filled) > 1e-12:
            cols_data.append((name, filled))
        if np.std(missing) > 1e-12:
            cols_data.append((f"{name}__isnan", missing))

    if not cols_data:
        art = RiskModelArtifact(
            available=False,
            unavailable_reason="All candidate features were constant on the fit split",
            include_token_features=include_token_features,
            feature_names=fnames,
            expanded_columns=[],
            medians=medians,
            means=[],
            scales=[],
            coefficients=[],
            intercept=0.0,
            seed=seed,
            fit_manifest_hash=fit_manifest_hash,
            n_fit_total=len(labels),
            n_fit_wrong=n_wrong,
            n_fit_correct=n_correct,
        )
        art.model_hash = art.compute_hash()
        return art

    expanded_cols = [c[0] for c in cols_data]
    X_raw = np.column_stack([c[1] for c in cols_data])
    means = np.mean(X_raw, axis=0)
    scales = np.std(X_raw, axis=0)
    scales = np.where(scales < 1e-12, 1.0, scales)
    X_std = (X_raw - means) / scales

    from sklearn.linear_model import LogisticRegression

    clf = LogisticRegression(C=c_reg, solver="lbfgs", max_iter=1000, random_state=seed)
    clf.fit(X_std, y)

    art = RiskModelArtifact(
        available=True,
        unavailable_reason=None,
        include_token_features=include_token_features,
        feature_names=fnames,
        expanded_columns=expanded_cols,
        medians=medians,
        means=[float(x) for x in means.tolist()],
        scales=[float(x) for x in scales.tolist()],
        coefficients=[float(x) for x in clf.coef_[0].tolist()],
        intercept=float(clf.intercept_[0]),
        seed=seed,
        fit_manifest_hash=fit_manifest_hash,
        n_fit_total=len(labels),
        n_fit_wrong=n_wrong,
        n_fit_correct=n_correct,
    )
    art.model_hash = art.compute_hash()
    return art


def sweep_risk_curve(
    scores: Sequence[float],
    is_wrong: Sequence[int],
    *,
    total_n: int,
    base_r: int,
    base_u: int,
) -> list[dict[str, Any]]:
    """Sweep distinct risk scores as tied groups from retaining none to retaining all (T36).

    Rejecting a B3-accepted case increments R by 1 and leaves U unchanged.
    Includes uniform-retention random expectation k * W_base / A_base.
    """
    if len(scores) != len(is_wrong):
        raise ValueError("scores and is_wrong must have equal length")
    a_base = len(scores)
    w_base = sum(int(w) for w in is_wrong)
    if a_base + base_r + base_u != total_n:
        raise ValueError(f"Counts mismatch: A={a_base}, R={base_r}, U={base_u}, N={total_n}")

    distinct_thresholds = sorted(set(float(s) for s in scores))
    # Prepend -inf sentinel for retaining NONE (A=0)
    sweep_points: list[float | None] = [None] + distinct_thresholds
    curve: list[dict[str, Any]] = []

    for thr in sweep_points:
        if thr is None:
            retained_idx: list[int] = []
        else:
            retained_idx = [i for i, s in enumerate(scores) if float(s) <= thr]
        k = len(retained_idx)
        w = sum(int(is_wrong[i]) for i in retained_idx)
        c = k - w
        added_r = a_base - k
        r_total = base_r + added_r
        u_total = base_u
        acc = (c / k) if k > 0 else None
        risk = (w / k) if k > 0 else None
        cov = (k / total_n) if total_n > 0 else 0.0
        rev_share = (r_total / total_n) if total_n > 0 else 0.0
        c_yield = (c / total_n) if total_n > 0 else 0.0
        rand_exp_w = (k * w_base / a_base) if a_base > 0 else None

        curve.append(
            {
                "threshold": thr,
                "N": total_n,
                "C": c,
                "W": w,
                "A": k,
                "R": r_total,
                "U": u_total,
                "accepted_accuracy": acc,
                "coverage": cov,
                "review_share": rev_share,
                "risk": risk,
                "correct_yield": c_yield,
                "random_expected_wrong": rand_exp_w,
            }
        )
    return curve


def select_operating_threshold(
    curve: Sequence[dict[str, Any]],
    *,
    b3_coverage: float,
    max_error: float = 0.01,
    max_coverage_drop: float = 0.05,
) -> dict[str, Any] | None:
    """Choose highest-coverage threshold on threshold split with W/A <= max_error and cov drop <= 5pp."""
    eligible: list[dict[str, Any]] = []
    for pt in curve:
        if pt["A"] <= 0 or pt["risk"] is None or pt["threshold"] is None:
            continue
        if pt["risk"] <= max_error and (b3_coverage - pt["coverage"]) <= (max_coverage_drop + 1e-12):
            eligible.append(pt)
    if not eligible:
        return None
    # Highest coverage; break ties by lower risk then higher threshold (retaining more safely)
    eligible.sort(key=lambda p: (-p["coverage"], p["risk"], -float(p["threshold"])))
    return eligible[0]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PatramGuard B3R risk ranker CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("fit", "threshold"):
        p = sub.add_parser(name)
        p.add_argument("--config", required=True, help="Path to config/dev.json")
        p.add_argument("--split", required=True, help="Split name (fit or threshold)")
        p.add_argument("--traces", required=False, help="Path to saved B3 trace JSONL for the split")
        p.add_argument("--out", required=False, help="New output artifact path")
        p.add_argument("--model", help="Fitted artifact for threshold selection")
    args = parser.parse_args(argv)
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"Config not found: {cfg_path}", file=sys.stderr)
        return 2
    if args.cmd == "fit" and args.split != "fit":
        print("Error: fit command may only run on the 'fit' split (T37).", file=sys.stderr)
        return 2
    if args.cmd == "threshold" and args.split != "threshold":
        print("Error: threshold command may only run on the 'threshold' split.", file=sys.stderr)
        return 2
    if not args.traces or not Path(args.traces).exists():
        print(
            f"Missing split trace file for '{args.split}'. Run real Patram inference on the "
            f"'{args.split}' split first and pass --traces <path>.",
            file=sys.stderr,
        )
        return 2

    archiver = RunArchiver(stage=args.cmd, tag=args.split, reader="patram", scientific_status="dev")
    with archiver:
        return _execute(args, cfg_path, archiver)


def _execute(args, cfg_path, archiver):
    from patramguard.integrity import checked_split, validate_split_inputs, validate_development
    cfg = json.loads(cfg_path.read_text())
    archiver.configure(cfg_path, cfg)
    validate_development(cfg)
    rows = [json.loads(ln) for ln in Path(args.traces).read_text(encoding="utf-8").splitlines() if ln.strip()]
    manifest_hash = validate_split_inputs(cfg, args.split, rows)
    archiver.accounting.counts["cached_trace_reuses"] = len(rows)
    out_path = Path(args.out) if args.out else Path("work") / archiver.run_id / f"{args.cmd}.json"
    if out_path.exists():
        raise FileExistsError("Choose a fresh output path")
    if args.cmd == "fit":
        accepted = [r for r in rows if r.get("b3_status") == "accept"]
        feats = [r["features"] for r in accepted]
        labels = [int(r["is_wrong"]) for r in accepted]
        art = fit_risk_model(feats, labels, fit_manifest_hash=manifest_hash)
        art.save(out_path)
        archiver.copy_into_artifacts(out_path)
        archiver.finalize(
            exit_code=0,
            run_status="complete" if art.available else "unavailable",
            metrics=art.to_dict(True),
            note=art.unavailable_reason or "Fitted B3R risk ranker",
            log_milestone=True,
        )
        print(json.dumps(art.to_dict(True), indent=2))
        return 0

    # threshold selection
    model_path = Path(args.model or cfg.get("risk_model_path") or "work/risk_model.json")
    art = RiskModelArtifact.load(model_path)
    if art.fit_manifest_hash != checked_split(cfg, "fit")["manifest_hash"]:
        raise ValueError("Risk model trained on another split")
    if not art.available:
        res = {"available": False, "reason": art.unavailable_reason, "selected_threshold": None}
        archiver.finalize(exit_code=0, run_status="unavailable", metrics=res, note="B3R unavailable", log_milestone=True)
        print(json.dumps(res, indent=2))
        return 0
    accepted = [r for r in rows if r.get("b3_status") == "accept"]
    base_r = sum(1 for r in rows if r.get("b3_status") == "review")
    base_u = sum(1 for r in rows if r.get("b3_status") == "abstain")
    scores = [art.required_score(r["features"]) for r in accepted]
    wrongs = [int(r["is_wrong"]) for r in accepted]
    curve = sweep_risk_curve(scores, wrongs, total_n=len(rows), base_r=base_r, base_u=base_u)
    b3_cov = len(accepted) / len(rows) if rows else 0.0
    chosen = select_operating_threshold(curve, b3_coverage=b3_cov)
    out = {
        "available": chosen is not None,
        "b3_coverage": b3_cov,
        "selected": chosen,
        "curve": curve,
        "model_hash": art.model_hash,
    }
    thr_path = out_path
    thr_path.parent.mkdir(parents=True, exist_ok=True)
    thr_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    archiver.copy_into_artifacts(thr_path)
    archiver.finalize(
        exit_code=0,
        run_status="complete" if chosen else "unavailable",
        metrics={"selected": chosen, "b3_coverage": b3_cov, "model_hash": art.model_hash},
        note="Threshold sweep completed",
        log_milestone=True,
    )
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
