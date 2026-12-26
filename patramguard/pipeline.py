"""Shared inference, parsing, timing, and multi-policy decision orchestration."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Sequence

from PIL.Image import Image

from patramguard.archive import sha256_json
from patramguard.contracts import (
    Decision,
    DirectFormat,
    DirectRead,
    EvidenceResult,
    FrozenPolicy,
    Policy,
    Reader,
    RiskResult,
    RowRead,
    RowsFormat,
    Task,
    parse_direct_response,
    parse_rows_response,
)
from patramguard.evidence import EvidenceSpec, run_evidence
from patramguard.readers.image_io import image_sha256, sanitize_pil_image
from patramguard.verify import decide, extend


@dataclass
class BaseReadTrace:
    """Cached Pass A + Pass B outputs and timing for a single (image, task) request."""

    image_hash: str
    task: Task
    trace_hash: str
    direct_raw: str | None
    rows_raw: str | None
    direct: DirectRead
    rows: RowRead | None
    latency_direct_sec: float
    latency_rows_sec: float
    retries_direct: int = 0
    retries_rows: int = 0
    raw_calls: int = 0
    token_stats: dict[str, Any] = field(default_factory=dict)
    stage_wall_sec: dict[str, float] = field(default_factory=dict)
    logprobs: dict[str, list[float] | None] = field(default_factory=dict)


def _call_with_one_retry(fn: Any, *args: Any, **kwargs: Any) -> tuple[str | None, float, int, str | None]:
    """Allow at most ONE identical retry for a transient runtime failure."""
    t0 = time.perf_counter()
    retries = 0
    last_err: str | None = None
    for attempt in range(2):
        try:
            res = fn(*args, **kwargs)
            return str(res), round(time.perf_counter() - t0, 4), retries, None
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt == 0:
                retries += 1
    return None, round(time.perf_counter() - t0, 4), retries, last_err


def run_base_reads(
    image: Image,
    task: Task,
    reader: Reader,
    *,
    direct_format: DirectFormat = "json",
    rows_format: RowsFormat = "json",
    need_rows: bool = True,
) -> BaseReadTrace:
    """Run Pass A and (optionally) Pass B in fresh isolated contexts on sanitized RGB pixels."""
    clean_img = sanitize_pil_image(image)
    img_hash = image_sha256(clean_img)

    raw_a, lat_a, ret_a, err_a = _call_with_one_retry(reader.direct, clean_img, task)
    raw_calls = 1 + ret_a
    if err_a is not None or raw_a is None:
        direct_read = DirectRead(
            state="unclear",
            role="unknown",
            parse_error=f"Runtime failure on Pass A: {err_a}",
            raw_format=direct_format,
        )
    else:
        direct_read = parse_direct_response(raw_a, task, fmt=direct_format)

    token_stats: dict[str, Any] = {}
    if direct_read.state == "found" and direct_read.value_text and hasattr(reader, "align_last_direct_substring"):
        reader.align_last_direct_substring(direct_read.value_text)
    last_cm = getattr(reader, "last_call_metrics", None)
    logprobs = {"direct": getattr(reader, "_last_gen_token_lps", None) if not err_a else None}
    if last_cm is not None and not err_a:
        if last_cm.truncated:
            direct_read.parse_error = "Truncated Pass A"
        token_stats["direct"] = {
            "input_tokens": last_cm.input_tokens,
            "output_tokens": last_cm.output_tokens,
            "truncated": last_cm.truncated,
            "aligned_amount_logprob_mean": last_cm.aligned_amount_logprob_mean,
            "aligned_amount_logprob_min": last_cm.aligned_amount_logprob_min,
            "token_scores_available": last_cm.token_scores_available,
        }

    raw_b: str | None = None
    lat_b = 0.0
    ret_b = 0
    row_read: RowRead | None = None
    if need_rows:
        raw_b, lat_b, ret_b, err_b = _call_with_one_retry(reader.rows, clean_img, task)
        raw_calls += 1 + ret_b
        if err_b is not None or raw_b is None:
            row_read = RowRead(
                rows=[],
                summary_cut_off=True,
                parse_error=f"Runtime failure on Pass B: {err_b}",
                raw_format=rows_format,
            )
        else:
            row_read = parse_rows_response(raw_b, fmt=rows_format)
        last_cm_b = getattr(reader, "last_call_metrics", None)
        if last_cm_b is not None and not err_b:
            logprobs["rows"] = getattr(reader, "_last_gen_token_lps", None)
            if last_cm_b.truncated:
                row_read.parse_error = "Truncated Pass B"
            token_stats["rows"] = {
                "input_tokens": last_cm_b.input_tokens,
                "output_tokens": last_cm_b.output_tokens,
                "truncated": last_cm_b.truncated,
            }

    trace_hash = sha256_json(
        {
            "image_hash": img_hash,
            "task": task,
            "direct": direct_read.model_dump(),
            "rows": row_read.model_dump() if row_read is not None else None,
        }
    )

    return BaseReadTrace(
        image_hash=img_hash,
        task=task,
        trace_hash=trace_hash,
        direct_raw=raw_a,
        rows_raw=raw_b,
        direct=direct_read,
        rows=row_read,
        latency_direct_sec=lat_a,
        latency_rows_sec=lat_b,
        retries_direct=ret_a,
        retries_rows=ret_b,
        raw_calls=raw_calls,
        token_stats=token_stats, logprobs=logprobs,
    )


def run_base_reads_batch(
    images: Sequence[Image],
    tasks: Sequence[Task],
    reader: Reader,
    *,
    direct_format: DirectFormat = "json",
    rows_format: RowsFormat = "json",
    need_rows: bool = True,
) -> list[BaseReadTrace]:
    """Run Pass A (and optionally Pass B) in isolated batches across independent images.

    Pass A and Pass B remain strictly separate calls with zero cross-pass state.
    When `len(images) <= 1` or the reader does not implement `direct_batch`/`rows_batch`,
    delegates transparently to `run_base_reads`.
    """
    if len(images) != len(tasks):
        raise ValueError(f"images ({len(images)}) and tasks ({len(tasks)}) must have the same length.")
    n = len(images)
    if n == 0:
        return []
    if n == 1 or not (hasattr(reader, "direct_batch") and hasattr(reader, "rows_batch")):
        return [
            run_base_reads(
                img,
                task,
                reader,
                direct_format=direct_format,
                rows_format=rows_format,
                need_rows=need_rows,
            )
            for img, task in zip(images, tasks)
        ]

    clean_imgs = [sanitize_pil_image(img) for img in images]
    img_hashes = [image_sha256(img) for img in clean_imgs]

    # Group indices by task while preserving original order in the output list
    by_task: dict[Task, list[int]] = {}
    for idx, t in enumerate(tasks):
        by_task.setdefault(t, []).append(idx)

    traces: list[BaseReadTrace | None] = [None] * n
    for task, idxs in by_task.items():
        if len(idxs) == 1:
            i0 = idxs[0]
            traces[i0] = run_base_reads(
                clean_imgs[i0],
                task,
                reader,
                direct_format=direct_format,
                rows_format=rows_format,
                need_rows=need_rows,
            )
            continue

        group_imgs = [clean_imgs[i] for i in idxs]
        try:
            previous_fallbacks = getattr(reader, "batch_fallbacks", 0)
            a_items = reader.direct_batch(group_imgs, task)  # type: ignore[attr-defined]
            b_items = reader.rows_batch(group_imgs, task) if need_rows else [None] * len(idxs)  # type: ignore[attr-defined]
            if len(a_items) != len(idxs) or len(b_items) != len(idxs):
                raise RuntimeError("Batch reader returned mismatched item count.")
        except Exception:
            # Safe fallback: run each item via the standard single-image retry path
            for i in idxs:
                traces[i] = run_base_reads(
                    clean_imgs[i],
                    task,
                    reader,
                    direct_format=direct_format,
                    rows_format=rows_format,
                    need_rows=need_rows,
                )
                traces[i].token_stats["batch_fallback"] = True
            continue

        for pos, orig_idx in enumerate(idxs):
            item_a = a_items[pos]
            raw_a = str(item_a.text)
            cm_a = item_a.metrics
            lat_a = float(cm_a.latency_sec)
            direct_read = parse_direct_response(raw_a, task, fmt=direct_format)

            if (
                direct_read.state == "found"
                and direct_read.value_text
                and hasattr(reader, "align_item_substring")
            ):
                reader.align_item_substring(item_a, direct_read.value_text)  # type: ignore[attr-defined]

            if cm_a.truncated:
                direct_read.parse_error = "Truncated Pass A"
            batch_sz = int(getattr(cm_a, "batch_size", len(idxs)))
            token_stats: dict[str, Any] = {
                "batch_size": batch_sz,
                "batch_fallback": getattr(reader, "batch_fallbacks", 0) > previous_fallbacks,
                "latency_mode": "batch_amortized" if batch_sz > 1 else "single_request",
                "direct": {
                    "input_tokens": cm_a.input_tokens,
                    "output_tokens": cm_a.output_tokens,
                    "truncated": cm_a.truncated,
                    "aligned_amount_logprob_mean": cm_a.aligned_amount_logprob_mean,
                    "aligned_amount_logprob_min": cm_a.aligned_amount_logprob_min,
                    "token_scores_available": cm_a.token_scores_available,
                },
            }

            raw_b: str | None = None
            lat_b = 0.0
            row_read: RowRead | None = None
            raw_calls = 1
            if need_rows:
                item_b = b_items[pos]
                assert item_b is not None
                raw_b = str(item_b.text)
                cm_b = item_b.metrics
                lat_b = float(cm_b.latency_sec)
                row_read = parse_rows_response(raw_b, fmt=rows_format)
                if cm_b.truncated:
                    row_read.parse_error = "Truncated Pass B"
                raw_calls += 1
                token_stats["rows"] = {
                    "input_tokens": cm_b.input_tokens,
                    "output_tokens": cm_b.output_tokens,
                    "truncated": cm_b.truncated,
                }

            trace_hash = sha256_json(
                {
                    "image_hash": img_hashes[orig_idx],
                    "task": task,
                    "direct": direct_read.model_dump(),
                    "rows": row_read.model_dump() if row_read is not None else None,
                }
            )
            traces[orig_idx] = BaseReadTrace(
                image_hash=img_hashes[orig_idx],
                task=task,
                trace_hash=trace_hash,
                direct_raw=raw_a,
                rows_raw=raw_b,
                direct=direct_read,
                rows=row_read,
                latency_direct_sec=lat_a,
                latency_rows_sec=lat_b,
                retries_direct=0,
                retries_rows=0,
                raw_calls=raw_calls,
                token_stats=token_stats,
                logprobs={"direct": getattr(item_a, "gen_token_lps", None),
                          "rows": getattr(b_items[pos], "gen_token_lps", None)},
            )

    if any(t is None for t in traces):
        raise RuntimeError("Incomplete batch")
    return [t for t in traces if t is not None]


def evaluate_policies_for_image(
    image: Image,
    task: Task,
    reader: Reader,
    policies: Sequence[Policy],
    *,
    direct_format: DirectFormat = "json",
    rows_format: RowsFormat = "json",
    b0c_available: bool = False,
    b0c_cutoff: float = 0.90,
    evidence_spec: EvidenceSpec | None = None,
    risk_scorer: Any | None = None,
    risk_threshold: float | None = None,
    policy_hash: str = "dev-unfrozen",
    existing_trace: BaseReadTrace | None = None,
) -> tuple[dict[Policy, Decision], BaseReadTrace, EvidenceResult | None, RiskResult | None]:
    """Run shared base reads once, then compute every requested policy deterministically."""
    supported = {"B0", "B0C", "B1", "B2", "B3", "B4", "B3E", "B3R", "B3ER"}
    if (not policies or len(set(policies)) != len(policies) or not set(policies) <= supported
            or task not in ("invoice_payable", "receipt_total")
            or (task == "receipt_total" and set(policies) & {"B3E", "B3R", "B3ER"})):
        raise ValueError("Expected unique policies supported for this task")
    clean_img = sanitize_pil_image(image)
    need_rows = any(p not in ("B0", "B0C") for p in policies)
    trace = existing_trace or run_base_reads(
        clean_img,
        task,
        reader,
        direct_format=direct_format,
        rows_format=rows_format,
        need_rows=need_rows,
    )

    if existing_trace is not None:
        expected = sha256_json({"image_hash": image_sha256(clean_img), "task": task,
                                "direct": trace.direct.model_dump(),
                                "rows": trace.rows.model_dump() if trace.rows is not None else None})
        if (trace.task != task or trace.image_hash != image_sha256(clean_img)
                or trace.trace_hash != expected or (need_rows and trace.rows is None)
                or trace.direct.raw_format not in (direct_format, "native_refusal")
                or (trace.rows and trace.rows.raw_format != rows_format)):
            raise ValueError("Cached trace does not match current pixels, task, formats or parsed reads")
    start = time.perf_counter()
    decisions: dict[Policy, Decision] = {}
    base_pols = [p for p in policies if p in ("B0", "B0C", "B1", "B2", "B3", "B4")]
    ext_pols = [p for p in policies if p in ("B3E", "B3R", "B3ER")]

    # Always compute B3 when any extension is requested
    b3_dec: Decision | None = None
    if "B3" in base_pols or ext_pols:
        b3_dec = decide(
            task,
            trace.direct,
            trace.rows,
            "B3",
            b0c_available=b0c_available,
            b0c_cutoff=b0c_cutoff,
        ).model_copy(update={"trace_hash": trace.trace_hash})
        if "B3" in base_pols:
            decisions["B3"] = b3_dec

    for p in base_pols:
        if p == "B3":
            continue
        dec = decide(
            task,
            trace.direct,
            trace.rows,
            p,
            b0c_available=b0c_available,
            b0c_cutoff=b0c_cutoff,
        ).model_copy(update={"trace_hash": trace.trace_hash})
        decisions[p] = dec

    trace.stage_wall_sec = {"Verifier": time.perf_counter() - start}
    ev_res: EvidenceResult | None = None
    risk_res: RiskResult | None = None

    if ext_pols and task == "invoice_payable" and b3_dec is not None:
        # Compute risk score on B3-accepted invoices (zero model calls)
        if any(p in ("B3R", "B3ER") for p in ext_pols):
            if b3_dec.status == "accept" and risk_scorer is not None:
                start = time.perf_counter()
                risk_res = risk_scorer.score_case(
                    clean_img, trace.direct, trace.rows, b3_dec, trace.token_stats
                )
                trace.stage_wall_sec["Risk Scorer"] = time.perf_counter() - start
            elif b3_dec.status == "accept":
                risk_res = RiskResult(
                    task=task,
                    trace_hash=trace.trace_hash,
                    available=False,
                    passed=False,
                    reason_code="RISK_UNAVAILABLE",
                )

        # Compute evidence probe once on B3-accepted invoices (shared across B3E & B3ER)
        if any(p in ("B3E", "B3ER") for p in ext_pols):
            need_ev_now = (
                b3_dec.status == "accept"
                and evidence_spec is not None
                and hasattr(reader, "locate")
                and hasattr(reader, "crop")
            )
            # Note: if ONLY B3ER is requested (deployment), skip B3E when risk already rejected! (T43)
            if "B3E" not in ext_pols and risk_res is not None and (
                not risk_res.available
                or risk_res.risk_score is None
                or risk_threshold is None
                or risk_res.risk_score > risk_threshold
            ):
                need_ev_now = False
            if need_ev_now and evidence_spec is not None:
                ev_res = run_evidence(clean_img, task, b3_dec, reader, evidence_spec)  # type: ignore[arg-type]

        for p in ext_pols:
            spec = FrozenPolicy(
                policy_id=p,
                task=task,
                policy_hash=policy_hash,
                b3e_enabled=evidence_spec is not None,
                b3r_enabled=risk_scorer is not None and risk_threshold is not None,
                risk_threshold=risk_threshold,
                risk_model_hash=getattr(risk_scorer, "model_hash", None) if risk_scorer else None,
                expected_trace_hash=trace.trace_hash,
            )
            decisions[p] = extend(b3_dec, p, ev_res, risk_res, spec)

    if set(decisions) != set(policies):
        raise ValueError("Missing policy decisions for this task")
    return decisions, trace, ev_res, risk_res
