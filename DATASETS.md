# Datasets, Fonts, and Data Rights Attribution

PatramGuard uses only public, synthetic, or explicitly permitted fictional material. No real Aadhaar, PAN, bank, or medical records are used. Raw public receipt images and unredacted traces are excluded from Git (`.gitignore`).

## 1. Public Benchmarks

| Dataset | Source & Licence | Usage & Modifications |
|---|---|---|
| **Hyperbots Synthetic Invoice Totals** | [hyperbots-inc/synthetic-invoice-totals](https://huggingface.co/datasets/hyperbots-inc/synthetic-invoice-totals) · CC BY 4.0 · Attribution: Hyperbots Inc. | All 100 test pages evaluated under strict pixel-only allowlist (`invoice_payable`). Paired blur suite applies deterministic `Pillow.ImageFilter.GaussianBlur(radius=1.2)` without resizing; clean and blurred conditions are reported separately. |
| **ICDAR 2019 SROIE (jsdnrs edition)** | [jsdnrs/ICDAR2019-SROIE](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE) · CC BY 4.0 · Original competition paper: Huang et al., *ICDAR2019 Competition on Scanned Receipt OCR and Information Extraction* ([arXiv:2103.10213](https://arxiv.org/abs/2103.10213)). | Transfer task (`receipt_total`), exact numeric sale total only. Pre-inference eligibility screen excludes prohibited/missing records; deterministic `sha256("patramguard-v1|" + key)` selects exactly 100 eligible test receipts. Raw receipt images are never published in this repository. |

## 2. Project-Generated Synthetic & Physical Assets

- **Synthetic Indian GST Invoices (`dev` 20, `stress` 240, `roles` 80, `fit`/`threshold`/`compare`/`audit` 2,300):** 100% fictional supplier/buyer names, fictional GSTINs, and deterministic seed `24122026`.
- **Physical Phone Capture Pack (`photos`, 30 sheets × 2 views = 60 shots):** Fictional bills printed and photographed by the project author with EXIF stripped and provenance confirmed before audit. Marked `pending` until collected and validated.

## 3. Bundled Open-Source Fonts (`patramguard/assets/fonts/`)

Bundled to guarantee byte-for-byte identical Pillow rendering across Linux and Google Colab:
- **Noto Sans & Noto Serif** (`NotoSans-Regular.ttf`, `NotoSans-Bold.ttf`, `NotoSans-Italic.ttf`, `NotoSerif-Regular.ttf`, `NotoSerif-Bold.ttf`) — SIL Open Font License 1.1 (Google Noto Project).
- **DejaVu Sans Mono** (`DejaVuSansMono.ttf`, `DejaVuSansMono-Bold.ttf`) — Bitstream Vera / DejaVu Free License.
