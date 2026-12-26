# PatramGuard · Which amount is actually due?

PatramGuard reads the printed payable on an invoice or the sale total on a receipt. It returns `accept`, `review` or `abstain`. A verified invoice value is a **draft payment entry for ledger review**. The program never posts a payment. If the printed balance is missing, it cannot supply a calculated replacement.

The default B3 verifier compares a direct Patram read with a separate transcript, checks the field and currency, then reconciles applicable equations. The two passes share a model and can share mistakes. B0, B1 and B2 are diagnostic baselines. B4 requires a passing equation.

## Opt-in research expansion

Open **Research expansion** in the Streamlit sidebar for the X1.1.0 reviewer. Its 21 tasks include separate invoice total and payable questions, multilingual bills, fictional cards, tables, visible marks and grounded document search. The standard invoice and receipt workspace remains the default. The additional workflows have CPU fixture coverage. Their Patram accuracy and language readiness are unmeasured.

After the CPU installation, try the following commands in order.

```bash
uv run --no-sync python -m patramguard.expand inspect --source sarvam
uv run --no-sync python -m patramguard.expand generate --dataset cards --out work/card-demo
uv run --no-sync python -m patramguard.expand run --pack work/card-demo/pack --reader fixture --fresh
```

Print the first page of `work/card-demo/pack/PatramGuard_ID_Pilot.pdf` only after language and print review. See the [task matrix, full reproduction and GPU guide](docs/X1.md), [source and licence register](docs/SOURCES.md) and [checklist](docs/EXPANSION_CHECKLIST.md). The additional results use separate directories. No model weights, real documents or camera results are included.

## Run on CPU

Use Python 3.11 from the repository root. Installing the dependencies requires either package access or a populated cache. The following tests and fixture demo then work offline.

```bash
uv venv --python 3.11 .venv
uv pip install -r requirements.lock
uv pip install --no-deps -e .
uv run --no-sync python scripts/test_offline.py
uv run --no-sync python evaluate.py --suite smoke --reader fixture
uv run --no-sync python -m patramguard.infer --image examples/advance.png --task invoice_payable --reader fixture
uv run --no-sync python -m streamlit run app.py -- --reader fixture
```

**Fixture outputs are simulated.** The five smoke cases should give three B3 approvals, one review and one abstention. The fixture reader knows registered example pixels only. The test wrapper archives the test report and logs. Some tests intentionally exercise rejected commands.

## What was measured

The original Track 3 evaluation used the **v1** verifier and preselected B3. It withheld all 40 deliberately conflicting stress variants and all 14 unsafe camera views from seven fictional sheets. On clean Hyperbots invoices it approved only 18/100, with five wrong roles and 82 reviews. On receipts it made one amount error among 40 approvals. The separate fixed synthetic audit recorded 0 errors among 274 approvals from 500 requests. Its one-sided 95% upper bound is 1.0873777849002241% under independence.

**These are historical measurements.** Version 0.2.0 uses parser and verifier 2.0.0. No live performance improvement is claimed. The v1 frozen configuration and closed audit cannot be used to score v2. The two historical exports matched on 3,240 decisions, although their recorded commit and patch do not fully reconstruct the executed source. See [Development](DEVELOPMENT.md) for the comparison and [Expansion](EXPANSION.md) for the experimental design.

## Run with Patram

Obtain authorized access to [Patram1.5-7B](https://huggingface.co/bharatgenai/Patram1.5-7B) and provide `HF_TOKEN` through the environment or Colab Secrets. Use a separate CUDA environment. The GPU constraints reflect the archived A100 environment, including PyTorch 2.14.1+cu130 and torchvision 0.29.1+cu130. They are a subset of that environment. Use a compatible driver and wheel source. The CPU lock is separate.

```bash
uv venv --python 3.13 .venv-gpu
uv pip install --python .venv-gpu/bin/python --index-url https://download.pytorch.org/whl/cu130 torch==2.14.1+cu130 torchvision==0.29.1+cu130
uv pip install --python .venv-gpu/bin/python --constraint constraints-gpu.txt -e ".[gpu,risk,dev]"
uv run --no-project --python .venv-gpu/bin/python -m patramguard.freeze --config config/dev.json --out work/public-v2.json --public
uv run --no-project --python .venv-gpu/bin/python -m patramguard.infer --image examples/advance.png --task invoice_payable --config work/public-v2.json --reader patram
```

For the live UI, run Streamlit in that environment with `-- --reader patram --config work/public-v2.json`. Use fictional examples in public demos. Raw operational responses can contain sensitive text.

### Repeat a public comparison

Use the **same** v2 configuration file, GPU class and batch size for both runs. The commands below use a batch of eight for throughput. Check parity and memory on the target machine first. Batch size one measures individual requests. Use new output paths on each invocation.

```bash
uv run --no-project --python .venv-gpu/bin/python evaluate.py --suite public --config work/public-v2.json --batch-size 8 --out work/public-a
uv run --no-project --python .venv-gpu/bin/python evaluate.py --suite public --config work/public-v2.json --batch-size 8 --out work/public-b
uv run --no-project --python .venv-gpu/bin/python -m patramguard.repro work/public-a work/public-b
```

The public suite has 620 requests and downloads the pinned public datasets. It regenerates missing role images and checks their pixel hashes. `all` requires a separately validated private photo pack and a non-public freeze. Historical benchmark reruns are exploratory. The comparison checks both original archives, decision keys, inputs, policy and checksums. A difference or incomplete export returns a nonzero exit status.

In Colab, mount Drive and use `scripts/colab_g4_pipeline.py` with `--stage freeze --public`, then `--stage public --batch-size 8` and `--stage repro --baseline <printed-output-directory> --batch-size 8`. Keep the same `--frozen-config work/v2.json` for each step. The helper checks Drive, snapshots installed versions and mirrors private traces and redacted checkpoints separately. Keep the Drive folder private.

## Keep results separate

Each run writes to a unique `paper_artifacts/runs/<run_id>` and appends to the experiment registry. Private data goes under `local_traces/`. The working export defaults to `work/<run_id>`. Even `--fresh` refuses to reuse an existing directory.

Use `uv run --no-sync python scripts/build_release.py` to build a local source ZIP with a file checksum list. It omits Git history, old results, private photo metadata, captures, logs and model files. Historical research archives include sensitive material. Keep the original checkout private and review the export before distribution. See [data and font credits](DATASETS.md) and [archive rules](AGENTS.md).
