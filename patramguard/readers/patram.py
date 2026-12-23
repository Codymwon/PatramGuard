"""Real bharatgenai/Patram1.5-7B reader adapter aligned to official examples/hf_examples.py."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any

from PIL.Image import Image

from patramguard.contracts import DirectFormat, RowsFormat, Task
from patramguard.prompts import direct_prompt_name, load_prompt, rows_prompt_name
from patramguard.readers.image_io import sanitize_pil_image

MODEL_ID_DEFAULT = "bharatgenai/Patram1.5-7B"
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


@dataclass
class CallMetrics:
    stage: str
    latency_sec: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    truncated: bool = False
    aligned_amount_logprob_mean: float | None = None
    aligned_amount_logprob_min: float | None = None
    token_scores_available: bool = False
    peak_vram_allocated_gb: float | None = None


@dataclass
class PatramConfig:
    model_id: str = MODEL_ID_DEFAULT
    revision: str = ""
    direct_format: DirectFormat = "plain"
    rows_format: RowsFormat = "table"
    max_new_tokens_direct: int = 256
    max_new_tokens_rows: int = 1024
    max_new_tokens_probe: int = 512
    max_image_side: int | None = 1600
    collect_token_scores: bool = True
    trust_remote_code: bool = True


class PatramReader:
    """Single-process frozen BF16 Patram 1.5-7B reader enforcing strict pixel-only allowlist.

    Follows BharatGen's official examples/hf_examples.py (pinned rev 02bef1fe...) for
    chat templating, image packing, greedy decoding, and post-processing.
    """

    reader_kind = "patram"

    def __init__(self, config: PatramConfig) -> None:
        self.config = config
        if not SHA40_RE.fullmatch(config.revision or ""):
            raise ValueError(
                "PATRAM_REVISION must be a pinned 40-character Hugging Face commit SHA. "
                f"Got: {config.revision!r}"
            )
        token = os.environ.get("HF_TOKEN")
        if not token:
            raise RuntimeError(
                "HF_TOKEN environment variable is required to access gated bharatgenai/Patram1.5-7B."
            )

        # Lazy GPU imports keep torch/transformers completely out of offline CPU paths
        import torch  # type: ignore
        from transformers import AutoModelForImageTextToText, AutoProcessor  # type: ignore

        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
            raise RuntimeError("PatramReader requires a BF16-capable CUDA GPU (e.g., Colab L4 or G4).")

        self._torch = torch
        source_kwargs: dict[str, Any] = {
            "revision": config.revision,
            "token": token,
            "trust_remote_code": config.trust_remote_code,
        }
        self.processor = AutoProcessor.from_pretrained(config.model_id, **source_kwargs)
        self.model = AutoModelForImageTextToText.from_pretrained(
            config.model_id,
            torch_dtype=torch.bfloat16,
            device_map="auto",
            **source_kwargs,
        ).eval()

        self.last_call_metrics: CallMetrics | None = None
        self.all_call_metrics: list[CallMetrics] = []
        self._prompt_hashes: dict[str, str] = {}
        self._last_gen_token_ids: list[int] | None = None
        self._last_gen_token_lps: list[float] | None = None
        self._last_decoded_text: str | None = None

    def align_last_direct_substring(self, target_substring: str | None) -> tuple[float | None, float | None]:
        """Align parsed amount substring against the last Pass A generation's token logprobs."""
        if (
            not target_substring
            or not self._last_gen_token_ids
            or not self._last_gen_token_lps
            or not self._last_decoded_text
        ):
            return None, None
        tokenizer = getattr(self.processor, "tokenizer", self.processor)
        lp_mean, lp_min = align_substring_logprobs(
            tokenizer,
            self._last_gen_token_ids,
            self._last_gen_token_lps,
            self._last_decoded_text,
            target_substring,
        )
        if self.last_call_metrics is not None and self.last_call_metrics.stage == "direct":
            self.last_call_metrics.aligned_amount_logprob_mean = lp_mean
            self.last_call_metrics.aligned_amount_logprob_min = lp_min
        return lp_mean, lp_min

    def _run_prompt(
        self,
        image: Image,
        prompt_text: str,
        *,
        stage: str,
        max_new_tokens: int,
        collect_scores: bool = False,
    ) -> str:
        torch = self._torch
        clean_img = sanitize_pil_image(image, max_side=self.config.max_image_side)

        # Official examples/hf_examples.py message format:
        # media = [{"type": "image"}], content = media + [{"type": "text", "text": prompt}]
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image"},
                    {"type": "text", "text": prompt_text},
                ],
            }
        ]
        tokenizer = getattr(self.processor, "tokenizer", self.processor)
        if hasattr(tokenizer, "apply_chat_template"):
            text_prompt = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
        else:
            text_prompt = self.processor.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )

        inputs = self.processor(
            text=text_prompt,
            images=[clean_img],
            return_tensors="pt",
        )
        device = next(self.model.parameters()).device
        inputs = {k: (v.to(device) if hasattr(v, "to") else v) for k, v in inputs.items()}
        input_len = int(inputs["input_ids"].shape[-1]) if "input_ids" in inputs else 0

        t0 = time.perf_counter()
        gen_kwargs: dict[str, Any] = {
            "max_new_tokens": max_new_tokens,
            "do_sample": False,
            "return_dict_in_generate": True,
            "output_scores": bool(collect_scores and self.config.collect_token_scores),
        }
        with torch.inference_mode():
            outputs = self.model.generate(**inputs, **gen_kwargs)
        elapsed = time.perf_counter() - t0

        sequences = outputs.sequences
        gen_ids = sequences[:, input_len:]
        output_len = int(gen_ids.shape[-1])
        truncated = output_len >= max_new_tokens

        # Official examples/hf_examples.py post-processing
        if hasattr(self.processor, "post_process_image_text_to_text"):
            decoded = self.processor.post_process_image_text_to_text(gen_ids)[0].strip()
        else:
            decoded = tokenizer.batch_decode(gen_ids, skip_special_tokens=True)[0].strip()

        scores_ok = False
        self._last_gen_token_ids = None
        self._last_gen_token_lps = None
        self._last_decoded_text = decoded
        if collect_scores and self.config.collect_token_scores and getattr(outputs, "scores", None):
            try:
                t_scores = self.model.compute_transition_scores(
                    sequences, outputs.scores, normalize_logits=True
                )
                self._last_gen_token_lps = [float(x) for x in t_scores[0].detach().cpu().tolist()]
                self._last_gen_token_ids = [int(x) for x in gen_ids[0].detach().cpu().tolist()]
                scores_ok = True
            except Exception:
                scores_ok = False

        peak_gb = round(torch.cuda.max_memory_allocated(0) / (1024**3), 4)
        del inputs, outputs
        torch.cuda.empty_cache()

        cm = CallMetrics(
            stage=stage,
            latency_sec=round(elapsed, 4),
            input_tokens=input_len,
            output_tokens=output_len,
            truncated=truncated,
            aligned_amount_logprob_mean=None,
            aligned_amount_logprob_min=None,
            token_scores_available=scores_ok,
            peak_vram_allocated_gb=peak_gb,
        )
        self.last_call_metrics = cm
        self.all_call_metrics.append(cm)
        return decoded

    def direct(self, image: Image, task: Task) -> str:
        pname = direct_prompt_name(task, self.config.direct_format)
        prompt, phash = load_prompt(pname)
        self._prompt_hashes[pname] = phash
        return self._run_prompt(
            image,
            prompt,
            stage="direct",
            max_new_tokens=self.config.max_new_tokens_direct,
            collect_scores=True,
        )

    def rows(self, image: Image, task: Task) -> str:  # noqa: ARG002
        pname = rows_prompt_name(self.config.rows_format)
        prompt, phash = load_prompt(pname)
        self._prompt_hashes[pname] = phash
        return self._run_prompt(
            image,
            prompt,
            stage="rows",
            max_new_tokens=self.config.max_new_tokens_rows,
            collect_scores=False,
        )

    def locate(self, image: Image, method: str = "boxes") -> str:
        pname = "locate_boxes.txt" if method == "boxes" else "locate_ids.txt"
        prompt, phash = load_prompt(pname)
        self._prompt_hashes[pname] = phash
        return self._run_prompt(
            image,
            prompt,
            stage=f"locate_{method}",
            max_new_tokens=self.config.max_new_tokens_probe,
            collect_scores=False,
        )

    def crop(self, image: Image) -> str:
        prompt, phash = load_prompt("crop_transcribe.txt")
        self._prompt_hashes["crop_transcribe.txt"] = phash
        return self._run_prompt(
            image,
            prompt,
            stage="crop",
            max_new_tokens=self.config.max_new_tokens_direct,
            collect_scores=False,
        )


def align_substring_logprobs(
    tokenizer: Any,
    token_ids: list[int],
    token_logprobs: list[float],
    full_text: str,
    target_substring: str,
) -> tuple[float | None, float | None]:
    """Align exact printed amount substring to generated token logprobs (unique match only; T38)."""
    if not target_substring or not token_ids or len(token_ids) != len(token_logprobs):
        return None, None
    first_idx = full_text.find(target_substring)
    if first_idx < 0:
        return None, None
    if full_text.find(target_substring, first_idx + 1) >= 0:
        return None, None
    target_end = first_idx + len(target_substring)

    cursor = 0
    matched_lps: list[float] = []
    for tid, lp in zip(token_ids, token_logprobs):
        piece = tokenizer.decode([tid], skip_special_tokens=True)
        piece_start = cursor
        piece_end = cursor + len(piece)
        cursor = piece_end
        if piece and piece_end > first_idx and piece_start < target_end:
            matched_lps.append(lp)

    if not matched_lps:
        return None, None
    return float(sum(matched_lps) / len(matched_lps)), float(min(matched_lps))
