# Datasets, Fonts, and Data Rights Attribution

PatramGuard uses only public, synthetic, or explicitly permitted fictional material. No real Aadhaar, PAN, bank, or medical records are used. New runs keep raw public receipt images and unredacted traces private. Historical archives and Git history contain receipt evidence and personal capture metadata. Use the allowlisted source export for distribution.

## Research expansion X1.1.0

The [source matrix](docs/SOURCES.md) lists the 14 requested datasets with publisher links, inspected samples, known permissions, file digests, eligibility limits and unresolved restrictions. Keep external input descriptors, adaptations, keys, images and camera captures private. The default pack is generated locally from fictional data. No third-party test rows or images are in the release.

The bundled Noto Sans Devanagari Regular and Noto Sans Malayalam Regular fonts retain their original licence in [OFL-Indic.txt](patramguard/assets/fonts/OFL-Indic.txt). The renderer uses Pillow RAQM and HarfBuzz. Each pack records the shaping versions and hashes each rendered PNG. The script strings and images still require fluent review. Print inspection and human legibility labels are pending.

## 1. Public Benchmarks

| Dataset | Source & Licence | Usage & Modifications |
|---|---|---|
| **Hyperbots Synthetic Invoice Totals** | [hyperbots-inc/synthetic-invoice-totals](https://huggingface.co/datasets/hyperbots-inc/synthetic-invoice-totals) · CC BY 4.0 · Attribution: Hyperbots Inc. | All 100 test pages evaluated under strict pixel-only allowlist (`invoice_payable`). Paired blur suite applies deterministic `Pillow.ImageFilter.GaussianBlur(radius=1.2)` without resizing; clean and blurred conditions are reported separately. |
| **ICDAR 2019 SROIE (jsdnrs edition)** | [jsdnrs/ICDAR2019-SROIE](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE) · CC BY 4.0 · Original competition paper: Huang et al., *ICDAR2019 Competition on Scanned Receipt OCR and Information Extraction* ([arXiv:2103.10213](https://arxiv.org/abs/2103.10213)). | Transfer task (`receipt_total`), exact numeric sale total only. The historical screen excluded 30 of 361 records with attached RM prefixes. V2 parses these prefixes, checks eligibility and preserves the original ordered 100 keys in `data/manifests/receipt_keys.json`. A missing or newly ineligible pinned case stops evaluation. Fresh sampling needs a different manifest. Keep images and unredacted text private. |

## 2. Project-Generated Synthetic & Physical Assets

- **Synthetic Indian GST Invoices (`dev` 20, `stress` 240, `roles` 80, `fit`/`threshold`/`compare`/`audit` 2,300):** 100% fictional supplier/buyer names, fictional GSTINs, and deterministic seed `24122026`.
- **Physical phone captures** comprise 14 printed fictional sheets with two real views each, 28 images total. The private pack requires a validated manifest, provenance, EXIF removal and matching pixels. The source ZIP marks photos pending. The 30-sheet printable kit is a separate collection protocol.

## 3. Bundled Open-Source Fonts (`patramguard/assets/fonts/`)

The source and wheel bundle the fonts and licence files. Pillow and font rendering libraries may differ between systems. Pinned role-image hashes detect drift.
- **Noto Sans & Noto Serif** (`NotoSans-Regular.ttf`, `NotoSans-Bold.ttf`, `NotoSans-Italic.ttf`, `NotoSerif-Regular.ttf`, `NotoSerif-Bold.ttf`) — SIL Open Font License 1.1 (Google Noto Project).
- **DejaVu Sans Mono** (`DejaVuSansMono.ttf`, `DejaVuSansMono-Bold.ttf`) — Bitstream Vera / DejaVu Free License.
