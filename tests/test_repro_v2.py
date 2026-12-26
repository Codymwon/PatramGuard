"""Offline checks of version separation, privacy and release integrity."""
from copy import deepcopy
import json
from pathlib import Path
import pytest

from patramguard.archive import RunArchiver, sha256_file, sha256_json
from patramguard.audit import evaluate_locked_audit
from patramguard.challenges import build_risk_and_audit_split_manifests
from patramguard.freeze import freeze_config
from patramguard.integrity import (check_keys, validate_frozen, validate_cases,
                                   validate_partitions, validate_split_inputs)
from patramguard.metrics import compute_paired_policy_comparison, is_decision_correct
from patramguard.photos import prepare_phone_pack
from patramguard.repro import compare_exports
from patramguard.stress import _theme_for_layout

DEV = Path("config/dev.json")


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.delenv("PATRAM_REVISION", raising=False)
    return freeze_config(DEV, tmp_path / "v2.json", public=True)


def test_public_profile_pins_sources_and_refuses_legacy_audit(profile, tmp_path):
    assert "photos" not in profile["manifests"]
    assert profile["verifier_version"] == "2.0.0"
    assert len(json.loads(Path(profile["manifests"]["receipt_keys"]).read_text())) == 100
    assert validate_partitions(profile)
    with pytest.raises(ValueError, match="closed"):
        validate_partitions(profile, new_audit=True)
    with pytest.raises(FileExistsError):
        freeze_config(DEV, tmp_path / "v2.json", public=True)
    legacy = Path("config/frozen.json")
    if legacy.exists():
        with pytest.raises(ValueError):
            validate_frozen(json.loads(legacy.read_text()))


def test_config_digest_includes_effective_inputs(profile, monkeypatch):
    def change(field, value):
        modified = {**profile, field: value}
        modified["policy_hash"] = sha256_json({k:v for k,v in modified.items() if k != "policy_hash"})
        with pytest.raises(ValueError):
            validate_frozen(modified)
    change("prompt_hashes", {})
    change("seed", 42)
    change("blur_radius", 9.9)
    change("runtime_hashes", {})
    change("manifest_hashes", {})
    change("model", {**profile["model"], "do_sample": True})
    change("enabled_advanced_policies", ["B3R"])
    with pytest.raises(ValueError, match="policy hash"):
        validate_frozen({**profile, "seed": 42})
    monkeypatch.setenv("PATRAM_REVISION", "f" * 40)
    with pytest.raises(ValueError, match="revision"):
        validate_frozen(profile)


def test_refuse_missing_or_changed_manifest(tmp_path, profile):
    dev = json.loads(DEV.read_text())
    dev["manifests"]["roles"] = str(tmp_path / "absent")
    (tmp_path / "dev").write_text(json.dumps(dev))
    with pytest.raises(ValueError, match="Missing manifest"):
        freeze_config(tmp_path / "dev", tmp_path / "no-output", public=True)
    assert not (tmp_path / "no-output").exists()
    dev["manifests"]["roles"] = str(tmp_path / "roles")
    (tmp_path / "roles").write_bytes(Path(profile["manifests"]["roles"]).read_bytes())
    (tmp_path / "dev").write_text(json.dumps(dev))
    cfg = freeze_config(tmp_path / "dev", tmp_path / "valid", public=True)
    (tmp_path / "roles").write_text("{}")
    with pytest.raises(ValueError, match="changed manifest"):
        validate_frozen(cfg)


def test_new_partitions_isolate_actual_layout_and_capture(tmp_path, profile):
    report = build_risk_and_audit_split_manifests(tmp_path)
    cfg = deepcopy(profile)
    cfg["frozen"] = False
    for name in report["manifest_hashes"]:
        cfg["manifests"][name] = str(tmp_path / f"split_{name}.json")
    validate_partitions(cfg, new_audit=True)
    positions = set()
    for name in report["manifest_hashes"]:
        data = json.loads(Path(cfg["manifests"][name]).read_text())
        positions.add(_theme_for_layout(data["layouts"][0]).summary_position)
        for ct in {r["case_type"] for r in data["cases"]}:
            effects = {r["capture_effect"] for r in data["cases"]
                       if r["case_type"] == ct and r["variant"] == "capture_distraction"}
            assert len(effects) > 1
    assert len(positions) == 4
    with pytest.raises(FileExistsError):
        build_risk_and_audit_split_manifests(tmp_path)


def test_split_membership_checks_real_ids(profile):
    data = json.loads(Path(profile["manifests"]["compare"]).read_text())
    rows = [{**r, "manifest_hash": data["manifest_hash"], "reader": "patram"} for r in data["cases"]]
    assert validate_split_inputs(profile, "compare", rows) == data["manifest_hash"]
    for wrong in (rows[:-1], rows + rows[:1], [{**rows[0], "split":"audit"}, *rows[1:]]):
        with pytest.raises(ValueError):
            validate_split_inputs(profile, "compare", wrong)


def test_bad_case_joins_fail_closed():
    d = {"case_id": "example", "suite": "invoices", "policy": "B3", "task":"invoice_payable"}
    expected = [("invoices", "example", "B3")]
    for bad in ([], [d,d], [{**d, "policy":"B4"}]):
        with pytest.raises(ValueError):
            check_keys(bad, expected)
    with pytest.raises(ValueError):
        validate_cases("receipts", [d], 1)
    with pytest.raises(ValueError):
        compute_paired_policy_comparison([d,d], [d])
    with pytest.raises(ValueError):
        compute_paired_policy_comparison([d], [{**d, "case_id": "other"}])


def test_duplicate_audit_base_rejected():
    records = [dict(case_id=k, base_id="same", status="review", correct=True) for k in ("a", "b")]
    with pytest.raises(ValueError, match="duplicate"):
        evaluate_locked_audit(selected_policy="B3", requested_policies=["B3"], policy_hash="x",
                              population_name="fixture", independence_assumption="none",
                              seen_ids_from_dev_or_test={"other"}, audit_case_records=records)


def test_interrupted_run_remains_readable_and_mirrored(tmp_path):
    mirror = tmp_path / "mirror"
    with pytest.raises(KeyboardInterrupt):
        with RunArchiver("test", "interrupt", "fixture", repo_root=tmp_path, drive_mirror=mirror) as r:
            print("diagnostic marker")
            r.checkpoint({"case_id": "one"})
            r.append_local_trace("raw.jsonl", {"private": "sentinel"})
            assert (mirror / "paper_artifacts/runs" / r.run_id / "artifacts/progress.jsonl").exists()
            assert (mirror / "local_traces" / r.run_id / "raw.jsonl").exists()
            raise KeyboardInterrupt()
    metadata = json.loads((r.run_dir / "run_meta.json").read_text())
    assert metadata["exit_code"] == 130 and metadata["run_status"] == "partial"
    assert "diagnostic marker" in (r.run_dir / "console.log").read_text()
    for item in metadata["output_manifest"]:
        assert sha256_file(r.run_dir / item["path"]) == item["sha256"]
    with pytest.raises(RuntimeError):
        r.finalize()
    with pytest.raises(RuntimeError):
        r.checkpoint({})
    assert (mirror / "paper_artifacts/experiment_index.jsonl").read_text().count(r.run_id) == 2


def test_never_replace_audited_photo_manifest(tmp_path):
    p = tmp_path / "photos.json"
    p.write_text("sealed")
    with pytest.raises(FileExistsError):
        prepare_phone_pack(tmp_path / "pack", p)
    assert p.read_text() == "sealed"


def test_scoring_distinguishes_opposite_sign_and_wrong_currency():
    d = {"status":"accept", "answer":{"amount":"12.00", "currency_mark":"₹"}}
    assert is_decision_correct(d, {"payable_amount":"-12.00"}) == (False, "wrong_amount")
    assert is_decision_correct(d, {"payable_amount":"$12.00"}) == (False, "wrong_currency")
    assert is_decision_correct(d, {"payable_amount":"$12.00"}, strict_role=False)[0]


def test_compare_exports_rejects_reuse_missing_and_hardware_drift(monkeypatch, tmp_path):
    from patramguard import repro
    base = {"run_id":"one", "suite":"public", "config_sha256":"x", "batch_size":8,
            "policy_hash":"p", "suite_metas":{}, "policies":{"invoices":["B3"]}}
    a, b = tmp_path / "a", tmp_path / "b"
    calls = {a: (base, {"key": 1}, "A100"),
             b: ({**base, "run_id":"two"}, {"key": 1}, "L4")}
    monkeypatch.setattr(repro, "read_export", calls.__getitem__)
    with pytest.raises(ValueError):
        compare_exports(a,a)
    assert compare_exports(a,b)["cross_hardware"]
    calls[b][1]["key"] = 2
    assert not compare_exports(a,b)["exact_reproduction"]
    calls[b][1].clear()
    with pytest.raises(ValueError):
        compare_exports(a,b)


def test_reviewer_fixture_and_label_pair(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    # Keep nested test sessions inside the enclosing test archive's scratch area.
    def isolate(**kwargs):
        return RunArchiver(**kwargs, repo_root=tmp_path)
    monkeypatch.setattr("patramguard.archive.RunArchiver", isolate)
    at = AppTest.from_file(str(Path("app.py").resolve()), default_timeout=20).run()
    assert not at.exception
    assert at.metric[0].value == "₹9800.00"
    at.selectbox[1].select("B0").run()
    assert not at.exception and not at.metric and not at.code
    assert any("Comparison only" in w.value for w in at.warning)
    at.checkbox[0].check().run()
    assert not at.exception and not at.metric
    assert any("Read-only" in item.value for item in at.info)


def test_cli_frozen_inputs_immutable_and_smoke_output(tmp_path, monkeypatch):
    import evaluate

    monkeypatch.setattr(evaluate, "RunArchiver", lambda **kw: RunArchiver(repo_root=tmp_path, **kw))
    outputs = tmp_path / "fresh"
    args = ["--suite", "smoke", "--reader", "fixture", "--out", str(outputs)]
    assert evaluate.main(args) == 0
    original = sha256_file(outputs / "run_manifest.json")
    assert evaluate.main(args) != 0 and evaluate.main([*args, "--fresh"]) != 0
    assert sha256_file(outputs / "run_manifest.json") == original
    manifest = json.loads((outputs / "run_manifest.json").read_text())
    r = tmp_path / "paper_artifacts/runs" / manifest["run_id"]
    assert len((r / "artifacts/progress.jsonl").read_text().splitlines()) == 5
    assert json.loads((r / "run_meta.json").read_text())["reader"] == "fixture"
    for chart in ("tradeoff", "risk_coverage"):
        for suffix in (".pdf", ".png", ".csv"):
            assert (outputs / (chart + suffix)).stat().st_size > 100


def test_real_role_images_and_regeneration_agree(tmp_path, monkeypatch):
    from evaluate import _load_suite_cases
    from PIL import Image
    from patramguard.readers.image_io import image_sha256

    original = json.loads(Path("data/manifests/roles.json").read_text())
    item = original["cases"][0]
    item["image_path"] = str(tmp_path / "missing.png")
    original["cases"] = [item]
    original.pop("manifest_hash")
    original["manifest_hash"] = sha256_json(original)
    path = tmp_path / "roles.json"
    path.write_text(json.dumps(original))
    cfg = {"manifests": {"roles": str(path)}}
    cases, _ = _load_suite_cases("roles", cfg)
    assert image_sha256(cases[0]["image"]) == item["image_sha256"]
    Image.new("RGB", (3, 4)).save(item["image_path"])
    with pytest.raises(ValueError, match="pixels"):
        _load_suite_cases("roles", cfg)


def test_fixture_cannot_escape_archive_or_claim_gpu_calls(tmp_path):
    with RunArchiver("test", "scope", "fixture", repo_root=tmp_path) as run:
        with pytest.raises(ValueError):
            run.write_artifact_json("../escape.json", {})
        with pytest.raises(ValueError):
            run.copy_into_artifacts(DEV, str(tmp_path / "leak"))
        with pytest.raises(ValueError):
            run.append_local_trace("../escape.json", {})
        run.record_read("Pass A", "fake", "json", None, False)
        meta = run.finalize()
    assert meta["cost_latency"]["simulated_calls"] == 1
    assert meta["cost_latency"]["raw_model_calls"] == 0
    assert meta["code_provenance"]["git_commit"] is None


def test_pilot_requires_signed_rows_in_order():
    from types import SimpleNamespace
    from evaluate import _compare_ordered_rows

    def row(label, amount):
        return SimpleNamespace(label=label, value_text=amount, legible=True, obscured=False)

    actual = [row("Subtotal", "10"), row("Invoice Total", "12")]
    assert _compare_ordered_rows(actual, actual)["exact_sequence_match"]
    assert not _compare_ordered_rows(actual[::-1], actual)["exact_sequence_match"]
    assert not _compare_ordered_rows([actual[0], row("Invoice Total", "-12")], actual)["exact_sequence_match"]


def test_receipt_export_separates_raw_and_scored_data(tmp_path, profile, monkeypatch):
    from argparse import Namespace
    from PIL import Image
    import evaluate
    from patramguard.readers import patram
    from patramguard.readers.image_io import image_sha256

    image = Image.new("RGB", (40, 40), "white")
    cases = [{"case_id": "r1", "task": "receipt_total", "image": image,
              "image_sha256": image_sha256(image),
              "reference": {"expected_action": "accept", "payable_amount": "10.00",
                            "total_raw": "hidden_receipt"}}]

    class Stub:
        def direct(self, image, task):
            return json.dumps(dict(state="found", label="Total hidden_read", role="sale_total",
                                   value_text="9.00", currency_mark=None))

        def rows(self, image, task):
            return json.dumps(dict(summary_cut_off=False,
                                   rows=[dict(label="Total hidden_read", value_text="9.00", legible=True)]))

    monkeypatch.setattr(patram, "PatramReader", lambda config: Stub())
    monkeypatch.setattr(evaluate, "_load_suite_cases", lambda *args: (cases, {}))
    monkeypatch.setitem(evaluate.COUNTS, "receipts", 1)
    args = Namespace(config=tmp_path / "v2.json", suite="receipts", reader="patram", batch_size=1)
    out = tmp_path / "export"
    with RunArchiver("test", "redaction", "fixture", repo_root=tmp_path) as run:
        assert evaluate._evaluate(args, out, run) == 0
    metrics = json.loads((out / "metrics.json").read_text())
    assert metrics["reader"] == "fixture" and metrics["receipts"]["B0"]["W"] == 1
    assert metrics["receipts"]["B0"]["answerable_coverage"] == 1.0
    assert metrics["receipts"]["B3"]["standalone_calls_total"] == 2
    assert "receipts__paired_B2_vs_B3" in metrics
    for directory in (run.run_dir, out):
        for file in directory.rglob("*"):
            if file.is_file() and file.suffix in (".csv", ".json", ".jsonl"):
                public = file.read_text()
                assert "hidden_read" not in public and "hidden_receipt" not in public
    assert "hidden_read" in (run.local_trace_dir / "raw_responses.jsonl").read_text()
    assert "hidden_receipt" in (run.local_trace_dir / "case_traces.jsonl").read_text()


def test_source_release_includes_runtime_but_excludes_private_files(tmp_path):
    from scripts.build_release import build, pack

    dest = tmp_path / "source"
    entries = build(dest)
    assert all(sha256_file(dest / name) == digest for name, digest in entries.items())
    assert {"prompts/rows_json.txt", "patramguard/assets/fonts/OFL-Noto.txt",
            "requirements.lock", "tests/test_repro_v2.py"} <= set(entries)
    assert not any(p.startswith(("results/", ".git/", "local_traces/", "paper_artifacts/",
                                 "work/", "data/manifests/photos")) for p in entries)
    assert json.loads((dest / "config/dev.json").read_text())["photos"]["status"] == "pending"
    second = tmp_path / "second"
    copy_entries = build(second)
    (second / "private-note.txt").write_text("never included")
    assert sha256_file(pack(dest, entries)) == sha256_file(pack(second, copy_entries))
    with pytest.raises(FileExistsError):
        pack(dest, entries)
    with pytest.raises(FileExistsError):
        build(dest)


def test_receipt_keys_stay_pinned_and_signed(monkeypatch):
    import sys
    from types import SimpleNamespace
    from PIL import Image
    from patramguard.data import load_sroie_receipts
    image = Image.new("RGB", (10, 10), "white")
    data = [{"key": key, "image": image, "entities": {"total": value}}
            for key, value in [("old", "-12.00"), ("new", "RM12.34")]]
    monkeypatch.setitem(sys.modules, "datasets", SimpleNamespace(load_dataset=lambda *a, **kw: data))
    rows, meta = load_sroie_receipts("mock", n=1, pinned_keys=["old"])
    assert meta["eligible_count"] == 2
    assert rows[0]["case_id"] == "old" and rows[0]["reference"]["payable_amount"] == "-12.00"
    with pytest.raises(ValueError, match="Pinned"):
        load_sroie_receipts("mock", n=1, pinned_keys=["missing"])


def test_invalid_policy_stops_before_reading():
    from PIL import Image
    from patramguard.pipeline import evaluate_policies_for_image
    for policies in ([], ["B3", "B3"], ["mistyped"], ["B3R"]):
        with pytest.raises(ValueError, match="unique policies"):
            evaluate_policies_for_image(Image.new("RGB", (5, 5)), "receipt_total", object(), policies)


def test_paired_references_must_agree():
    first = {"case_id": "k", "reference": {"expected_action": "review"}, "decision": {"status":"review"}}
    second = {**first, "reference": {"expected_action": "abstain"}}
    with pytest.raises(ValueError, match="reference"):
        compute_paired_policy_comparison([first], [second])
