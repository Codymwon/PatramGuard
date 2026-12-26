"""Record request accounting separately from actual GPU generate() attempts."""
from collections import Counter, defaultdict
import json

STAGES = ("Pass A", "Pass B", "Locate", "Crop", "Control Mask", "Target Mask", "Risk Scorer", "Verifier")


def summarize(values, *, tokens=False):
    import numpy as np

    a = np.asarray(values)
    out = {"n": len(values), "total": sum(values)}
    for name, q in (("p50", 50), ("p95", 95)):
        out[name] = float(np.percentile(a, q)) if len(a) else None
    if tokens:
        out.update(min=min(values, default=None), max=max(values, default=None))
    else:
        out["mean"] = float(a.mean()) if len(a) else None
    return out


def read_issue(raw, read, metrics):
    """Fixed codes only. Never publish exception strings, OCR or model text."""
    if metrics.get("truncated"):
        return "truncated"
    if read is None:
        return "not_requested"
    if raw is None:
        return "runtime"
    if not raw.strip():
        return "empty"
    if read.parse_error:
        if read.raw_format == "json":
            try:
                json.loads(raw.strip().removeprefix("```json").removesuffix("```"))
            except ValueError:
                return "syntax"
        return "schema"
    if getattr(read, "summary_cut_off", False):
        return "cut_off"
    if hasattr(read, "rows"):
        if not read.rows:
            return "empty_rows"
        if any(r.label is None or r.value_text is None for r in read.rows):
            return "null_fields"
    return "ok"


class Accounting:
    def __init__(self):
        self.counts = Counter(dict.fromkeys(("raw_model_calls", "logical_calls", "cached_trace_reuses",
                                            "retries", "technical_failures", "batch_fallback_pages"), 0))
        self.stages = defaultdict(list)
        self.tokens = defaultdict(list)
        self.issues = Counter()
        self.reader = None
        self.initial_calls = self.initial_fallbacks = 0

    def attach(self, reader):
        self.reader = reader
        self.initial_calls = getattr(reader, "generation_attempts", 0)
        self.initial_fallbacks = getattr(reader, "batch_fallbacks", 0)

    def add(self, trace, decisions, evidence=None):
        logical = 1 + int(trace.rows is not None)
        self.counts["logical_calls"] += logical + (evidence.logical_calls if evidence else 0)
        self.counts["raw_model_calls"] += trace.raw_calls + (evidence.raw_calls if evidence else 0)
        self.counts["cached_trace_reuses"] += max(0, sum(
            (1 if p in ("B0", "B0C") else 2) + d.extra_calls
            for p, d in decisions.items()) - logical - (evidence.logical_calls if evidence else 0))
        self.counts["retries"] += trace.retries_direct + trace.retries_rows
        self.counts["batch_fallback_pages"] += int(trace.token_stats.get("batch_fallback", False))
        self.counts["technical_failures"] += int(any(d.reason_code == "TECHNICAL_FAILURE" for d in decisions.values()))
        issues = {}
        for stage, name, raw, read, lat in (
            ("Pass A", "direct", trace.direct_raw, trace.direct, trace.latency_direct_sec),
            ("Pass B", "rows", trace.rows_raw, trace.rows, trace.latency_rows_sec),
        ):
            if read is None:
                continue
            self.stages[stage].append(lat)
            stats = trace.token_stats.get(name, {})
            for k in ("input_tokens", "output_tokens"):
                if stats.get(k) is not None:
                    self.tokens[k].append(stats[k])
            issues[name] = read_issue(raw, read, stats)
            self.issues[f"{name}.{issues[name]}"] += 1
        for stage, duration in trace.stage_wall_sec.items():
            self.stages[stage].append(duration)
        if evidence:
            for stage, duration in evidence.stage_timings_sec.items():
                self.stages[stage.replace("_", " ").title()].append(duration)
        return issues

    def summary(self):
        return {
            **self.counts,
            "generation_attempts": getattr(self.reader, "generation_attempts", 0) - self.initial_calls,
            "batch_fallbacks": getattr(self.reader, "batch_fallbacks", 0) - self.initial_fallbacks,
            "read_diagnostics": dict(self.issues),
            **{k: summarize(self.tokens[k], tokens=True) for k in ("input_tokens", "output_tokens")},
            "stage_wall_sec": {s: summarize(self.stages[s]) for s in STAGES},
        }
