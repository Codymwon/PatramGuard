"""Offline unit tests for batched inference, EOS/pad trimming, logprob alignment, and fallback safety."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from PIL import Image

from patramguard.contracts import Task
from patramguard.pipeline import run_base_reads, run_base_reads_batch
from patramguard.readers.patram import BatchCallItem, CallMetrics, align_substring_logprobs, trim_generated_tokens


class _FakeTokenizer:
    def __init__(self, vocab: dict[int, str]) -> None:
        self._vocab = vocab

    def decode(self, ids: list[int], skip_special_tokens: bool = True) -> str:  # noqa: ARG002
        return "".join(self._vocab.get(i, "") for i in ids)


class _FakeBatchReader:
    """Deterministic CPU test double mimicking PatramReader's single and batched APIs."""

    reader_kind = "fixture"

    def __init__(self, *, fail_batch: bool = False) -> None:
        self.fail_batch = fail_batch
        self.batch_calls: list[tuple[str, int, Task]] = []
        self.single_calls: list[tuple[str, Task]] = []
        self.last_call_metrics: CallMetrics | None = None
        self._vocab = {
            1: '{"state":"found","label":"Balance Due","value_text":"',
            2: "1,234.50",
            3: '","currency_mark":null,"role":"balance_due"}',
            4: "99.00",
            5: '{"state":"found","label":"Total","value_text":"',
            6: '","currency_mark":null,"role":"total"}',
        }
        self._tok = _FakeTokenizer(self._vocab)

    def _payload_for(self, img: Image.Image, task: Task) -> tuple[str, list[int], list[float]]:
        if task == "receipt_total":
            ids = [5, 4, 6]
            lps = [-0.1, -0.25, -0.05]
            txt = '{"state":"found","label":"Total","value_text":"99.00","currency_mark":null,"role":"total"}'
            return txt, ids, lps
        w = img.width
        amt = "1,234.50" if w % 2 == 0 else "99.00"
        aid = 2 if w % 2 == 0 else 4
        ids = [1, aid, 3]
        lps = [-0.1, -0.2 if aid == 2 else -0.4, -0.05]
        txt = f'{{"state":"found","label":"Balance Due","value_text":"{amt}","currency_mark":null,"role":"balance_due"}}'
        return txt, ids, lps

    def direct(self, image: Image.Image, task: Task) -> str:
        self.single_calls.append(("direct", task))
        txt, ids, lps = self._payload_for(image, task)
        self._last_ids = ids
        self._last_lps = lps
        self._last_txt = txt
        self.last_call_metrics = CallMetrics(
            stage="direct",
            latency_sec=0.5,
            input_tokens=100,
            output_tokens=len(ids),
            token_scores_available=True,
            batch_size=1,
        )
        return txt

    def align_last_direct_substring(self, target_substring: str | None) -> tuple[float | None, float | None]:
        if not target_substring:
            return None, None
        m, mn = align_substring_logprobs(self._tok, self._last_ids, self._last_lps, self._last_txt, target_substring)
        assert self.last_call_metrics is not None
        self.last_call_metrics.aligned_amount_logprob_mean = m
        self.last_call_metrics.aligned_amount_logprob_min = mn
        return m, mn

    def align_item_substring(self, item: BatchCallItem, target_substring: str | None) -> tuple[float | None, float | None]:
        if not target_substring or not item.gen_token_ids or not item.gen_token_lps:
            return None, None
        m, mn = align_substring_logprobs(self._tok, item.gen_token_ids, item.gen_token_lps, item.text, target_substring)
        item.metrics.aligned_amount_logprob_mean = m
        item.metrics.aligned_amount_logprob_min = mn
        return m, mn

    def rows(self, image: Image.Image, task: Task) -> str:
        self.single_calls.append(("rows", task))
        amt = "99.00" if (task == "receipt_total" or image.width % 2 != 0) else "1,234.50"
        self.last_call_metrics = CallMetrics(
            stage="rows",
            latency_sec=0.8,
            input_tokens=110,
            output_tokens=20,
            token_scores_available=False,
            batch_size=1,
        )
        return f'{{"summary_cut_off": false, "rows": [{{"label": "Balance Due", "value_text": "{amt}", "legible": true}}]}}'

    def direct_batch(self, images: list[Image.Image], task: Task) -> list[BatchCallItem]:
        self.batch_calls.append(("direct", len(images), task))
        if self.fail_batch:
            raise RuntimeError("Simulated CUDA OOM")
        out: list[BatchCallItem] = []
        for img in images:
            txt, ids, lps = self._payload_for(img, task)
            cm = CallMetrics(
                stage="direct",
                latency_sec=0.15,
                input_tokens=100,
                output_tokens=len(ids),
                token_scores_available=True,
                batch_size=len(images),
            )
            out.append(BatchCallItem(text=txt, metrics=cm, gen_token_ids=ids, gen_token_lps=lps))
        return out

    def rows_batch(self, images: list[Image.Image], task: Task) -> list[BatchCallItem]:
        self.batch_calls.append(("rows", len(images), task))
        if self.fail_batch:
            raise RuntimeError("Simulated CUDA OOM")
        out: list[BatchCallItem] = []
        for img in images:
            amt = "99.00" if (task == "receipt_total" or img.width % 2 != 0) else "1,234.50"
            txt = f'{{"summary_cut_off": false, "rows": [{{"label": "Balance Due", "value_text": "{amt}", "legible": true}}]}}'
            cm = CallMetrics(
                stage="rows",
                latency_sec=0.25,
                input_tokens=110,
                output_tokens=20,
                token_scores_available=False,
                batch_size=len(images),
            )
            out.append(BatchCallItem(text=txt, metrics=cm))
        return out


def test_trim_generated_tokens_handles_eos_pad_and_truncation() -> None:
    # EOS before trailing pads
    ids, lps, hit = trim_generated_tokens([10, 20, 2, 0, 0], [-0.1, -0.2, -0.3, -9.0, -9.0], eos_ids={2}, pad_id=0)
    assert ids == [10, 20] and lps == [-0.1, -0.2] and hit is True

    # EOS == pad_id
    ids2, lps2, hit2 = trim_generated_tokens([10, 2, 2], [-0.1, -0.2, -0.3], eos_ids={2}, pad_id=2)
    assert ids2 == [10] and lps2 == [-0.1] and hit2 is True

    # Hit max_new_tokens without EOS
    ids3, lps3, hit3 = trim_generated_tokens([10, 20, 30], None, eos_ids={2}, pad_id=0)
    assert ids3 == [10, 20, 30] and lps3 is None and hit3 is False

    # Immediate EOS
    ids4, lps4, hit4 = trim_generated_tokens([2, 0], [-0.1, -0.2], eos_ids={2}, pad_id=0)
    assert ids4 == [] and lps4 == [] and hit4 is True


def test_run_base_reads_batch_matches_single_and_preserves_order() -> None:
    img_even = Image.new("RGB", (60, 40), color=(255, 255, 255))
    img_odd = Image.new("RGB", (61, 40), color=(250, 250, 250))
    img_rcpt = Image.new("RGB", (64, 40), color=(245, 245, 245))
    images = [img_even, img_rcpt, img_odd]
    tasks: list[Task] = ["invoice_payable", "receipt_total", "invoice_payable"]

    r_single = _FakeBatchReader()
    single_traces = [run_base_reads(im, tk, r_single, need_rows=True) for im, tk in zip(images, tasks)]

    r_batch = _FakeBatchReader()
    batch_traces = run_base_reads_batch(images, tasks, r_batch, need_rows=True)

    assert len(batch_traces) == 3
    # The two invoice_payable items ran together in isolated direct_batch + rows_batch calls;
    # the single receipt_total item delegated to single-item path.
    assert ("direct", 2, "invoice_payable") in r_batch.batch_calls
    assert ("rows", 2, "invoice_payable") in r_batch.batch_calls

    for st, bt in zip(single_traces, batch_traces):
        assert bt.trace_hash == st.trace_hash
        assert bt.direct == st.direct
        assert bt.rows == st.rows
        assert bt.token_stats["direct"]["aligned_amount_logprob_mean"] == st.token_stats["direct"]["aligned_amount_logprob_mean"]
        assert bt.token_stats["direct"]["aligned_amount_logprob_min"] == st.token_stats["direct"]["aligned_amount_logprob_min"]

    assert batch_traces[0].token_stats["batch_size"] == 2
    assert batch_traces[0].token_stats["latency_mode"] == "batch_amortized"
    assert batch_traces[0].token_stats["direct"]["aligned_amount_logprob_mean"] == -0.2
    assert batch_traces[2].token_stats["direct"]["aligned_amount_logprob_mean"] == -0.4


def test_run_base_reads_batch_falls_back_cleanly_on_error() -> None:
    imgs = [Image.new("RGB", (60, 40), color=(255, 255, 255)), Image.new("RGB", (61, 40), color=(250, 250, 250))]
    reader = _FakeBatchReader(fail_batch=True)
    traces = run_base_reads_batch(imgs, ["invoice_payable", "invoice_payable"], reader, need_rows=True)
    assert len(traces) == 2
    assert traces[0].direct.value_text == "1,234.50"
    assert traces[1].direct.value_text == "99.00"
    assert len(reader.single_calls) == 4  # 2 direct + 2 rows fallback


def test_cli_flags_accept_batch_size() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    for script in ("evaluate.py", "scripts/colab_g4_pipeline.py", "scripts/verify_batch_parity.py"):
        res = subprocess.run([sys.executable, str(repo_root / script), "--help"], capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"{script} --help failed: {res.stderr}"
        assert "--batch-size" in res.stdout
