# PatramGuard Experiment Log

Chronological record of every archived milestone, pilot, ablation, benchmark, and policy decision.

## 20261223_210353_smoke_smoke_fixture
- **Timestamp (UTC):** 2026-12-23T21:03:53.957453+00:00 → 2026-12-23T21:03:58.055171+00:00 (4.0977s)
- **Stage / Reader / Status:** `smoke` / `fixture` / `complete` (`dev`)
- **Hardware:** NVIDIA GeForce RTX 3060 Laptop GPU (local)
- **Command:** `evaluate.py --suite smoke --reader fixture --out results/smoke`
- **Note:** Offline T01–T05 smoke evaluation (fixture mode: 3 accept, 1 review, 1 abstain on B3)

## 20261223_210358_splits_challenges
- **Timestamp (UTC):** 2026-12-23T21:03:58.920022+00:00 → 2026-12-23T21:04:05.860739+00:00 (6.9407s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** NVIDIA GeForce RTX 3060 Laptop GPU (local)
- **Command:** `/home/aadith/Hackathon Projects/PatramGuard/patramguard/challenges.py --config config/dev.json --make-splits --make-role-pairs`
- **Note:** Generated isolated split manifests and/or 40 pixel-verified role-swap pairs

## 20261223_210406_splits_phone_pack_prepare
- **Timestamp (UTC):** 2026-12-23T21:04:06.155344+00:00 → 2026-12-23T21:04:10.313894+00:00 (4.1586s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** NVIDIA GeForce RTX 3060 Laptop GPU (local)
- **Command:** `/home/aadith/Hackathon Projects/PatramGuard/patramguard/photos.py prepare --out work/phone_pack`
- **Note:** Prepared 30-sheet physical print pack

## 20261223_212547_pilot_fmt4way
- **Timestamp (UTC):** 2026-12-23T21:25:47.504747+00:00 → 2026-12-23T21:31:13.699930+00:00 (326.1952s)
- **Stage / Reader / Status:** `pilot` / `patram` / `complete` (`dev`)
- **Hardware:** NVIDIA L4 (`sm_89`, 22.03 GB total, **16.43 GB peak allocated / 16.87 GB reserved**, `torch 2.14.1+cu130`, `transformers 4.57.6`) (colab)
- **Pinned SHAs:** Patram `02bef1fe7f87ee19288aacca852a7314567e3d96`, Hyperbots `bc8c4904063f27b4853d1b72fab98e939760a1cc`, SROIE `bffe40c26759f3376ec2b3ae9031dbba54cd587c`
- **Command:** `evaluate.py --config config/dev.json --suite pilot --reader patram --out results/pilot`
- **Key Findings:**
  - **Pass B (`table` vs `json`):** OCR 3.0 Markdown `table` achieved **0/10 parse errors and 9/10 exact row-count matches** (5.1–9.4s/page, 45–100 tokens) vs `json` **8/10 parse errors**.
  - **Pass A (`plain` vs `json`):** `plain` achieved 5/5 correct accepts on clean/roundoff/tax-inclusive/advance bills (2.4–3.7s/page), exposed 2 prose-role outputs (`pilot_05`, `pilot_07`) and 2 pipe/refusal mismatches (`pilot_04`, `pilot_06`). `json` copied the literal `"state":"missing"` prompt example on 6/10 pages (24 tokens) and emitted 2-token non-JSON on 4/10 pages.
  - **B0C Confidence Check:** Verified `unavailable` from pinned `examples/hf_examples.py` (text-only `post_process_image_text_to_text`, no documented per-value confidence score).
  - **Next Action:** Align `PatramReader` 100% to `examples/hf_examples.py`, fix prompt wording on dev set only, and run Format Pilot v2 + Localisation Pilot (`dev_loc_11..20`).

## 20261223_214902_pilot_fmt4way_v2 (Supersedes 20261223_212547_pilot_fmt4way)
- **Timestamp (UTC):** 2026-12-23T21:49:02.416231+00:00 → 2026-12-23T21:52:57.874539+00:00 (235.4583s)
- **Stage / Reader / Status:** `pilot` / `patram` / `complete` (`dev`)
- **Hardware:** NVIDIA L4 (`16.43 GB` peak allocated / `16.90 GB` reserved) (colab)
- **Key Findings:**
  - **Pass A (`json` vs `plain`):** `json` achieved **10/10 zero parse errors**, **8/10 direct accuracy**, and **2/2 native abstentions** on obscured balances (`pilot_05`, `pilot_06`), whereas `plain` hallucinated computed/gross amounts on both obscured balances (with 50–100× lower aligned token logprobs: `-0.44/-1.59` and `-0.21/-0.75` vs `-0.002..-0.009` on real printed figures).
  - **Pass B (`json` vs `table`):** Both achieved 10/10 zero parse errors. However, `table` emitted `Summary cut off: unknown` on 8/8 clean pages (which conservatively triggers `INCOMPLETE_EVIDENCE` review on 100% of clean pages), whereas `json` emitted `"summary_cut_off": false` accurately on 10/10 complete pages.
  - **Dev Verifier Bugs Caught & Fixed:** (1) `roles.py` matched `"Final price (incl. GST)"` to `tax_total` instead of `invoice_total` (fixed rule ordering); (2) `verify.py` fell back to gross `Invoice total` when an explicit `Balance due` row was obscured and an off-box advance was missed (fixed to abstain `UNREADABLE_TARGET`).
  - **Frozen Format Selection:** **`Pass A = json`, `Pass B = json`** -> **9/10 exact B3 dev match, 0 silent errors (`W=0`)** (and safe `INCOMPLETE_EVIDENCE` review on the 1 missed off-box stamp `pilot_04`).
  - **Token Logprob Alignment:** **8/8 (100%)** of `found` Pass A `json` outputs aligned cleanly to exact amount substrings -> `B3R` enabled for `fit`/`threshold`/`compare` on Colab G4 with `include_token_features=True`.

## 20261223_215257_localisation_pilot_boxes_vs_ids
- **Timestamp (UTC):** 2026-12-23T21:52:57.978973+00:00 → 2026-12-23T21:56:40.532411+00:00 (222.5534s)
- **Stage / Reader / Status:** `localisation_pilot` / `patram` / `complete` (`dev`)
- **Hardware:** NVIDIA L4 (colab)
- **Key Findings:** Native 0–1000 boxes (`boxes`): **0/10** clean target enclosures (7/10 `[0,0,0,0]`, 3/10 template coordinates with 0.0 IoU). Connected-component margin IDs (`ids`): **0/10** clean enclosures (repeated `R1`/`R2` or `R12`/`R12`). Per predeclared protocol (`>=7/10` floor), **`B3E` and `B3ER` are cleanly disabled**.

## 20261223_224024_test_batch_parity_bs8
- **Timestamp (UTC):** 2026-12-23T22:40:24.023851+00:00 → 2026-12-23T22:40:24.025130+00:00 (0.0013s)
- **Stage / Reader / Status:** `test` / `patram` / `complete` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-80GB (colab)
- **Command:** `scripts/verify_batch_parity.py --batch-size 8`
- **Note:** Batch parity bs=8: B3=8/8, speedup=2.46x, peak_vram=30.198GB, fallback=0

## 20261223_234925_fit_b3r_fit
- **Timestamp (UTC):** 2026-12-23T23:49:25.732845+00:00 → 2026-12-23T23:49:25.734832+00:00 (0.002s)
- **Stage / Reader / Status:** `fit` / `patram` / `unavailable` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-80GB (colab)
- **Command:** `scripts/colab_g4_pipeline.py --stage splits --batch-size 8`
- **Note:** Insufficient B3-accepted fit classes: wrong=0, correct=667 (required >= 30 each)

## 20261223_234925_threshold_b3r_sweep
- **Timestamp (UTC):** 2026-12-23T23:49:25.846885+00:00 → 2026-12-23T23:49:25.847988+00:00 (0.0011s)
- **Stage / Reader / Status:** `threshold` / `patram` / `unavailable` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-80GB (colab)
- **Command:** `scripts/colab_g4_pipeline.py --stage splits --batch-size 8`
- **Note:** No B3R operating threshold qualified; B3R excluded from selection

## 20261223_234925_select_compare_200
- **Timestamp (UTC):** 2026-12-23T23:49:25.967994+00:00 → 2026-12-23T23:49:25.992414+00:00 (0.0244s)
- **Stage / Reader / Status:** `select` / `patram` / `complete` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-80GB (colab)
- **Command:** `scripts/colab_g4_pipeline.py --stage splits --batch-size 8`
- **Note:** B3 had 0 wrong approvals on the comparison split; no evidence of gain from extensions

## 20261224_052209_splits_phone_drive_28_sanitise *(superseded by `20261224_053128_splits_phone_drive_28_audited_final`)*
- **Timestamp (UTC):** 2026-12-24T05:22:09.650868+00:00 → 2026-12-24T05:24:08.089105+00:00 (118.4382s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** NVIDIA GeForce RTX 3060 Laptop GPU (local)
- **Command:** `python scripts/process_phone_drive.py`
- **Note:** Preliminary draft sanitisation & audit of 28 real Samsung Galaxy S23 photos before user confirmation of `S03`/`S09` pen-noise labels and `human_provenance_confirmed=true`. Superseded by `20261224_053128_splits_phone_drive_28_audited_final`.

## 20261224_053128_splits_phone_drive_28_audited_final
- **Timestamp (UTC):** 2026-12-24T05:31:28.862998+00:00 → 2026-12-24T05:31:59.349382+00:00 (30.4864s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** NVIDIA GeForce RTX 3060 Laptop GPU (local)
- **Command:** `python scripts/process_phone_drive.py`
- **Note:** Finalized & T41-validated audited phone manifest `data/manifests/photos.json` (14 sheets / 28 Samsung Galaxy S23 captures: 14 `accept` incl. `S03`/`S09` accidental pen-noise, 14 unsafe `review`); packaged `work/PatramGuard_phone_sanitised_28.zip` (152.82 MB, SHA-256 `102f0593...`) for Colab Drive auto-extraction; froze `config/frozen.json` (`policy_hash`: `b9a8e78d29acfada0d420b0767e2857a3f2783c5894580da42407595d9675e96`, `selected_policy="B3"`, `photos.status="audited"`), and verified 57/57 pytest passing.

## 20261224_095457_audit_audit
- **Timestamp (UTC):** 2026-12-24T09:54:57.775047+00:00 → 2026-12-24T10:16:41.511218+00:00 (1303.7362s)
- **Stage / Reader / Status:** `audit` / `patram` / `complete` (`frozen_primary`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab, `peak_vram_allocated_gb=30.1957`, `batch_size=8`)
- **Command:** `evaluate.py --config config/frozen.json --suite audit --fresh --batch-size 8 --out results/audit`
- **Note:** Locked 500-invoice independent audit on single preselected policy `B3` (`policy_hash=b9a8e78d...`): `N=500, C=274, W=0, A=274, R=171, U=55` (`accepted_accuracy=100.00%`, `accepted_error=0.00%`, `coverage=54.80%`, exact unrounded `upper_error_95=1.0874%`, `below_1pct_at_95_confidence=false` because `A=274 < 299`).

## 20261224_101909_benchmark_all & 20261224_102939_benchmark_all *(partial/aborted — superseded)*
- **Timestamp (UTC):** 2026-12-24T10:19:09+00:00 & 2026-12-24T10:29:39+00:00
- **Stage / Reader / Status:** `benchmark` / `patram` / `partial` (`frozen_primary`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab)
- **Note:** Two interrupted Colab `--stage all` / `--stage repro` attempts prior to completion; preserved with explicit `run_meta.json` and superseded by `20261224_105317_benchmark_all` and `20261224_112314_benchmark_all`.

## 20261224_105317_benchmark_all
- **Timestamp (UTC):** 2026-12-24T10:53:17.569607+00:00 → 2026-12-24T11:22:38.196215+00:00 (1760.6266s)
- **Stage / Reader / Status:** `benchmark` / `patram` / `complete` (`frozen_primary`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab, `peak_vram_allocated_gb=30.1957`, `batch_size=8`, `raw_calls=1296`)
- **Command:** `evaluate.py --config config/frozen.json --suite all --fresh --batch-size 8 --out results/final`
- **Note:** Frozen final evaluation across all 6 suites (`N=648` images × 5 policies `B0..B4` = 3,240 decisions):
  - `photos` (28 real Galaxy S23 photos): `B0/B1/B2 W=14/28 (50.0% err)` → `B3 C=13, W=0, A=13, R=15, U=0 (100.0% acc; 14/14 unsafe caught; McNemar p=1.22e-4)`. Single valid non-accept (`S05_difficult`, real motion blur) caught safely as `ARITHMETIC_CONFLICT` and cleanly accepted on sharp retake `S05_guided`.
  - `stress` (240 counterfactuals): `B0 W=40/200 (20.0% err)` → `B3 C=112, W=0, A=112, R=89, U=39 (100.0% acc, UB95=2.64%; McNemar p=1.82e-12; cluster bootstrap diff=-16.67% [-16.67%, -16.67%])`.
  - `roles` (80 pages / 40 pairs): `B0 C=80, W=0` → `B3 C=79, W=0, R=1 (100.0% acc, 39/40 both correct, 0 wrong approvals)`.
  - `receipts` (100 SROIE test): `B0 W=9/100 (9.0% err)` → `B3 C=39, W=1, A=40, R=59, U=1 (97.5% acc; McNemar p=0.00781; single error is 0.01 RM rounding on X51008099100)`; `B4 C=26, W=0 (100.0% acc)`.
  - `invoices` (100 Hyperbots clean) & `invoices_blur` (100 blurred): **Amount-only `B3 W=0/18 (100.0%)` clean & `W=0/27 (100.0%)` blur**; strict-role `B3 W=5` clean / `W=6` blur (all 100% exact dollar amounts where printed `"Amount Due"`/`"Total Due"` on zero-deposit bills mapped to `balance_due` vs dataset label `total`), eliminated by `B4 (W=0/11 clean, W=0/17 blur = 100.0% strict acc)`. Fail-closed Pass B JSON parse errors (`Tech=56` clean, `40` blur) explain lower coverage on dense multi-currency layouts.

## 20261224_112314_benchmark_all
- **Timestamp (UTC):** 2026-12-24T11:23:14.273327+00:00 → 2026-12-24T11:52:34.905719+00:00 (1760.6324s)
- **Stage / Reader / Status:** `benchmark` / `patram` / `complete` (`frozen_repro`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab, `peak_vram_allocated_gb=30.1957`, `batch_size=8`, `raw_calls=1296`)
- **Command:** `evaluate.py --config config/frozen.json --suite all --fresh --batch-size 8 --out results/repro`
- **Note:** Clean independent reproduction of frozen `suite=all`: **3,240 / 3,240 bit-for-bit exact match** vs `20261224_105317_benchmark_all` (`n_differences=0`, `exact_reproduction=true`). Exported dual-format figures to `paper_artifacts/figures/` and LaTeX/CSV tables to `paper_artifacts/tables/`.


## 20261224_121917_test_review_fixture
- **Timestamp (UTC):** 2026-12-24T12:19:17.007220+00:00 → 2026-12-24T12:19:35.239590+00:00 (18.2323s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `uv --cache-dir .uv-cache run --no-sync python work/review_checks.py fixture`
- **Note:** Offline fixture regression and focused verifier safety probes. See metrics for unexpected accepts. No Patram calls.

## 20261224_122201_repro_review_saved_decisions
- **Timestamp (UTC):** 2026-12-24T12:22:01.930591+00:00 → 2026-12-24T12:22:11.801971+00:00 (9.8714s)
- **Stage / Reader / Status:** `repro` / `patram` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `uv --cache-dir .uv-cache run --no-sync python work/review_checks.py records`
- **Note:** Post-hoc reconciliation of saved Patram decisions, counts, grouped paired diagnostics and provenance. No new inference or locked audit execution.

## 20261224_122424_repro_review_outcomes
- **Timestamp (UTC):** 2026-12-24T12:24:24.143023+00:00 → 2026-12-24T12:24:28.283014+00:00 (4.14s)
- **Stage / Reader / Status:** `repro` / `patram` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `uv --cache-dir .uv-cache run --no-sync python work/review_figure.py`
- **Note:** Six-suite post-hoc outcome breakdown from archived Patram counts. No new inference.

### 2026-12-24 · Post-hoc review of the frozen comparison

The [review and prioritized fixes](REVIEW_20261224.md) distinguish wrong numeric answers from approvals on cases requiring review. Across the six suites, B3 prevented 70 strict errors relative to B0 and withheld 177 correct answers. The strongest benefit was on conflicting evidence. Clean invoice coverage missed the proposal target. The three archived checks above used no new model calls. Scripted verifier counterexamples are fixture findings only. The selected policy and locked audit remain unchanged.
## 20261224_145015_test_offline
- **Timestamp (UTC):** 2026-12-24T14:50:15.349899+00:00 → 2026-12-24T14:50:17.513973+00:00 (2.1641s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py tests/test_safety_v2.py tests/test_t01_t28_core.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261224_145405_smoke_infer
- **Timestamp (UTC):** 2026-12-24T14:54:05.314731+00:00 → 2026-12-24T14:54:05.344705+00:00 (0.03s)
- **Stage / Reader / Status:** `smoke` / `patram` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.infer --image /tmp/pytest-of-aadith/pytest-12/test_cli_infer_fixture_and_no_0/examples/advance.png --task invoice_payable`
- **Note:** unfinished_command

## 20261224_145405_pilot_pilot
- **Timestamp (UTC):** 2026-12-24T14:54:05.977444+00:00 → 2026-12-24T14:54:05.978280+00:00 (0.0008s)
- **Stage / Reader / Status:** `pilot` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite pilot --reader fixture --out /tmp/pytest-of-aadith/pytest-12/test_evaluate_rejects_fixture_0/pilot`
- **Note:** unfinished_command

## 20261224_145406_benchmark_all
- **Timestamp (UTC):** 2026-12-24T14:54:06.770517+00:00 → 2026-12-24T14:54:06.771334+00:00 (0.0008s)
- **Stage / Reader / Status:** `benchmark` / `fixture` / `failed` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite all --reader fixture --out /tmp/pytest-of-aadith/pytest-12/test_evaluate_rejects_fixture_0/all`
- **Note:** unfinished_command

## 20261224_145354_test_offline
- **Timestamp (UTC):** 2026-12-24T14:53:54.004579+00:00 → 2026-12-24T14:54:12.062889+00:00 (18.0583s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_095115_test_offline
- **Timestamp (UTC):** 2026-12-26T09:51:15.313024+00:00 → 2026-12-26T09:51:26.214438+00:00 (10.9014s)
- **Stage / Reader / Status:** `test` / `fixture` / `failed` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py tests/test_repro_v2.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_095137_test_offline
- **Timestamp (UTC):** 2026-12-26T09:51:37.535558+00:00 → 2026-12-26T09:51:44.990923+00:00 (7.4554s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py tests/test_repro_v2.py -k reviewer`
- **Note:** Offline fixture and software tests only. No Patram generation.

### Streamlit regression check

The UI probe in `20261226_095115_test_offline` failed before loading the reviewer because the test used a relative path. The corrected probe passed in `20261226_095137_test_offline`. Both fixture records are preserved. No model results were changed.
## 20261226_095758_test_offline
- **Timestamp (UTC):** 2026-12-26T09:57:58.840781+00:00 → 2026-12-26T09:58:05.754098+00:00 (6.9133s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py tests/test_repro_v2.py -k 'escape_archive or signed_rows or receipt_export or source_release'`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_100147_smoke_infer
- **Timestamp (UTC):** 2026-12-26T10:01:47.195794+00:00 → 2026-12-26T10:01:47.224707+00:00 (0.0289s)
- **Stage / Reader / Status:** `smoke` / `patram` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.infer --image '[PRIVATE_INPUT]' --task invoice_payable`
- **Note:** command_rejected

## 20261226_100147_pilot_pilot
- **Timestamp (UTC):** 2026-12-26T10:01:47.910636+00:00 → 2026-12-26T10:01:47.911737+00:00 (0.0011s)
- **Stage / Reader / Status:** `pilot` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite pilot --reader fixture --out /tmp/pytest-of-aadith/pytest-3/test_evaluate_rejects_fixture_0/pilot`
- **Note:** command_rejected

## 20261226_100148_benchmark_all
- **Timestamp (UTC):** 2026-12-26T10:01:48.711978+00:00 → 2026-12-26T10:01:48.713204+00:00 (0.0012s)
- **Stage / Reader / Status:** `benchmark` / `fixture` / `failed` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite all --reader fixture --out /tmp/pytest-of-aadith/pytest-3/test_evaluate_rejects_fixture_0/all`
- **Note:** command_rejected

## 20261226_100142_splits_phone_validate
- **Timestamp (UTC):** 2026-12-26T10:01:42.048601+00:00 → 2026-12-26T10:01:52.288010+00:00 (10.2394s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.photos validate --manifest data/manifests/photos.json`
- **Note:** Photo integrity check

## 20261226_100136_test_offline
- **Timestamp (UTC):** 2026-12-26T10:01:36.343384+00:00 → 2026-12-26T10:01:58.806974+00:00 (22.4636s)
- **Stage / Reader / Status:** `test` / `fixture` / `failed` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_100410_repro_source_release
- **Timestamp (UTC):** 2026-12-26T10:04:10.084311+00:00 → 2026-12-26T10:04:10.777939+00:00 (0.6936s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/build_release.py`
- **Note:** Local source-only export. No model calls or publishing.

## 20261226_100416_smoke_infer
- **Timestamp (UTC):** 2026-12-26T10:04:16.169611+00:00 → 2026-12-26T10:04:16.199451+00:00 (0.0298s)
- **Stage / Reader / Status:** `smoke` / `patram` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.infer --image '[PRIVATE_INPUT]' --task invoice_payable`
- **Note:** command_rejected

## 20261226_100416_pilot_pilot
- **Timestamp (UTC):** 2026-12-26T10:04:16.898420+00:00 → 2026-12-26T10:04:16.899306+00:00 (0.0009s)
- **Stage / Reader / Status:** `pilot` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite pilot --reader fixture --out /tmp/pytest-of-aadith/pytest-4/test_evaluate_rejects_fixture_0/pilot`
- **Note:** command_rejected

## 20261226_100417_benchmark_all
- **Timestamp (UTC):** 2026-12-26T10:04:17.672464+00:00 → 2026-12-26T10:04:17.673536+00:00 (0.0011s)
- **Stage / Reader / Status:** `benchmark` / `fixture` / `failed` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite all --reader fixture --out /tmp/pytest-of-aadith/pytest-4/test_evaluate_rejects_fixture_0/all`
- **Note:** command_rejected

## 20261226_100405_test_offline
- **Timestamp (UTC):** 2026-12-26T10:04:05.059687+00:00 → 2026-12-26T10:04:28.334614+00:00 (23.2749s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_100612_repro_release_integrity
- **Timestamp (UTC):** 2026-12-26T10:06:12.980980+00:00 → 2026-12-26T10:06:29.946598+00:00 (16.9656s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/release_check_100410.py`
- **Note:** Rebuilt the source ZIP, checked wheel, clean offline tests, role pixels and original archive pins.


## 2026-12-26 · Post-freeze software and release checks

The v2 changes address the fixture counterexamples and the provenance gaps identified in the 24 December review. They carry a new parser and verifier version. No original benchmark, policy, manifest or audit result was replaced.

- The full fixture run `20261226_100136_test_offline` had 106 passes and one diagnostic mismatch. The check rejected the altered seed before the policy hash comparison. The corrected check and additional tests passed in `20261226_100405_test_offline` (110/110). Both runs remain archived. Expected missing-model and forbidden-fixture subprocess exits are part of the test suite.
- `20261226_100142_splits_phone_validate` validated the 28 stored views of 14 sheets without inference. The historical private mapping stays outside the source distribution.
- `20261226_100410_repro_source_release` created a 77-file allowlisted source tree and checksum list. A fresh offline Python 3.11.15 environment installed from the unpacked ZIP passed dependency checks and 110/110 tests. A public v2 freeze succeeded and the five simulated cases produced three correct approvals, zero wrong, one review and one abstention.
- `20261226_100612_repro_release_integrity` includes the separate clean-install summaries, the verification script and checksums. The ZIP rebuilt byte-for-byte, the wheel contained the expected code, prompts, fonts and licences, all 80 regenerated role images matched the pixel pins and the original primary, reproduction and audit output checksums matched. The recorded historical source mismatch remains unresolved.

These are software and artifact checks only. There was no live GPU inference, Colab session, new audit or performance comparison. The original benchmark limitations and the need for independently held-out evidence still apply.
## 20261226_102224_splits_expand_generate
- **Timestamp (UTC):** 2026-12-26T10:22:24.017701+00:00 → 2026-12-26T10:23:00.144285+00:00 (36.1266s)
- **Stage / Reader / Status:** `splits` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand generate --out work/expansion-development/render01`
- **Note:** ValueError

## 20261226_102314_splits_expand_generate
- **Timestamp (UTC):** 2026-12-26T10:23:14.710055+00:00 → 2026-12-26T10:23:15.976352+00:00 (1.2663s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand generate --dataset cards --out work/expansion-development/cards01`
- **Note:** Research expansion X1.0.0 generate / fixture

## 20261226_102316_splits_expand_generate
- **Timestamp (UTC):** 2026-12-26T10:23:16.973508+00:00 → 2026-12-26T10:24:02.294557+00:00 (45.321s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand generate --out work/expansion-development/render02`
- **Note:** Research expansion X1.0.0 generate / fixture

## 20261226_102701_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T10:27:01.260302+00:00 → 2026-12-26T10:27:03.092656+00:00 (1.8323s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/expansion-development/cards01/pack --out work/expansion-development/pilot01`
- **Note:** KeyError

## 20261226_102711_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T10:27:11.765886+00:00 → 2026-12-26T10:27:13.821708+00:00 (2.0558s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/expansion-development/cards01/pack --out work/expansion-development/pilot02`
- **Note:** Research expansion X1.0.0 run / fixture

## 20261226_102714_splits_expand_generate
- **Timestamp (UTC):** 2026-12-26T10:27:14.586050+00:00 → 2026-12-26T10:27:21.900197+00:00 (7.3141s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand generate --dataset study --out work/expansion-development/study01`
- **Note:** Research expansion X1.0.0 generate / fixture

## 20261226_102704_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T10:27:04.074371+00:00 → 2026-12-26T10:28:02.906303+00:00 (58.8319s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/expansion-development/render02/pack --out work/expansion-development/run01`
- **Note:** Research expansion X1.0.0 run / fixture

## 20261226_103224_test_offline
- **Timestamp (UTC):** 2026-12-26T10:32:24.327052+00:00 → 2026-12-26T10:32:35.110018+00:00 (10.783s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py tests/expansion`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_103329_test_offline
- **Timestamp (UTC):** 2026-12-26T10:33:29.699470+00:00 → 2026-12-26T10:33:43.703251+00:00 (14.0038s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py tests/expansion/test_workflow.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_150018_splits_expand_generate
- **Timestamp (UTC):** 2026-12-26T15:00:18.018540+00:00 → 2026-12-26T15:01:03.163716+00:00 (45.1452s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand generate --out work/x11-development`
- **Note:** Research expansion X1.1.0 generate / fixture

## 20261226_150103_splits_expand_generate
- **Timestamp (UTC):** 2026-12-26T15:01:03.782288+00:00 → 2026-12-26T15:01:10.663343+00:00 (6.8811s)
- **Stage / Reader / Status:** `splits` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand generate --dataset study --out work/x11-reserved`
- **Note:** Research expansion X1.1.0 generate / fixture

## 20261226_150111_test_expand_validate
- **Timestamp (UTC):** 2026-12-26T15:01:11.283101+00:00 → 2026-12-26T15:01:23.736688+00:00 (12.4536s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand validate --pack work/x11-development/pack --out work/x11-validation`
- **Note:** Research expansion X1.1.0 validate / fixture

## 20261226_150630_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:06:30.719387+00:00 → 2026-12-26T15:07:32.550672+00:00 (61.8313s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/x11-development/pack --fresh --reader fixture`
- **Note:** TypeError

## 20261226_150909_smoke_infer
- **Timestamp (UTC):** 2026-12-26T15:09:09.409773+00:00 → 2026-12-26T15:09:09.442916+00:00 (0.0331s)
- **Stage / Reader / Status:** `smoke` / `patram` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.infer --image '[PRIVATE_INPUT]' --task invoice_payable`
- **Note:** command_rejected

## 20261226_150910_pilot_pilot
- **Timestamp (UTC):** 2026-12-26T15:09:10.376249+00:00 → 2026-12-26T15:09:10.377380+00:00 (0.0011s)
- **Stage / Reader / Status:** `pilot` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite pilot --reader fixture --out /tmp/pytest-of-aadith/pytest-7/test_evaluate_rejects_fixture_0/pilot`
- **Note:** command_rejected

## 20261226_150911_benchmark_all
- **Timestamp (UTC):** 2026-12-26T15:09:11.454591+00:00 → 2026-12-26T15:09:11.455880+00:00 (0.0013s)
- **Stage / Reader / Status:** `benchmark` / `fixture` / `failed` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite all --reader fixture --out /tmp/pytest-of-aadith/pytest-7/test_evaluate_rejects_fixture_0/all`
- **Note:** command_rejected

## 20261226_150846_test_offline
- **Timestamp (UTC):** 2026-12-26T15:08:46.745424+00:00 → 2026-12-26T15:09:21.560045+00:00 (34.8146s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_150939_smoke_expand_inspect
- **Timestamp (UTC):** 2026-12-26T15:09:39.337147+00:00 → 2026-12-26T15:09:39.348746+00:00 (0.0116s)
- **Stage / Reader / Status:** `smoke` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand inspect`
- **Note:** Research expansion X1.1.0 inspect / fixture

## 20261226_150843_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:08:43.259436+00:00 → 2026-12-26T15:09:50.977184+00:00 (67.7177s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/x11-development/pack --fresh --reader fixture`
- **Note:** Research expansion X1.1.0 run / fixture

## 20261226_150940_test_expand_parity
- **Timestamp (UTC):** 2026-12-26T15:09:40.067646+00:00 → 2026-12-26T15:09:54.236246+00:00 (14.1686s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand parity --pack work/x11-development/pack --dataset cards --batch-size 2`
- **Note:** Research expansion X1.1.0 parity / fixture

## 20261226_150954_test_expand_validate
- **Timestamp (UTC):** 2026-12-26T15:09:54.919155+00:00 → 2026-12-26T15:09:55.955261+00:00 (1.0361s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand validate --pack work/x11-reserved/pack`
- **Note:** Research expansion X1.1.0 validate / fixture

## 20261226_151000_repro_expand_report
- **Timestamp (UTC):** 2026-12-26T15:10:00.362073+00:00 → 2026-12-26T15:10:17.864126+00:00 (17.5021s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand report --run results/expansion/X1.1.0/20261226_150843_ablation_expand_run`
- **Note:** Research expansion X1.1.0 report / fixture

## 20261226_150951_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:09:51.876340+00:00 → 2026-12-26T15:10:54.854578+00:00 (62.9782s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/x11-development/pack --fresh --reader fixture`
- **Note:** Research expansion X1.1.0 run / fixture

## 20261226_151100_repro_expand_compare
- **Timestamp (UTC):** 2026-12-26T15:11:00.235614+00:00 → 2026-12-26T15:11:01.548048+00:00 (1.3124s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand compare --run results/expansion/X1.1.0/20261226_150951_ablation_expand_run --baseline results/expansion/X1.1.0/20261226_150843_ablation_expand_run`
- **Note:** Research expansion X1.1.0 compare / fixture

## 20261226_151544_smoke_infer
- **Timestamp (UTC):** 2026-12-26T15:15:44.690432+00:00 → 2026-12-26T15:15:44.720567+00:00 (0.0301s)
- **Stage / Reader / Status:** `smoke` / `patram` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.infer --image '[PRIVATE_INPUT]' --task invoice_payable`
- **Note:** command_rejected

## 20261226_151545_pilot_pilot
- **Timestamp (UTC):** 2026-12-26T15:15:45.628770+00:00 → 2026-12-26T15:15:45.629674+00:00 (0.0009s)
- **Stage / Reader / Status:** `pilot` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite pilot --reader fixture --out /tmp/pytest-of-aadith/pytest-8/test_evaluate_rejects_fixture_0/pilot`
- **Note:** command_rejected

## 20261226_151546_benchmark_all
- **Timestamp (UTC):** 2026-12-26T15:15:46.717787+00:00 → 2026-12-26T15:15:46.719396+00:00 (0.0016s)
- **Stage / Reader / Status:** `benchmark` / `fixture` / `failed` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite all --reader fixture --out /tmp/pytest-of-aadith/pytest-8/test_evaluate_rejects_fixture_0/all`
- **Note:** command_rejected

## 20261226_151523_test_offline
- **Timestamp (UTC):** 2026-12-26T15:15:23.146297+00:00 → 2026-12-26T15:15:56.823686+00:00 (33.6774s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

## 20261226_151516_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:15:16.467794+00:00 → 2026-12-26T15:16:23.877359+00:00 (67.4096s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/x11-development/pack --fresh --reader fixture`
- **Note:** Research expansion X1.1.0 run / fixture

## 20261226_151639_repro_source_release
- **Timestamp (UTC):** 2026-12-26T15:16:39.665028+00:00 → 2026-12-26T15:16:40.026621+00:00 (0.3616s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/build_release.py`
- **Note:** Local source-only export. No model calls or publishing.

## 20261226_151635_repro_expand_report
- **Timestamp (UTC):** 2026-12-26T15:16:35.554272+00:00 → 2026-12-26T15:16:51.146973+00:00 (15.5927s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand report --run results/expansion/X1.1.0/20261226_151516_ablation_expand_run`
- **Note:** Research expansion X1.1.0 report / fixture

## 20261226_151645_repro_expansion_install
- **Timestamp (UTC):** 2026-12-26T15:16:45.360404+00:00 → 2026-12-26T15:17:27.473305+00:00 (42.1129s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/verify_expansion_release.py work/20261226_151639_repro_source_release/PatramGuard.zip work/expansion-development/original.sha256`
- **Note:** Fresh offline uv install, isolated wheel import, regression and ZIP rebuild.

## 20261226_151624_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:16:24.682289+00:00 → 2026-12-26T15:17:29.219338+00:00 (64.537s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/x11-development/pack --fresh --reader fixture`
- **Note:** Research expansion X1.1.0 run / fixture

## 20261226_151734_repro_expand_compare
- **Timestamp (UTC):** 2026-12-26T15:17:34.339651+00:00 → 2026-12-26T15:17:35.876925+00:00 (1.5373s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand compare --run results/expansion/X1.1.0/20261226_151624_ablation_expand_run --baseline results/expansion/X1.1.0/20261226_151516_ablation_expand_run`
- **Note:** Research expansion X1.1.0 compare / fixture

## 20261226_151817_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:18:17.118362+00:00 → 2026-12-26T15:18:18.630772+00:00 (1.5124s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `partial` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/expansion-development/resume_smoke.py`
- **Note:** KeyboardInterrupt

## 20261226_151819_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:18:19.129154+00:00 → 2026-12-26T15:18:20.315048+00:00 (1.1859s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/expansion-development/resume_smoke.py`
- **Note:** Research expansion X1.1.0 run / fixture

## 20261226_151820_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:18:20.799368+00:00 → 2026-12-26T15:18:21.494095+00:00 (0.6947s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/expansion-development/resume_smoke.py`
- **Note:** Research expansion X1.1.0 run / fixture

## 20261226_151821_repro_expand_compare
- **Timestamp (UTC):** 2026-12-26T15:18:21.961076+00:00 → 2026-12-26T15:18:21.970499+00:00 (0.0094s)
- **Stage / Reader / Status:** `repro` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/expansion-development/resume_smoke.py`
- **Note:** ValueError

## 20261226_151816_test_x11_resume
- **Timestamp (UTC):** 2026-12-26T15:18:16.810187+00:00 → 2026-12-26T15:18:22.117059+00:00 (5.3069s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/expansion-development/resume_smoke.py`
- **Note:** Injected fixture interruption. Three reused predictions. Independent comparison refused as required.

## 20261226_151830_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:18:30.949671+00:00 → 2026-12-26T15:18:33.428710+00:00 (2.479s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `unavailable` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --pack work/x11-reserved/pack --reader fixture --fresh`
- **Note:** Expansion gate unavailable

## 20261226_151834_splits_expand_intake
- **Timestamp (UTC):** 2026-12-26T15:18:34.488999+00:00 → 2026-12-26T15:18:34.492920+00:00 (0.0039s)
- **Stage / Reader / Status:** `splits` / `fixture` / `unavailable` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand intake --source patrambench`
- **Note:** Expansion gate unavailable

## 20261226_151835_fit_expand_fit
- **Timestamp (UTC):** 2026-12-26T15:18:35.547581+00:00 → 2026-12-26T15:18:39.808187+00:00 (4.2606s)
- **Stage / Reader / Status:** `fit` / `fixture` / `unavailable` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand fit --run results/expansion/X1.1.0/20261226_151516_ablation_expand_run`
- **Note:** Expansion gate unavailable

## 20261226_151840_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T15:18:40.879402+00:00 → 2026-12-26T15:18:46.851425+00:00 (5.972s)
- **Stage / Reader / Status:** `ablation` / `fixture` / `unavailable` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.expand run --config config/expansion/short.json --reader fixture --fresh`
- **Note:** Expansion gate unavailable


## 2026-12-26 · X1.1.0 software and fixture decision

Reader = fixture. These runs check the experimental machinery. No GPU inference, independent language sign-off, camera data, real dataset scoring or holdout decisions were made. The original Track 3 reader and locked audit remain separate. The development question was whether two independent readings can recover a printed residual when an adjustment is missed. The simulated off-box omission is deliberately scripted. It does not estimate the frequency of such errors.

Runs 151516 and 151624 independently produced 8,283 case-policy decisions on 607 synthetic requests. The comparison at 151734 matched all keys. There were 2,516 simulated calls in the first run and zero live model calls. The first complete diagnostic pair at 150843 and 150951 also matched under its own code hash. Use 151635 for final chart and table exports. Results include 286 separate policy cohorts, with descriptive exact bounds and paired family resampling. No pooled generalization claim.

For the 46 scripted payable questions, direct accepted 28 correct and eight unsafe, with zero reviews and ten abstentions. X1 B3 accepted 26 correct, none unsafe, with 16 reviews and four abstentions. The guarded recovery policy accepted 28 correct, none unsafe, with 14 reviews and four abstentions. B4 accepted 18 correct with 24 reviews and four abstentions. The 240 bilingual variants and eight controls are distinct from the three fictional OCR examples. Four clear pilot DOBs were accepted correctly. Two conflicts were referred and two missing targets withheld. No threshold was fitted. Prior failure slices remain in their original archives. They were never used to tune this development exercise.

The archived software suite at 151523 passed 166 tests. The 151645 offline installation passed 166 again, reproduced the 125-input ZIP byte for byte and matched all 355 pre-work historical file digests. The 151816 fault injection interrupted 151817 after three cases. The resumed run used 15 simulated reads versus 24 fresh, preserving the checkpoint and matching all 56 decisions. The deliberate 151821 comparison rejection confirms that a resumed run cannot serve as an independent replicate. The large study, unavailable PatramBench intake, fixture risk fit and constrained fixture decoding each exited unavailable in 151830 through 151840.

**Decision** · Defer promotion for all tasks. Baseline and verifier losses, unverified Indic text, live transcript failures, low risk-class support, provider terms, real retakes and GPU parity remain open. No expansion is enabled by default. See docs/X1.md and docs/SOURCES.md for protocols and intake limits.

### Append-only corrections

- 20261226_102224_splits_expand_generate → 20261226_102314_splits_expand_generate · The draft PDF writer failed on an invalid colour. Repaired the palette before generating the pilot.
- 20261226_102701_ablation_expand_run → 20261226_102711_ablation_expand_run · The nonfinancial fixture lacked the separate evidence key. Diagnostic evidence now explicitly repeats B for fixtures.
- 20261226_102314_splits_expand_generate → 20261226_150018_splits_expand_generate · Replaced draft printable and script materials with the X1.1.0 development pack and embedded fonts.
- 20261226_102316_splits_expand_generate → 20261226_150018_splits_expand_generate · Draft X1.0.0 excluded the separate scripted OCR checks and independent capture check. Retain as a development draft.
- 20261226_102714_splits_expand_generate → 20261226_150103_splits_expand_generate · Draft study booklet replaced by the versioned X1.1.0 generation. Neither is eligible for scoring.
- 20261226_102704_ablation_expand_run → 20261226_151516_ablation_expand_run · Draft financial task scope and provisional batch logging. X1.1.0 isolates gross verification from residual-only adjustments, logs each case and adds the OCR cohort.
- 20261226_102711_ablation_expand_run → 20261226_151820_ablation_expand_run · Replaced provisional per-batch diagnostic nesting with individual case logs, using the X1.1.0 pilot.
- 20261226_150630_ablation_expand_run → 20261226_150843_ablation_expand_run · Scoring failed on per-batch search diagnostics. Each prediction now keeps the log for that request only.
- 20261226_151000_repro_expand_report → 20261226_151635_repro_expand_report · The original chart could hide coincident policy points. Updated figures display each policy on its own row. Counts are unchanged.
## 20261226_152052_repro_x11_delivery
- **Timestamp (UTC):** 2026-12-26T15:20:52.037214+00:00 → 2026-12-26T15:20:52.295369+00:00 (0.2582s)
- **Stage / Reader / Status:** `repro` / `fixture` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/expansion-development/delivery.py`
- **Note:** FileNotFoundError

## 20261226_152101_repro_x11_delivery
- **Timestamp (UTC):** 2026-12-26T15:21:01.910940+00:00 → 2026-12-26T15:21:06.540101+00:00 (4.6292s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/expansion-development/delivery.py`
- **Note:** Fixture delivery checked against run manifests, release and original file digests.

## 20261226_152131_repro_x11_delivery
- **Timestamp (UTC):** 2026-12-26T15:21:31.789864+00:00 → 2026-12-26T15:21:35.791724+00:00 (4.0019s)
- **Stage / Reader / Status:** `repro` / `fixture` / `complete` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' work/expansion-development/delivery.py`
- **Note:** Fixture delivery checked against run manifests, release and original file digests.


## 26 December 2026 · Final delivery cross-check

Reader = fixture. The final bundle is 20261226_152131_repro_x11_delivery. Source ZIP and experimental archives are unchanged by these packaging corrections.

- 20261226_152052_repro_x11_delivery → 20261226_152131_repro_x11_delivery · Delivery check included its still-open run folder. Exclude it by run ID.
- 20261226_152101_repro_x11_delivery → 20261226_152131_repro_x11_delivery · Delivery prose overstated withheld answerable requests. The saved recovery counts give 30 answerable minus 28 accepted, so two were withheld. The raw results and source ZIP did not change.


## 20261226_171417_smoke_expansion_preflight
- **Timestamp (UTC):** 2026-12-26T17:14:17.827132+00:00 → 2026-12-26T17:14:18.410110+00:00 (0.583s)
- **Stage / Reader / Status:** `smoke` / `patram` / `complete` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab)
- **Command:** `scripts/colab_expansion.py preflight`
- **Note:** Colab preflight passed on A100-SXM4-40GB (39.49 GB VRAM, CUDA 13.0, BF16 True, Pillow 11.3.0 RAQM True, exact `constraints-gpu.txt` pins, pinned `bharatgenai/Patram1.5-7B` rev `02bef1fe7f87ee19288aacca852a7314567e3d96`, suggested max batch=4).

## 20261226_171815_test_expand_parity
- **Timestamp (UTC):** 2026-12-26T17:18:15.051498+00:00 → 2026-12-26T17:23:29.048031+00:00 (313.9965s)
- **Stage / Reader / Status:** `test` / `patram` / `failed` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab, peak VRAM `17.7792 GB` allocated / `18.2812 GB` reserved)
- **Command:** `scripts/colab_expansion.py parity --dataset cards --batch-size 2`
- **Note:** Experiment 1B batch parity FAILED (`parity=false`, `exit=1`, `batch_fallbacks=0`, `36` generation attempts / `48` logical calls). Exact text match between `bs=2` and `bs=1` was `16/24` (`8/8` Pass A, `6/8` Pass B, `2/8` evidence); 8 calls diverged under batching (including `complete` flipping `false`/`true`). Also exposed X1.1.0 `core.py` prompt bug (`16/16 A.schema` failures because prose-only envelope lacked concrete JSON shape example). Locked `bs=1` for primary X1.1.0 runs; deferred `bs=4`.

## 20261226_172444_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T17:24:44.163318+00:00 → 2026-12-26T17:28:07.224033+00:00 (203.0607s)
- **Stage / Reader / Status:** `ablation` / `patram` / `complete` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab)
- **Command:** `scripts/colab_expansion.py run --dataset cards --batch-size 1 --fresh`
- **Note:** Experiment 1D unmodified X1.1.0 baseline on 8 fictional reading-club cards (`bs=1`, `24` raw Patram calls; Pass A `p50=1.3044s`, Pass B+evidence `p50=11.5604s`). Result: `0/8` accepted, `0/8` wrong approvals (`W=0`), `8/8` fail-closed `review/READ_FAILURE` (`18/24` technical failures: `8/8 A.schema`, `4/8 B.schema`, `4/8 B.cut_off`, `6/8 evidence.schema`, `1/8 evidence.cut_off`, `1/8 evidence.ok`). Preserved unmodified baseline cleanly; root cause is missing outer JSON template in `patramguard/tasks/core.py`.

## 20261226_172849_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T17:28:49+00:00 → 2026-12-26T17:39:26+00:00 (637.3907s)
- **Stage / Reader / Status:** `ablation` / `patram` / `complete` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab, peak VRAM `16.2361 GB` allocated / `16.7051 GB` reserved)
- **Command:** `scripts/colab_expansion.py run --dataset financial --batch-size 1 --fresh`
- **Note:** Experiment 1C financial development (`92` requests = `46` families × 2 tasks `invoice_payable` + `invoice_total`, `460` live Patram calls, `bs=1`, `0` retries, `0` fallbacks; Pass A `p50=1.5709s`, Pass B/variants `p50=0.5588s`).
  - **`invoice_payable` (`N=46`, `30` answerable):** `direct` `C=25, W=14, A=39 (64.1% acc)` → `original` `C=23, W=3, A=26 (88.5% acc; 3 currency-unit nulls)` → **`X1 B3` `C=26, W=0, A=26, R=16, U=4 (100.0% acc, 86.7% answerable cov, UB95=10.88%, McNemar vs direct p=0.000122)`** (blocked `14/14` wrong approvals, lost only `2` correct; matched-coverage `quality` `18/26 W=8`, `random` `15/26 W=11`).
  - **`invoice_total` (`N=46`, `38` answerable, same pixels):** `direct` `C=36, W=7, A=43 (83.7% acc)` → **`X1 B3` `C=36, W=0, A=36, R=10, U=0 (100.0% acc, 94.7% answerable cov, UB95=7.98%, McNemar vs direct p=0.015625)`** (blocked `7/7` wrong approvals, lost `2` correct, net `C` unchanged `36 -> 36`).
  - **Ablations on `invoice_payable`:** Removing arithmetic (`no_arithmetic`/`agreement`) raises `W` `0 → 3`; removing completeness (`no_completeness`) raises `W` `0 → 2`; removing currency (`no_currency`) raises `W` `0 → 2`; amount-only (`amount`) raises `W` `0 → 6`; `B4` achieves `C=20, W=0` (loses 6 correct approvals vs B3 with no extra error reduction).
  - **Pass B Reliability (`460` calls):** `A.ok=92/92 (100%)`, `capture.ok=92/92 (100%)`, full `B` parsed cleanly on `84/92 (91.3%)` (`72 ok, 8 null_fields, 4 cut_off, 4 schema, 4 semantic_inconsistency`). Compact single-letter `short` and `margin` collapsed `88/92 (95.7%)` to the 2-token literal `'null'`, rendering unconstrained `short`, `margin`, `evidence`, and `recovery` ineffective (`0` rescued).

## 20261226_174057_ablation_expand_run
- **Timestamp (UTC):** 2026-12-26T17:40:57+00:00 → 2026-12-26T17:43:55+00:00 (177.9825s)
- **Stage / Reader / Status:** `ablation` / `patram` / `partial` (`dev`)
- **Hardware:** NVIDIA A100-SXM4-40GB (colab)
- **Command:** `scripts/colab_expansion.py run --config config/expansion/short.json --batch-size 1 --fresh`
- **Note:** Experiment 1E schema-constrained decoding (`lm-format-enforcer==0.11.3` installed with zero dependency drift on `transformers==4.57.6`, `torch==2.14.1+cu130`). **Unavailable due to tokenizer incompatibility:** on `13/13` consecutive invoices (`100%`), constrained decoding escaped the `'null'` collapse to emit `'{"r":[{"l":"Invoice total","v":"₹'` and immediately terminated at token 25 right after the multibyte UTF-8 `₹` character (`13/13 constrained.syntax`, ~5.2s/call overhead). Cleanly interrupted and archived partial evidence to preserve GPU compute; `constrained` marked unavailable.

### 2026-12-26 · Session 1 Summary (Genuine Patram1.5-7B on NVIDIA A100-SXM4-40GB)
- **1A Preflight (`20261226_171417_smoke_expansion_preflight`):** Passed (`39.49 GB` VRAM, BF16, CUDA 13.0, Pillow 11.3.0 RAQM, exact `constraints-gpu.txt` pins, pinned rev `02bef1fe7f87ee19288aacca852a7314567e3d96`).
- **1B Batch Parity (`20261226_171815_test_expand_parity`):** FAILED at `bs=2` (`16/24` exact text match vs `bs=1`, `0` fallbacks; `bs=4` deferred, primary X1 evaluation locked to `bs=1`).
- **1C Financial Dev (`20261226_172849_ablation_expand_run`):** Flagship result — across `92` paired requests (`46` `invoice_payable` + `46` `invoice_total`), `X1 B3` achieved **`62/62` (`100.0%` accepted accuracy, `W=0`)**, blocking all `21/21` `direct` wrong approvals (`p=0.000122` on payable, `p=0.015625` on total) at the cost of only `2` correct approvals lost per task (`86.7%` / `94.7%` answerable coverage), decisively beating matched-coverage `quality` and `random` controls. Every individual B3 check ablation (`no_arithmetic`, `no_completeness`, `no_currency`, `amount`) re-introduced silent errors.
- **1D Cards Dev Baseline (`20261226_172444_ablation_expand_run`):** `0/8` accepted, `0/8` wrong approvals, `8/8` `READ_FAILURE` caused by genuine X1.1.0 prompt-template bug in `patramguard/tasks/core.py` (missing outer `Reading` JSON example; Patram actually read all 8 cards accurately including Malayalam conflict on C2 and native null on D1).
- **1E Pass B Reliability & Constrained Decoding (`20261226_174057_ablation_expand_run`):** Full descriptive JSON Pass B achieved `91.3%` valid parse (`84/92`), while compact single-letter `short`/`margin` collapsed `95.7%` (`88/92`) to `'null'`; `lm-format-enforcer==0.11.3` failed `13/13` at multibyte `₹` and is marked unavailable.
## 20261226_174550_smoke_infer
- **Timestamp (UTC):** 2026-12-26T17:45:50.339663+00:00 → 2026-12-26T17:45:50.370705+00:00 (0.031s)
- **Stage / Reader / Status:** `smoke` / `patram` / `failed` (`dev`)
- **Hardware:** CPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' -m patramguard.infer --image '[PRIVATE_INPUT]' --task invoice_payable`
- **Note:** command_rejected

## 20261226_174551_pilot_pilot
- **Timestamp (UTC):** 2026-12-26T17:45:51.156367+00:00 → 2026-12-26T17:45:51.157421+00:00 (0.001s)
- **Stage / Reader / Status:** `pilot` / `fixture` / `failed` (`dev`)
- **Hardware:** NVIDIA GeForce RTX 3060 Laptop GPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite pilot --reader fixture --out '[HOME]/Hackathon Projects/PatramGuard/local_traces/20261226_174524_test_offline/pytest-temp/test_evaluate_rejects_fixture_0/pilot'`
- **Note:** command_rejected

## 20261226_174551_benchmark_all
- **Timestamp (UTC):** 2026-12-26T17:45:51.988223+00:00 → 2026-12-26T17:45:51.989460+00:00 (0.0012s)
- **Stage / Reader / Status:** `benchmark` / `fixture` / `failed` (`exploratory_post_hoc`)
- **Hardware:** NVIDIA GeForce RTX 3060 Laptop GPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' '[HOME]/Hackathon Projects/PatramGuard/evaluate.py' --suite all --reader fixture --out '[HOME]/Hackathon Projects/PatramGuard/local_traces/20261226_174524_test_offline/pytest-temp/test_evaluate_rejects_fixture_0/all'`
- **Note:** command_rejected

## 20261226_174524_test_offline
- **Timestamp (UTC):** 2026-12-26T17:45:24.254686+00:00 → 2026-12-26T17:46:01.433537+00:00 (37.1788s)
- **Stage / Reader / Status:** `test` / `fixture` / `complete` (`exploratory_post_hoc`)
- **Hardware:** NVIDIA GeForce RTX 3060 Laptop GPU (local)
- **Command:** `'[HOME]/Hackathon Projects/PatramGuard/.venv/bin/python' scripts/test_offline.py`
- **Note:** Offline fixture and software tests only. No Patram generation.

