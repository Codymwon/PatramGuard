"""Scorer unit tests, exact McNemar, CLI, smoke evaluation, archive immutability, and offline CPU hygiene."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from patramguard.archive import RunArchiver, scrub_secrets
from patramguard.audit import exact_mcnemar
from patramguard.data import select_keys
from patramguard.metrics import compute_counts_and_rates
from patramguard.readers.image_io import ImageValidationError, load_sanitized_image
from patramguard.stress import save_smoke_examples


def test_scorer_worked_example_79_1_15_5() -> None:
    m = compute_counts_and_rates(c=79, w=1, r=15, u=5)
    assert m["N"] == 100 and m["A"] == 80
    assert m["accepted_accuracy"] == pytest.approx(0.9875)
    assert m["coverage"] == pytest.approx(0.80)
    assert m["correct_yield"] == pytest.approx(0.79)
    assert m["review_share"] == pytest.approx(0.15)
    assert m["abstention_share"] == pytest.approx(0.05)
    assert m["human_followup"] == pytest.approx(0.20)
    assert m["silent_errors_per_100"] == pytest.approx(1.0)


def test_scorer_all_refused_batch_undefined_accuracy() -> None:
    m = compute_counts_and_rates(c=0, w=0, r=7, u=3)
    assert m["A"] == 0
    assert m["accepted_accuracy"] is None
    assert m["accepted_error"] is None
    assert m["upper_error_95"] is None
    assert m["coverage"] == 0.0


def test_exact_mcnemar_known_values_and_no_discordance() -> None:
    m5 = exact_mcnemar(5, 0)
    assert m5["p_value"] == pytest.approx(0.0625)
    m6 = exact_mcnemar(6, 0)
    assert m6["p_value"] == pytest.approx(0.03125)
    m0 = exact_mcnemar(0, 0)
    assert m0["p_value"] is None


def test_sroie_select_keys_deterministic_and_rejects_duplicates() -> None:
    keys = [f"X5100{i:05d}" for i in range(200)]
    s1 = select_keys(keys, n=100)
    s2 = select_keys(list(reversed(keys)), n=100)
    assert s1 == s2 and len(s1) == 100
    with pytest.raises(ValueError):
        select_keys(["A", "A", "B"], n=2)


def test_invalid_and_corrupted_image_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "not_an_image.png"
    bad.write_bytes(b"definitely not a png")
    with pytest.raises(ImageValidationError):
        load_sanitized_image(bad)
    with pytest.raises(ImageValidationError):
        load_sanitized_image(tmp_path / "missing.png")


def test_offline_import_keeps_gpu_packages_unloaded() -> None:
    code = (
        "import sys, patramguard, patramguard.verify, patramguard.pipeline, "
        "patramguard.metrics, patramguard.stress, patramguard.challenges, patramguard.photos; "
        "assert 'torch' not in sys.modules; "
        "assert 'transformers' not in sys.modules; "
        "assert 'datasets' not in sys.modules; "
        "print('OK')"
    )
    out = subprocess.check_output([sys.executable, "-c", code], text=True)
    assert out.strip() == "OK"


def test_cli_infer_fixture_and_no_silent_fallback_for_patram(tmp_path: Path) -> None:
    paths = save_smoke_examples(tmp_path)
    res_fix = subprocess.run(
        [sys.executable, "-m", "patramguard.infer", "--image", str(paths["advance"]), "--task", "invoice_payable", "--reader", "fixture"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_fix.returncode == 0
    payload = json.loads(res_fix.stdout)
    assert payload["status"] == "accept" and payload["answer"]["amount"] == "9800.00"

    # Default reader=patram with no PATRAM_REVISION MUST exit nonzero (never silently fall back to fixture)
    res_real = subprocess.run(
        [sys.executable, "-m", "patramguard.infer", "--image", str(paths["advance"]), "--task", "invoice_payable"],
        capture_output=True,
        text=True,
        env={"PATH": ""},
        check=False,
    )
    assert res_real.returncode != 0


def test_evaluate_rejects_fixture_for_pilot_and_all(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    for suite in ("pilot", "all"):
        res = subprocess.run(
            [sys.executable, str(repo_root / "evaluate.py"), "--suite", suite, "--reader", "fixture", "--out", str(tmp_path / suite)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode != 0


def test_archive_secret_scrubbing_and_no_overwrite(tmp_path: Path) -> None:
    assert "[REDACTED_HF_TOKEN]" in scrub_secrets("token=hf_AbCdEfGhIjKlMnOpQrStUvWx")
    a1 = RunArchiver(stage="test", tag="unit", reader="fixture", repo_root=tmp_path)
    a2 = RunArchiver(stage="test", tag="unit", reader="fixture", repo_root=tmp_path)
    assert a1.run_id != a2.run_id
    m1 = a1.finalize(exit_code=0, run_status="complete", metrics={"ok": True})
    assert (a1.run_dir / "run_meta.json").exists()
    assert m1["run_status"] == "complete"
    idx_lines = (tmp_path / "paper_artifacts" / "experiment_index.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(idx_lines) == 1
