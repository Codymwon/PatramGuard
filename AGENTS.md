---
description: Mandatory research-paper archiving, benchmark logging, reproducibility, and experiment-hygiene rules for PatramGuard.
---

# PatramGuard Workspace Rules — Research & Benchmark Artifact Preservation

All work in this repository serves two goals simultaneously:
1. **BharatGen Patram Innovision 2026 (Track 3 — Zero Silent Errors)** submission (reproducible code, ≤2-page report, ≤3-minute demo).
2. **A future research paper** requiring complete, auditable, publication-grade experimental logs, ablations, error taxonomies, compute/latency profiles, and vector figures.

Follow the rules below **without exception** on every run, experiment, pilot, test, and benchmark.

---

## 1. Archive Every Run — Zero Silent Overwrites

Every command that executes model inference, verification, synthetic data generation, risk fitting, threshold sweeping, policy selection, evaluation, auditing, statistical testing, or benchmarking **MUST** save a self-contained, immutable record before finishing.

- **Never overwrite or delete an existing run directory.** Every run gets a unique ID:
  `<YYYYMMDD_HHMMSS>_<stage>_<tag>` (timestamps in UTC, e.g., `20261224_083015_pilot_fmt4way`).
- **If a bug fix invalidates an earlier run:** keep the original run directory untouched, append `"superseded_by": "<new_run_id>"` and `"invalidation_reason"` to the registry, and record the change in `paper_artifacts/EXPERIMENT_LOG.md`.
- **Save negative, partial, and failed runs too.** Disabled policies (`B0C`, `B3E`, `B3R`, `B3ER`), OOM/runtime failures, parser failures, and experiments where B3 beats an extension are valuable paper findings and must be preserved with explicit machine-readable reasons.

### Directory Separation (Public/Paper-Safe vs Local-Only)

```text
paper_artifacts/                  # Paper-safe, redacted, structured evidence (safe for repo/paper)
├── EXPERIMENT_LOG.md             # Chronological narrative log: hypotheses, decisions, findings, anomalies
├── experiment_index.jsonl        # Append-only 1-line JSON registry of every archived run
├── env/                          # Tested pip/uv locks, GPU diagnostics, CUDA/driver snapshots
├── figures/                      # Publication-ready figures (BOTH 300-DPI .png AND vector .pdf/.svg + source .csv)
├── tables/                       # LaTeX-ready (.tex) and machine-readable (.csv/.json) summary tables
└── runs/
    └── <run_id>/
        ├── run_meta.json         # Mandatory provenance & hardware envelope (Section 2)
        ├── command.txt           # Exact CLI invocation
        ├── git_diff.patch        # Uncommitted diff if repo was dirty (omitted if clean)
        ├── console.log           # Full stdout/stderr (with secrets scrubbed)
        ├── metrics.json          # Complete counts, ratios, statistical tests, slices
        └── artifacts/            # Suite CSVs, curves, failure tables, manifests, plots

local_traces/                     # GITIGNORED — never commit to public Git
└── <run_id>/
    ├── raw_responses.jsonl       # Unredacted Pass A/B/probe raw model strings & token logprobs
    ├── case_traces.jsonl         # Full per-case traces (including SROIE/public dataset records)
    └── debug/                    # Crops, masks, visual diffs, failure collages
```

- **Google Colab Mirroring:** Every Colab notebook/script MUST mount Google Drive (e.g., `/content/drive/MyDrive/PatramGuard_Artifacts/`) and write/sync both `paper_artifacts/runs/<run_id>/` and `local_traces/<run_id>/` directly to Drive with **per-case incremental checkpointing** so session disconnects never lose GPU work or measurements.

---

## 2. Mandatory Metadata Envelope (`run_meta.json`)

Every run under `paper_artifacts/runs/<run_id>/` MUST include a `run_meta.json` containing:

1. **Identity & Lifecycle:** `run_id`, `started_at_utc`, `finished_at_utc`, `duration_sec`, `exit_code`, `stage` (`smoke` | `test` | `pilot` | `localisation_pilot` | `splits` | `fit` | `threshold` | `select` | `benchmark` | `audit` | `ablation` | `repro`), `reader` (`patram` | `fixture`), `run_status` (`complete` | `partial` | `failed` | `unavailable`), and `scientific_status` (`dev` | `frozen_primary` | `frozen_repro` | `exploratory_post_hoc`).
2. **Code & Config Provenance:** exact `command`, `git_commit`, `git_dirty` (bool), config file path + SHA-256, prompt file paths + SHA-256s, parser versions, random seed (`24122026`), enabled/disabled policies + unavailability reasons.
3. **Model & Data Provenance:** `model_id`, pinned 40-char `PATRAM_REVISION` SHA, `dtype` (`bfloat16`), decoding settings (`do_sample`, `max_new_tokens` per pass), image preprocessing settings (max resolution/pixels, Pillow version, blur radius), dataset names + pinned commit SHAs, manifest hashes, expected vs actual case counts.
4. **Hardware & Compute Telemetry:** runtime host (`local` | `colab`), GPU name (e.g., `NVIDIA L4`, `NVIDIA RTX PRO 6000`, `A100`, `CPU`), compute capability, VRAM total GB, `peak_vram_allocated_gb`, `peak_vram_reserved_gb`, CUDA version, driver version, Python version, and versions of `torch`, `torchvision`, `transformers`, `pillow`, `scipy`, `scikit-learn`.
5. **Cost & Latency Accounting:** `raw_model_calls`, `logical_calls`, `cached_trace_reuses`, `retries`, `technical_failures`, input/output token stats (`min`, `p50`, `p95`, `max`, `total`), and per-stage wall-time (`p50`, `p95`, `mean`, `total`) broken down by Pass A, Pass B, Locate, Crop, Control Mask, Target Mask, Risk Scorer, and Verifier.
6. **Output Manifest:** list of all files saved in the run directory with their SHA-256 checksums.

Immediately after writing `run_meta.json`, append a compact summary line to `paper_artifacts/experiment_index.jsonl` and add a short dated entry to `paper_artifacts/EXPERIMENT_LOG.md` whenever a milestone, pilot, ablation, benchmark, or policy decision completes.

---

## 3. Paper-Grade Measurements & Artifacts to Capture

Whenever metrics, evaluations, or plots are produced, ALWAYS persist:

- **Full Counts & Rates (never percentages alone):** `N`, `C`, `W`, `A = C + W`, `R`, `U`, technical failures (both inside `R` and separately), accepted accuracy (`C/A`), accepted error (`W/A`), coverage (`A/N`), correct automatic yield (`C/N`), silent errors per 100 (`100*W/N`), review share (`R/N`), abstention share (`U/N`), human follow-up (`(R+U)/N`). Emit `null` in JSON and `N/A` in tables when `A == 0`.
- **Both Strict & Amount-Only Metrics** on invoices, plus per-scenario slices, the 41 `emphasis_misleading` subset, off-box advances, valid round-off / tax-inclusive slices, role-swap pair breakdowns (`both_correct`, `same_amount_both`, `any_wrong_approval`, `withheld`), and difficult-vs-guided photo retake recovery tables.
- **Statistical Uncertainty:**
  - Unrounded one-sided 95% exact binomial upper bound (`upper_error_95(W, A)`) with `W`, `A`, policy hash, population, and independence/descriptive disclaimer.
  - Exact two-sided McNemar test (`b`, `c` discordant counts, exact p-value) for paired policy comparisons.
  - Paired cluster bootstrap CIs (resampled by `base_id`, role-swap pair, or physical sheet, with recorded seed and repetition count).
- **Structured Error & Failure Taxonomy:** For every wrong approval, shared A+B error, false review, false abstention, localisation failure, or control-mask instability, log case ID, policy, expected vs predicted label/role/amount, primary + secondary reason codes, check outcomes, and failure category.
- **Dual-Format Figures + Backing Data:** Every generated chart MUST be saved as:
  1. High-resolution `.png` (300 DPI)
  2. Vector `.pdf` (and/or `.svg`) for LaTeX inclusion
  3. The exact plotting data `.csv` so figures can be restyled without re-running models.
- **Standalone vs Shared Cost Accounting:** When policies share cached A/B or B3E traces during evaluation, ALWAYS record both actual shared calls and true standalone deployment calls/latency per policy. Never label a cached trace as a fresh model run.

---

## 4. Scientific Integrity, Privacy & Tooling Guardrails

- **No Fabricated or Substituted Results:** Never present `fixture` / simulated runs as Patram model measurements. Every file and table MUST prominently tag `"reader": "fixture"` when simulated.
- **Strict Data Hygiene:**
  - Enforce the pixel-only allowlist (never pass metadata, gold labels, boxes, or scenario tags to readers/verifiers).
  - Never tune prompts, features, or thresholds on held-out test benchmarks or the locked `audit` split. Any post-hoc inspection or rerun after viewing test labels MUST be tagged `exploratory_post_hoc`.
  - Keep `all` comparison runs and timing measurements on a consistent GPU type when comparing latency across policies; log any cross-GPU (e.g., L4 vs G4) runs explicitly as cross-hardware checks.
- **Privacy & Security:** Never log or commit `HF_TOKEN`, API keys, credentials, PII, gated model weights, or raw SROIE receipt images/unredacted text into `paper_artifacts/` or Git.
- **Local Python Tooling:** Always use `uv` (`uv venv`, `uv pip`, `uv run`) locally rather than raw `pip`. (In Colab notebooks, respect preinstalled CUDA/PyTorch wheels or install pinned wheels cleanly and immediately snapshot `uv pip freeze` / `pip freeze` into `paper_artifacts/env/`.)
