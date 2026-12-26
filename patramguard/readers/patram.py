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
    batch_size: int = 1


@dataclass
class BatchCallItem:
    text: str
    metrics: CallMetrics
    gen_token_ids: list[int] | None = None
    gen_token_lps: list[float] | None = None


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
        self.generation_attempts = 0
        self.batch_fallbacks = 0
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
        self._total_vram_gb = float(torch.cuda.get_device_properties(0).total_memory) / (1024**3)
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
        self.generation_attempts += 1
        with torch.inference_mode():
            outputs = self.model.generate(**inputs, **gen_kwargs)
        elapsed = time.perf_counter() - t0

        sequences = outputs.sequences
        gen_ids = sequences[:, input_len:]
        output_len = int(gen_ids.shape[-1])
        truncated = (output_len >= max_new_tokens and
                     int(gen_ids[0, -1].item()) not in self._eos_and_pad_ids()[0])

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
        if self._total_vram_gb < 40.0:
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
            batch_size=1,
        )
        self.last_call_metrics = cm
        self.all_call_metrics.append(cm)
        return decoded

    def align_item_substring(
        self,
        item: BatchCallItem,
        target_substring: str | None,
    ) -> tuple[float | None, float | None]:
        """Align parsed amount substring against a specific BatchCallItem's token logprobs."""
        if (
            not target_substring
            or not item.gen_token_ids
            or not item.gen_token_lps
            or not item.text
        ):
            return None, None
        tokenizer = getattr(self.processor, "tokenizer", self.processor)
        lp_mean, lp_min = align_substring_logprobs(
            tokenizer,
            item.gen_token_ids,
            item.gen_token_lps,
            item.text,
            target_substring,
        )
        if item.metrics.stage == "direct":
            item.metrics.aligned_amount_logprob_mean = lp_mean
            item.metrics.aligned_amount_logprob_min = lp_min
        return lp_mean, lp_min

    def _eos_and_pad_ids(self) -> tuple[set[int], int | None]:
        tokenizer = getattr(self.processor, "tokenizer", self.processor)
        eos_ids: set[int] = set()
        for raw_eos in (
            getattr(getattr(self.model, "generation_config", None), "eos_token_id", None),
            getattr(tokenizer, "eos_token_id", None),
        ):
            if isinstance(raw_eos, int):
                eos_ids.add(raw_eos)
            elif isinstance(raw_eos, (list, tuple, set)):
                for val in raw_eos:
                    if isinstance(val, int):
                        eos_ids.add(val)
        pad_id = getattr(tokenizer, "pad_token_id", None)
        if not isinstance(pad_id, int):
            pad_id = None
        return eos_ids, pad_id

    def _run_prompt_batch(
        self,
        images: list[Image],
        prompt_text: str,
        *,
        stage: str,
        max_new_tokens: int,
        collect_scores: bool = False,
    ) -> list[BatchCallItem]:
        """Run one isolated prompt across a batch of independent images with left-padding.

        Falls back transparently to single-item `_run_prompt` if batch size is 1 or if
        the GPU/processor hits an OOM or batch-shape error.
        """
        if not images:
            return []
        if len(images) == 1:
            txt = self._run_prompt(
                images[0],
                prompt_text,
                stage=stage,
                max_new_tokens=max_new_tokens,
                collect_scores=collect_scores,
            )
            cm = self.last_call_metrics or CallMetrics(stage=stage, latency_sec=0.0, batch_size=1)
            return [
                BatchCallItem(
                    text=txt,
                    metrics=cm,
                    gen_token_ids=list(self._last_gen_token_ids) if self._last_gen_token_ids else None,
                    gen_token_lps=list(self._last_gen_token_lps) if self._last_gen_token_lps else None,
                )
            ]

        torch = self._torch
        clean_imgs = [sanitize_pil_image(img, max_side=self.config.max_image_side) for img in images]
        batch_n = len(clean_imgs)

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
            single_text = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
        else:
            single_text = self.processor.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
        text_prompts = [single_text] * batch_n

        orig_padding_side = getattr(tokenizer, "padding_side", None)
        orig_pad_token = getattr(tokenizer, "pad_token", None)
        orig_pad_token_id = getattr(tokenizer, "pad_token_id", None)

        try:
            if hasattr(tokenizer, "padding_side"):
                tokenizer.padding_side = "left"
            if getattr(tokenizer, "pad_token_id", None) is None and getattr(tokenizer, "eos_token_id", None) is not None:
                if hasattr(tokenizer, "pad_token") and getattr(tokenizer, "eos_token", None) is not None:
                    tokenizer.pad_token = tokenizer.eos_token
                else:
                    tokenizer.pad_token_id = tokenizer.eos_token_id

            try:
                inputs = self.processor(
                    text=text_prompts,
                    images=clean_imgs,
                    padding=True,
                    return_tensors="pt",
                )
            except Exception:
                inputs = self.processor(
                    text=text_prompts,
                    images=[[im] for im in clean_imgs],
                    padding=True,
                    return_tensors="pt",
                )

            if "input_ids" not in inputs or int(inputs["input_ids"].shape[0]) != batch_n:
                raise RuntimeError(
                    f"Processor returned unexpected batch dimension: "
                    f"{tuple(inputs['input_ids'].shape) if 'input_ids' in inputs else 'missing'} for batch_n={batch_n}"
                )

            device = next(self.model.parameters()).device
            inputs = {k: (v.to(device) if hasattr(v, "to") else v) for k, v in inputs.items()}
            padded_input_len = int(inputs["input_ids"].shape[-1])
            attn_mask = inputs.get("attention_mask")
            per_item_input_lens = [
                int(attn_mask[i].sum().item()) if attn_mask is not None else padded_input_len
                for i in range(batch_n)
            ]

            want_scores = bool(collect_scores and self.config.collect_token_scores)
            t0 = time.perf_counter()
            gen_kwargs: dict[str, Any] = {
                "max_new_tokens": max_new_tokens,
                "do_sample": False,
                "return_dict_in_generate": True,
                "output_scores": want_scores,
            }
            self.generation_attempts += 1
            with torch.inference_mode():
                outputs = self.model.generate(**inputs, **gen_kwargs)
            elapsed = time.perf_counter() - t0

            sequences = outputs.sequences
            gen_ids = sequences[:, padded_input_len:]

            t_scores_cpu: list[list[float]] | None = None
            if want_scores and getattr(outputs, "scores", None):
                try:
                    t_scores = self.model.compute_transition_scores(
                        sequences, outputs.scores, normalize_logits=True
                    )
                    t_scores_cpu = [
                        [float(x) for x in t_scores[i].detach().cpu().tolist()]
                        for i in range(batch_n)
                    ]
                except Exception:
                    t_scores_cpu = None

            eos_ids, pad_id = self._eos_and_pad_ids()
            peak_gb = round(torch.cuda.max_memory_allocated(0) / (1024**3), 4)
            amortized_lat = round(elapsed / batch_n, 4)

            items: list[BatchCallItem] = []
            for i in range(batch_n):
                raw_ids = [int(x) for x in gen_ids[i].detach().cpu().tolist()]
                raw_lps = t_scores_cpu[i] if t_scores_cpu is not None else None
                trimmed_ids, trimmed_lps, hit_eos = trim_generated_tokens(
                    raw_ids, raw_lps, eos_ids=eos_ids, pad_id=pad_id
                )
                if len(trimmed_ids) == 0:
                    decoded = ""
                else:
                    row_tensor = gen_ids[i : i + 1, : len(trimmed_ids)]
                    if hasattr(self.processor, "post_process_image_text_to_text"):
                        decoded = self.processor.post_process_image_text_to_text(row_tensor)[0].strip()
                    else:
                        decoded = tokenizer.batch_decode(row_tensor, skip_special_tokens=True)[0].strip()

                output_len = len(trimmed_ids)
                truncated = (not hit_eos) and (output_len >= max_new_tokens)
                scores_ok = trimmed_lps is not None
                cm = CallMetrics(
                    stage=stage,
                    latency_sec=amortized_lat,
                    input_tokens=per_item_input_lens[i],
                    output_tokens=output_len,
                    truncated=truncated,
                    aligned_amount_logprob_mean=None,
                    aligned_amount_logprob_min=None,
                    token_scores_available=scores_ok,
                    peak_vram_allocated_gb=peak_gb,
                    batch_size=batch_n,
                )
                self.last_call_metrics = cm
                self.all_call_metrics.append(cm)
                items.append(
                    BatchCallItem(
                        text=decoded,
                        metrics=cm,
                        gen_token_ids=trimmed_ids if scores_ok else None,
                        gen_token_lps=trimmed_lps if scores_ok else None,
                    )
                )

            del inputs, outputs
            if self._total_vram_gb < 40.0:
                torch.cuda.empty_cache()
            return items
        except Exception as exc:
            print(
                f"[PatramReader] Batch {stage} (batch_size={batch_n}) failed ({type(exc).__name__}); "
                "falling back to sequential single-image calls for this chunk.",
                flush=True,
            )
            self.batch_fallbacks += 1
            torch.cuda.empty_cache()
            fallback_items: list[BatchCallItem] = []
            for img in clean_imgs:
                txt = self._run_prompt(
                    img,
                    prompt_text,
                    stage=stage,
                    max_new_tokens=max_new_tokens,
                    collect_scores=collect_scores,
                )
                cm = self.last_call_metrics or CallMetrics(stage=stage, latency_sec=0.0, batch_size=1)
                fallback_items.append(
                    BatchCallItem(
                        text=txt,
                        metrics=cm,
                        gen_token_ids=list(self._last_gen_token_ids) if self._last_gen_token_ids else None,
                        gen_token_lps=list(self._last_gen_token_lps) if self._last_gen_token_lps else None,
                    )
                )
            return fallback_items
        finally:
            if orig_padding_side is not None and hasattr(tokenizer, "padding_side"):
                tokenizer.padding_side = orig_padding_side
            if orig_pad_token_id is None:
                if hasattr(tokenizer, "pad_token"):
                    tokenizer.pad_token = orig_pad_token
                elif hasattr(tokenizer, "pad_token_id"):
                    tokenizer.pad_token_id = orig_pad_token_id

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

    def direct_batch(self, images: list[Image], task: Task) -> list[BatchCallItem]:
        pname = direct_prompt_name(task, self.config.direct_format)
        prompt, phash = load_prompt(pname)
        self._prompt_hashes[pname] = phash
        return self._run_prompt_batch(
            images,
            prompt,
            stage="direct",
            max_new_tokens=self.config.max_new_tokens_direct,
            collect_scores=True,
        )

    def rows_batch(self, images: list[Image], task: Task) -> list[BatchCallItem]:  # noqa: ARG002
        pname = rows_prompt_name(self.config.rows_format)
        prompt, phash = load_prompt(pname)
        self._prompt_hashes[pname] = phash
        return self._run_prompt_batch(
            images,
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


def trim_generated_tokens(
    token_ids: list[int],
    token_logprobs: list[float] | None,
    *,
    eos_ids: set[int],
    pad_id: int | None,
) -> tuple[list[int], list[float] | None, bool]:
    """Trim generated token sequence at the first EOS or trailing pad token.

    Returns (trimmed_ids, trimmed_logprobs, hit_eos).
    """
    stop_idx = len(token_ids)
    hit_eos = False
    for idx, tid in enumerate(token_ids):
        if tid in eos_ids:
            stop_idx = idx
            hit_eos = True
            break
        if pad_id is not None and tid == pad_id:
            stop_idx = idx
            hit_eos = True
            break
    trimmed_ids = token_ids[:stop_idx]
    trimmed_lps = token_logprobs[:stop_idx] if token_logprobs is not None else None
    return trimmed_ids, trimmed_lps, hit_eos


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
