# X1.1.0 delivery · 26 December 2026

**Reader = fixture.** All counts below describe scripted development software. No live Patram reads, external dataset scores, human validation, real camera observations or production claims.

## Delivered files

- [Source ZIP](PatramGuard-source.zip) with 125 source and asset files plus an internal SHA-256 list. The offline install, installed-package font probe, 166 tests and deterministic rebuild passed. The external digest is in [verification.json](verification.json).
- [Fictional documents](Fictional_documents.zip) contains two separately sealed packs. Only development is eligible to run. Print the pilot's first page after language review. The 100-card study stays reserved. No photos are included.
- [Fixture results](Fixture_reports.zip) includes all decisions from two fresh runs, paired analyses, costs, failure tables, 21 chart triplets and a LaTeX file.
- [Task matrix and research manual](../../docs/X1.md) · [14-source register](../../docs/SOURCES.md) · [Checklist](../../docs/EXPANSION_CHECKLIST.md) · [Tests](offline_tests.json) · [Archive commands](commands.csv) · [Workspace inventory](workspace_files.csv).

## What passed

The clean source rebuild matched SHA-256 `b4bc64014e41b33a77f6c0302d0ae58e374e17e513440f6e0269ce7415ff41d9`. Every one of the 355 historical files recorded at the start matched. That check compared bytes. There was no historical benchmark rerun or reopening of the audit. Tests passed in the checkout and the isolated installation, with 110 existing and 56 additional cases. All 8,283 decisions on 607 requests matched across two fresh fixture runs. Their scope is 21 tasks and 286 task, language, dataset and policy groups. The fixture parity test passed for eight cards at batch two. In a separate interruption test, three checkpointed predictions were reused. All 56 card decisions matched a fresh reference and the resumed run was rejected as an independent replicate.

The four clear DOB approvals, two reviews and two abstentions matched the pilot key. In the 46 paired payable examples, the direct fixture approved 28 correct and eight unsafe, with ten abstentions. X1 B3 approved 26 correct and none unsafe, referred 16 and abstained on four. Recovery accepted two additional correct answers from scripted margin reads. It still withheld two of the 30 answerable cases. These workloads come from designed failure cases. The independent live reader, recovery benefit, schema constraints, risk fitting, GPU costs, print quality, language and photos all require further evidence. No module was promoted.

## How to reproduce

Extract the source into a new directory and use the Python 3.11 installation commands in README.md. Follow docs/X1.md for the complete clean-room sequence and GPU instructions. All paths below are relative to the source root. Paths already used must be replaced with fresh ones. The CSV retains the original invocations, including failed drafts, unavailable gates and expected test rejections. Old versions are historical records. Do not mix their seals or outputs with X1.1.0.

The exact substantive X1.1.0 commands from this checkout follow. After each run use its printed output path in subsequent commands. The installation check's optional second argument is a private pre-work digest list, which can be omitted outside the checkout. The archive verifier requires the CPU wheels and build tools cached in .uv-cache. The resume smoke test can be copied from this delivery directory into work/expansion-development/.

```bash
# 20261226_150018_splits_expand_generate
uv run --no-sync python -m patramguard.expand generate --out work/x11-development
# 20261226_150103_splits_expand_generate
uv run --no-sync python -m patramguard.expand generate --dataset study --out work/x11-reserved
# 20261226_150111_test_expand_validate
uv run --no-sync python -m patramguard.expand validate --pack work/x11-development/pack --out work/x11-validation
# 20261226_150939_smoke_expand_inspect
uv run --no-sync python -m patramguard.expand inspect
# 20261226_150940_test_expand_parity
uv run --no-sync python -m patramguard.expand parity --pack work/x11-development/pack --dataset cards --batch-size 2
# 20261226_150954_test_expand_validate
uv run --no-sync python -m patramguard.expand validate --pack work/x11-reserved/pack
# 20261226_151516_ablation_expand_run
uv run --no-sync python -m patramguard.expand run --pack work/x11-development/pack --fresh --reader fixture
# 20261226_151624_ablation_expand_run
uv run --no-sync python -m patramguard.expand run --pack work/x11-development/pack --fresh --reader fixture
# 20261226_151635_repro_expand_report
uv run --no-sync python -m patramguard.expand report --run results/expansion/X1.1.0/20261226_151516_ablation_expand_run
# 20261226_151734_repro_expand_compare
uv run --no-sync python -m patramguard.expand compare --run results/expansion/X1.1.0/20261226_151624_ablation_expand_run --baseline results/expansion/X1.1.0/20261226_151516_ablation_expand_run
# 20261226_151523_test_offline
uv run --no-sync python scripts/test_offline.py
# 20261226_151639_repro_source_release
uv run --no-sync python scripts/build_release.py
# 20261226_151645_repro_expansion_install
uv run --no-sync python scripts/verify_expansion_release.py work/20261226_151639_repro_source_release/PatramGuard.zip work/expansion-development/original.sha256
# 20261226_151816_test_x11_resume
uv run --no-sync python work/expansion-development/resume_smoke.py
```

Use these independently recorded SHA-256 seals for the two delivered packs if their creation archive is absent.

- development · `6c0578576eb981e160e65da981c8134b85a8285c52c63b85c40ca190712855c3`
- reserved · `c69cf0b62dc4b0cf529da6971656ff65447f3a8e7b94d227fe908f70e91ca941`

## Source and documentation changes

These paths are relative to the original working tree, which already had uncommitted work. The file inventory also lists generated outputs and private trace paths, without copying any private contents. The two append-only logs, this delivery folder and the delivery run itself continue to grow through finalization. Interpreter caches and environment files are excluded.

### Added

- `config/expansion/bilingual.json`
- `config/expansion/card_dob.json`
- `config/expansion/controls.json`
- `config/expansion/default.json`
- `config/expansion/fields.json`
- `config/expansion/financial.json`
- `config/expansion/marked_option.json`
- `config/expansion/ocr.json`
- `config/expansion/short.json`
- `config/expansion/study.json`
- `config/expansion/table_cell.json`
- `config/expansion/workflows.json`
- `data/manifests/expansion/protocol.json`
- `docs/EXPANSION_CHECKLIST.md`
- `docs/SOURCES.md`
- `docs/X1.md`
- `notebooks/Expansion_comparison.ipynb`
- `notebooks/Expansion_development.ipynb`
- `patramguard/assets/fonts/NotoSansDevanagari-Regular.ttf`
- `patramguard/assets/fonts/NotoSansMalayalam-Regular.ttf`
- `patramguard/assets/fonts/OFL-Indic.txt`
- `patramguard/benchmarks/__init__.py`
- `patramguard/benchmarks/catalogue.py`
- `patramguard/benchmarks/native.py`
- `patramguard/benchmarks/structures.py`
- `patramguard/expand.py`
- `patramguard/expansion/__init__.py`
- `patramguard/expansion/capture.py`
- `patramguard/expansion/examples.py`
- `patramguard/expansion/pack.py`
- `patramguard/expansion/printable.py`
- `patramguard/expansion/reader.py`
- `patramguard/expansion/render.py`
- `patramguard/expansion/reporting.py`
- `patramguard/expansion/reviewer.py`
- `patramguard/expansion/runner.py`
- `patramguard/expansion/settings.py`
- `patramguard/tasks/__init__.py`
- `patramguard/tasks/core.py`
- `patramguard/tasks/fields.py`
- `patramguard/tasks/finance.py`
- `patramguard/tasks/marked_option.py`
- `patramguard/tasks/passage_span.py`
- `patramguard/tasks/table_cell.py`
- `scripts/colab_expansion.py`
- `scripts/verify_expansion_release.py`
- `tests/expansion/test_tasks.py`
- `tests/expansion/test_workflow.py`

### Modified

- `DATASETS.md`
- `DEVELOPMENT.md`
- `EXPANSION.md`
- `README.md`
- `app.py`
- `constraints-gpu.txt`
- `paper_artifacts/EXPERIMENT_LOG.md`
- `paper_artifacts/experiment_index.jsonl`
- `patramguard/archive.py`
- `pyproject.toml`
- `requirements.lock`
- `scripts/build_release.py`
- `scripts/test_offline.py`
