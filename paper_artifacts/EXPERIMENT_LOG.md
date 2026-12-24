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


