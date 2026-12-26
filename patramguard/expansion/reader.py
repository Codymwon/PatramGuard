"""The backend receives pixels, task, validated user query and a fixed pass identifier only."""

from dataclasses import asdict
from time import perf_counter
import json
from patramguard.archive import sha256_bytes
from patramguard.readers.image_io import sanitize_pil_image
from patramguard.readers.patram import BatchCallItem, CallMetrics, PatramReader
from patramguard.integrity import reader_config
from patramguard.tasks.finance import Short
from .pack import key


def prompt(task, query, stage):
    if stage == "evidence":
        return (
            "Check the full page again for overlooked, unreadable or competing evidence. "
            "Read every printed field in reverse order. " + task.prompt(query, "B")
        )
    return task.prompt(query, stage)


class Fixture:
    def __init__(self, responses):
        self.responses = responses

    def read(self, pages, task, query, stage):
        return [
            BatchCallItem(
                self.responses[
                    key(im, task.name, query, "B" if stage == "evidence" else stage)
                ],
                CallMetrics(stage, 0.0),
            )
            for im in pages
        ]


class Constrained:
    """Wrap this expansion reader only. No changes to the Track 3 model instance."""

    def __init__(self, model, tokenizer):
        from lmformatenforcer import JsonSchemaParser
        from lmformatenforcer.integrations.transformers import (
            build_transformers_prefix_allowed_tokens_fn,
        )

        self.model = model
        self.factory = lambda: build_transformers_prefix_allowed_tokens_fn(
            tokenizer, JsonSchemaParser(Short.model_json_schema())
        )

    def __getattr__(self, name):
        return getattr(self.model, name)

    def generate(self, **kwargs):
        return self.model.generate(**kwargs, prefix_allowed_tokens_fn=self.factory())


class Live:
    def __init__(self, cfg):
        self.reader = PatramReader(reader_config(cfg))

    def read(self, pages, task, query, stage):
        model = self.reader.model
        if stage == "constrained":
            self.reader.model = Constrained(
                model,
                getattr(self.reader.processor, "tokenizer", self.reader.processor),
            )
        try:
            return self.reader._run_prompt_batch(
                pages,
                prompt(task, query, stage),
                stage=stage,
                max_new_tokens=self.reader.config.max_new_tokens_direct
                if stage == "A"
                else self.reader.config.max_new_tokens_rows,
                collect_scores=True,
            )
        finally:
            self.reader.model = model


def parse(task, stage, raw, metrics):
    if metrics.get("truncated"):
        return None, "truncated"
    if raw is None:
        return None, "runtime"
    if not raw.strip():
        return None, "empty"
    try:
        read = task.parse(raw, stage)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as ex:
        try:
            json.loads(raw)
        except (ValueError, RecursionError):
            return None, "syntax"
        return None, "semantic_inconsistency" if "Inconsistent" in str(ex) else "schema"
    if (
        getattr(read, "summary_cut_off", False)
        or getattr(read, "complete", True) is False
    ):
        return read, "cut_off"
    if task.financial and stage not in ("A", "capture"):
        if not read.rows:
            return read, "empty_rows"
        if any(r.label is None or not r.legible for r in read.rows):
            return read, "null_fields"
    return read, "ok"


def call(run, reader, pages, task, query, stage, ids):
    task.request(query)
    clean = [sanitize_pil_image(p) for p in pages]
    hashed = sha256_bytes(prompt(task, query, stage).encode())
    if run.reader == "fixture" and stage == "evidence":
        run.config_info["fixture_evidence"] = (
            "scripted repeat of B, no independent model"
        )
    run.config_info.setdefault("prompt_sha256", {}).setdefault(
        task.name, {}
    ).setdefault(stage, {})[hashed] = True
    t = perf_counter()
    try:
        results = reader.read(clean, task, query, stage)
    except (RuntimeError, TimeoutError, OSError) as e:
        run.append_local_trace(
            "runtime.jsonl", dict(stage=stage, reason=type(e).__name__)
        )
        run.accounting.counts["retries"] += 1
        try:
            results = reader.read(clean, task, query, stage)
        except (RuntimeError, TimeoutError, OSError, ValueError) as e:
            run.append_local_trace(
                "runtime.jsonl", dict(stage=stage, reason=type(e).__name__)
            )
            results = [None] * len(clean)
    except ValueError:
        results = [None] * len(clean)
    wall = (perf_counter() - t) / len(clean)
    records = []
    for (cid, page), item in zip(ids, results, strict=True):
        raw = item.text if item else None
        metrics = asdict(item.metrics) if item else {}
        record = dict(
            id=cid,
            page=page,
            stage=stage,
            raw=raw,
            metrics=metrics,
            prompt_sha256=hashed,
            wall=wall,
            reader=run.reader,
        )
        run.append_local_trace(
            "raw_responses.jsonl",
            {
                **record,
                "ids": item.gen_token_ids if item else None,
                "logprobs": item.gen_token_lps if item else None,
            },
        )
        value, issue = parse(task, stage, raw, metrics)
        run.accounting.issues[stage + "." + issue] += 1
        run.record_read(
            "Pass A" if stage == "A" else "Pass B",
            cid,
            stage,
            item.metrics if item else None,
            value is None,
        )
        records.append((record, value, issue))
    return records
