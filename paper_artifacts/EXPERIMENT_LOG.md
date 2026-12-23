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

