# PatramGuard — Which amount is actually due?

**BharatGen Patram Innovision 2026 · Track 3 · Zero Silent Errors**

PatramGuard extracts the payable amount explicitly printed on a single-page supplier invoice (or sale total on a receipt) for a **draft payment entry**, separating invoice total, prior advances/credits, and remaining balance due. Every request is routed to **`accept`**, **`review`**, or **`abstain`** — only verified `accept` outputs carry an exportable amount.

- **Frozen model:** `bharatgenai/Patram1.5-7B` in BF16 (no fine-tuning; isolated Pass A direct read + Pass B financial row transcript).
- **Policies:** `B0` (direct), `B0C` (conditional native confidence), `B1` (amount match), `B2` (role/label match), **`B3` (PatramGuard full reconciliation & 10-step precedence)**, `B4` (strict equation required), plus post-B3 extensions **`B3E`** (locate, 2× crop, paired control/target masks), **`B3R`** (fit-only L2 logistic residual risk ranker), and **`B3ER`** (combined).
- **Research archiving:** Every run is immutably archived under `paper_artifacts/runs/<run_id>/` and indexed in `paper_artifacts/experiment_index.jsonl` per [AGENTS.md](AGENTS.md).

---

## 1. Quickstart (Offline CPU — No GPU, Token, or Network Required)

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e ".[dev,risk]"

# Run all 53 automated tests (T01–T44 + scorer, McNemar, allowlist, CLI, hygiene)
.venv/bin/python -m pytest -q

# Offline T01–T05 smoke evaluation (fixture mode: 3 accept, 1 review, 1 abstain on B3)
.venv/bin/python evaluate.py --suite smoke --reader fixture --out results/smoke

# Single-image CLI (fixture mode)
.venv/bin/python -m patramguard.infer --image examples/advance.png --task invoice_payable --reader fixture

# Interactive reviewer UI (fixture mode — Simulated readings · software test only)
.venv/bin/python -m streamlit run app.py -- --reader fixture
```

---

## 2. Google Colab GPU Workflow (L4 24 GB / G4 96 GB)

1. Accept gated access on Hugging Face for [`bharatgenai/Patram1.5-7B`](https://huggingface.co/bharatgenai/Patram1.5-7B) and store a read-only `HF_TOKEN` in **Colab Secrets**.
2. Mount Google Drive (`/content/drive/MyDrive/PatramGuard_Artifacts/`) so `HF_HOME` caches model weights across sessions and `paper_artifacts/` + `local_traces/` mirror automatically.
3. Install the GPU stack (`torch==2.10.0`, `torchvision==0.25.0`, `transformers==4.57.6`, plus `accelerate`, `einops`, `huggingface_hub`, `datasets` — inspect Colab's preinstalled CUDA/Blackwell wheels before reinstalling on G4).
4. **Milestone 2 (Colab L4):** Run the SHA pinner and 40-call Format Pilot:
   ```bash
   python scripts/colab_milestone2_pilot.py
   ```
5. **Milestones 4–6 & 8 (Colab G4 recommended):** Fit/threshold/compare risk splits, freeze settings, run final evaluation and locked audit:
   ```bash
   python -m patramguard.risk fit --config config/dev.json --split fit --traces <fit_traces.jsonl>
   python -m patramguard.risk threshold --config config/dev.json --split threshold --traces <thr_traces.jsonl>
   python -m patramguard.select_policy --config config/dev.json --split compare --summary <cmp_summary.json>
   python -m patramguard.freeze --config config/dev.json --out config/frozen.json
   python evaluate.py --config config/frozen.json --suite all --fresh --out results/final
   python evaluate.py --config config/frozen.json --suite audit --fresh --out results/audit
   ```

---

## 3. Physical 30-Sheet Phone Capture Pack

```bash
# Generate 30 printable A4 sheets, combined PDF, shot list, answer key, and pending manifest
.venv/bin/python -m patramguard.photos prepare --out work/phone_pack

# After printing, marking S11–S25, photographing 60 shots, and completing collection_log_template.json:
.venv/bin/python -m patramguard.photos ingest \
  --raw-dir work/phone_raw \
  --log work/phone_pack/collection_log_template.json \
  --answer-key work/phone_pack/answer_key.json \
  --out-dir work/phone_sanitised \
  --manifest data/manifests/photos.json

# Verify EXIF stripping, non-digital pixel hashes, and human provenance confirmation
.venv/bin/python -m patramguard.photos validate --manifest data/manifests/photos.json
```

See [work/phone_pack/SHOT_LIST_AND_INSTRUCTIONS.md](work/phone_pack/SHOT_LIST_AND_INSTRUCTIONS.md) for the complete per-sheet marking and shooting checklist.

---

## 4. Scope & Limitations

- Single-page upright or mildly skewed English invoices/receipts with Indian grouping and GST terminology.
- Accepted invoice outputs are **draft payment entries** labelled *"Printed amount, ledger check required"*; PatramGuard never authorizes payments, writes to ledgers, or substitutes calculated remainders for obscured print.
- See [DATASETS.md](DATASETS.md) for dataset licences, attribution, and privacy rules.
