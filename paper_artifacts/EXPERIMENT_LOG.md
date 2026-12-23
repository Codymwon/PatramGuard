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

