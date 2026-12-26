import json
from pathlib import Path
import pytest
from PIL import Image
from patramguard import expand
from patramguard.archive import RunArchiver, sha256_file
from patramguard.tasks import TASKS
from patramguard.expansion import runner
from patramguard.expansion.pack import materialize, validate, validate_partitions
from patramguard.expansion.examples import cards
from patramguard.expansion.reporting import counts, paired
from patramguard.expansion.reviewer import decode
from patramguard.expansion.settings import settings, policy_hash
from patramguard.expansion.reader import call
from patramguard.expansion.capture import ingest
from patramguard.benchmarks import (
    bhasha,
    government,
    sample,
    indicqa,
    ocr_scores,
    catalogue,
    intake,
    sarvam,
)
from scripts.colab_expansion import recommended


def test_catalogue_and_gates(tmp_path):
    assert len(catalogue()) == 14
    assert not any(source["enabled"] for source in catalogue().values())
    for name in catalogue():
        with pytest.raises(NotImplementedError):
            list(intake(name, None, None))
    assert [x["id"] for x in sample([{"id": "a"}, {"id": "b"}], 2)] == [
        x["id"] for x in sample([{"id": "b"}, {"id": "a"}], 2)
    ]
    with pytest.raises(ValueError):
        sample([{"id": "a"}, {"id": "a"}], 1)
    assert recommended(23) == 1 and recommended(79) == 8
    with pytest.raises(RuntimeError):
        recommended(6)


def test_external_schemas_and_translation():
    row = {
        "question": "untranslated",
        "id": "1",
        "target_lang": "ml",
        "question_translated": "വായന",
        "correct_answer": "B",
        **{"option_" + k + "_translated": k for k in "abcd"},
    }
    q, choices, key = bhasha(row, "ml")
    assert q != "untranslated" and key == "B" and len(choices) == 4
    with pytest.raises(ValueError):
        bhasha(row, "hi")
    with pytest.raises(ValueError):
        government({"doc_id": "test", "image": {}, "blocks": [{"raw_responses": []}]})
    assert (
        sarvam({"image": "x", "gt": "abc", "image_name": "y", "language": "Hindi"})
        == "hi"
    )
    with pytest.raises(ValueError):
        list(
            indicqa(
                {
                    "data": [
                        {
                            "paragraphs": [
                                {
                                    "context": "missing",
                                    "qas": [
                                        {
                                            "question": "q",
                                            "id": "1",
                                            "answers": [
                                                {"text": "hello", "answer_start": 0}
                                            ],
                                        }
                                    ],
                                }
                            ]
                        }
                    ],
                    "version": "test",
                }
            )
        )
    assert ocr_scores("हिन्दी । 101", "हिन्दी। 101", ["101"])["cer"] == 0
    assert ocr_scores("one", "two", [])["wer"] == 1


def test_private_local_intake(tmp_path):
    raw = tmp_path / "blocks.jsonl"
    image = tmp_path / "a.png"
    Image.new("RGB", (30, 40)).save(image)
    raw.write_text(
        json.dumps(
            dict(image="a.png", gt="fictional", language="English", image_name="A")
        )
    )
    doc = dict(
        source="sarvam",
        access_date="2026-12-26",
        license="Apache 2.0",
        revision=catalogue()["sarvam"]["revision"],
        files={p.name: sha256_file(p) for p in [image, raw]},
        attribution="test",
        modifications="none",
        review=[
            dict(
                id="A",
                non_sensitive=True,
                permitted=True,
                reviewed=True,
                legible=True,
                second_check=True,
            )
        ],
        evaluation=True,
        adaptation=False,
        redistribution=False,
        records=["blocks.jsonl"],
        source_split="small_representative",
        split="benchmark",
    )
    path = tmp_path / "intake.json"
    path.write_text(json.dumps(doc))
    with RunArchiver("test", "adapter", "fixture", repo_root=tmp_path) as run:
        assert next(intake("sarvam", path, run)).answer.value == "fictional"
        raw.write_text("altered")
        with pytest.raises(ValueError):
            list(intake("sarvam", path, run))
        run.finalize()


def test_pack_seal_and_pdf(tmp_path):
    root = tmp_path / "pack"
    with RunArchiver("test", "pack", "fixture", repo_root=tmp_path) as run:
        m = materialize(root, cards(), run)
        assert m["routes"] == {"cards": {"accept": 4, "review": 2, "abstain": 2}}
        h = sha256_file(root / "manifest.json")
        x, y = validate(root, h)
        assert len(x) == len(y) == 8
        pdf = (root / "PatramGuard_ID_Pilot.pdf").read_bytes()
        assert len(decode([pdf], True)) == 2
        with pytest.raises(ValueError):
            decode([pdf], False)
        (root / "references.json").write_text("{}")
        with pytest.raises(ValueError):
            validate(root, h)
        (root / "manifest.json").write_text("{}")
        with pytest.raises((KeyError, ValueError)):
            validate(root, h)
        run.finalize()


def test_overlap_and_profile_tampering():
    base = dict(
        split="dev",
        family="a",
        layout="b",
        pixels=["h"],
        signatures=["0x1"],
        task="t",
        lang="en",
        condition="c",
        dataset="sample",
    )
    for change in (
        {},
        {"family": "c", "split": "benchmark"},
        {"family": "d", "layout": "e", "split": "validation"},
        {"family": "d", "layout": "e", "pixels": ["k"], "split": "benchmark"},
    ):
        with pytest.raises(ValueError):
            validate_partitions([base, {**base, **change}])
    cfg = settings()
    assert policy_hash(cfg, ["B3"], 1) != policy_hash(cfg, ["direct"], 1)
    with pytest.raises(ValueError):
        runner.policies(TASKS["card_dob"], cfg, ["B4"])


def test_resume_immutable_and_corruption(tmp_path):
    with RunArchiver("test", "resume", "fixture", repo_root=tmp_path) as run:
        runner.save_checkpoint(run, dict(id="X", seal="s", foo=True))
        run.finalize(run_status="partial")
    saved = runner.load_checkpoint(run.local_trace_dir, "s", {"X"})
    assert saved["X"]["foo"]
    with pytest.raises(ValueError):
        runner.load_checkpoint(run.local_trace_dir, "other", {"X"})
    (tmp_path / "predictions.jsonl").write_text(
        (run.local_trace_dir / "predictions.jsonl").read_text().replace("true", "false")
    )
    with pytest.raises(ValueError):
        runner.load_checkpoint(tmp_path, "s", {"X"})


def test_projection_raw_before_parse(tmp_path):
    from patramguard.readers.patram import BatchCallItem, CallMetrics

    class Spy:
        def read(self, pages, task, query, stage):
            assert not pages[0].info and not hasattr(pages[0], "filename")
            assert not query and "SENTINEL" not in task.prompt(query, stage)
            return [BatchCallItem("PRIVATE_UNPARSEABLE", CallMetrics(stage, 0.1))]

    im = Image.new("RGB", (128, 128))
    im.info["secret"] = "SENTINEL"
    with RunArchiver("test", "privacy", "fixture", repo_root=tmp_path) as run:
        batch = call(run, Spy(), [im], TASKS["card_dob"], {}, "B", [("x", 1)])
        assert batch[0][2] == "syntax"
        assert (
            "PRIVATE_UNPARSEABLE"
            in (run.local_trace_dir / "raw_responses.jsonl").read_text()
        )
        run.finalize()
    assert not any(
        "PRIVATE_UNPARSEABLE" in p.read_text()
        for p in run.run_dir.rglob("*")
        if p.is_file()
    )


def test_capture_gate(tmp_path):
    p = tmp_path / "photo.json"
    p.write_text(json.dumps({"study": "study"}))
    with pytest.raises(NotImplementedError):
        list(ingest(p, None))
    p.write_text(json.dumps({"study": "cards"}))
    with pytest.raises(ValueError):
        list(ingest(p, None))


def test_cli_end_to_end(tmp_path, monkeypatch):
    import shutil

    shutil.copytree("config/expansion", tmp_path / "config/expansion")
    monkeypatch.chdir(tmp_path)
    assert expand.main(["inspect", "--source", "sarvam"]) == 0
    assert expand.main(["generate", "--dataset", "cards", "--out", "new"]) == 0
    assert expand.main(["generate", "--dataset", "cards", "--out", "new"]) != 0
    inputs = ["--pack", "new/pack", "--reader", "fixture"]
    assert expand.main(["validate", *inputs]) == 0
    assert expand.main(["parity", *inputs, "--batch-size", "2"]) == 0
    for dest in ["a", "b"]:
        assert expand.main(["run", *inputs, "--fresh", "--out", dest]) == 0
    assert expand.main(["compare", "--run", "a", "--baseline", "b"]) == 0
    assert expand.main(["compare", "--run", "a", "--baseline", "a"]) != 0
    assert expand.main(["report", "--run", "b", "--out", "report"]) == 0
    for ext in ("png", "pdf", "csv"):
        assert (Path("report") / ("card_dob." + ext)).stat().st_size > 0
    (Path("a") / "decisions.jsonl").write_text("{}")
    assert expand.main(["compare", "--run", "a", "--baseline", "b"]) != 0


def test_reviewer(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import patramguard.expansion.reviewer as app

    def isolate(**kw):
        return RunArchiver(repo_root=tmp_path, **kw)

    monkeypatch.setattr(app, "RunArchiver", isolate)
    monkeypatch.setattr("patramguard.archive.RunArchiver", isolate)
    at = AppTest.from_file(str(Path("app.py").resolve()), default_timeout=30).run()
    at.toggle[0].set_value(True).run()
    assert not at.exception
    at.selectbox[0].select("card_dob").run()
    at.button[0].click().run()
    assert not at.exception and at.metric[0].value == "2001-02-14"
    at.selectbox[2].select("C2").run()
    assert not at.metric and not at.get("download_button")
    at.button[0].click().run()
    assert not at.exception and not at.metric and not at.get("download_button")


def test_capture_counts_and_declared_scope(tmp_path):
    doc = {
        "fictional": True,
        "real_camera": True,
        "consent": True,
        "reviewed_before_inference": True,
        "background_screened": True,
        "unchanged_sheet": True,
        "fluent_review": True,
        "study": "cards",
        "records": [dict(id="A1", condition="clear", failed=True)],
    }
    path = tmp_path / "simulated.json"
    path.write_text(json.dumps(doc))
    with RunArchiver("test", "missing_capture", "fixture", repo_root=tmp_path) as run:
        with pytest.raises(ValueError, match="Incomplete"):
            list(ingest(path, run))
        assert (
            json.loads((run.artifacts_dir / "capture_counts.json").read_text())[
                "missing"
            ]
            == 15
        )
        run.finalize()


def test_isolated_statistics():
    rows = [
        dict(
            family="sheet",
            id=str(i),
            wrong=True,
            correct=False,
            approved=True,
            status="accept",
            expected="review",
            technical=False,
        )
        for i in range(2)
    ]
    refused = [dict(r, status="review", approved=False, wrong=False) for r in rows]
    assert counts(refused)["accepted_error"] is None
    diff = paired(rows, refused)
    assert diff["mcnemar_any_wrong"]["b"] == 1 and diff["wrong_blocked"] == 2


def test_selected_dataset_profiles():
    assert all(
        runner.selected_dataset("workflows", k)
        for k in ("forms", "passages", "documents")
    )
    assert not runner.selected_dataset("workflows", "tables")
    assert runner.selected_dataset("all", "camera_cards")
    assert not runner.selected_dataset("cards", "camera_cards")


def test_approved_result_respects_primary_guard():
    from patramguard.tasks.core import accept, review
    from patramguard.expansion.reviewer import approved_result

    good = accept("200.00", "balance_due", unit="INR")
    bad = accept("200.00", "total", unit="INR")
    for primary in [bad, review("CONFLICT")]:
        denied = approved_result({"original": primary, "guided": good}, "guided")
        assert denied.status == "review" and denied.answer is None
        with pytest.raises(ValueError):
            denied.export()
    assert approved_result({"original": good, "guided": good}, "guided") == good


def test_one_search_log_per_case_in_batch(tmp_path):
    from patramguard.expansion.reader import Fixture
    from patramguard.expansion.pack import key

    cases = list(cards())[:2]
    task = TASKS["card_dob"]
    responses = {
        key(ex.pages[0], task.name, {}, stage): json.dumps(raw)
        for ex in cases
        for stage, raw in ex.scripts[0].items()
    }
    with RunArchiver("test", "batch_logs", "fixture", repo_root=tmp_path) as run:
        batch = list(
            runner.batch_predictions(
                run,
                Fixture(responses),
                task,
                {},
                [x.pages for x in cases],
                ["first", "second"],
                ["B3"],
            )
        )
        assert len(batch) == 2
        for record, _ in batch:
            assert [(s["page"], s["stage"]) for s in record["search"]] == [
                (1, "A"),
                (1, "B"),
            ]
        run.finalize()


def test_authored_partition_is_separate_and_private(tmp_path):
    from patramguard.expansion.capture import authored

    image = tmp_path / "page.png"
    Image.new("RGB", (150, 150)).save(image)
    spec = dict(
        split="validation",
        fictional=True,
        new_material=True,
        no_official_data=True,
        rights_confirmed=True,
        marked_sample=True,
        reviewed_before_inference=True,
        second_check=True,
        files={image.name: sha256_file(image)},
        records=[
            dict(
                task="card_dob",
                query={},
                family="fictional",
                layout="fresh",
                condition="clear",
                pages=[image.name],
                lang="en",
                visible_evidence="DOB field",
                route="accept",
                answer={"role": "card_dob", "value": "2000-02-29"},
            )
        ],
    )
    path = tmp_path / "descriptor.json"
    path.write_text(json.dumps(spec))
    root = tmp_path / "pack"
    with RunArchiver("test", "authored", "fixture", repo_root=tmp_path) as run:
        materialize(root, authored(path, run), run)
        q, refs = validate(root)
        assert refs[q[0]["id"]]["split"] == "validation"
        assert "DOB field" not in (root / "inputs.json").read_text()
        assert (root / "comparison.key").stat().st_size == 32
        spec["no_official_data"] = False
        path.write_text(json.dumps(spec))
        with pytest.raises(ValueError):
            list(authored(path, run))
        run.finalize()


def test_bilingual_controls_and_reviewer_navigation(tmp_path, monkeypatch):
    import patramguard.expansion.reviewer as app

    monkeypatch.setattr(
        app, "RunArchiver", lambda **kw: RunArchiver(repo_root=tmp_path, **kw)
    )
    ex, options = app.demo("invoice_payable", "en-hi", "disagree")
    assert ex.condition == "disagree" and ex.route == "review" and "obscured" in options
    assert len(options) == 6


def test_notebooks_are_unexecuted_and_mount_drive():
    for path in Path("notebooks").glob("Expansion*.ipynb"):
        nb = json.loads(path.read_text())
        cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
        for cell in cells:
            assert cell["execution_count"] is None and not cell["outputs"]
            compile("".join(cell["source"]), str(path), "exec")
        assert "drive.mount" in "".join(cells[0]["source"])
        assert "setup_drive" in path.read_text()


def test_only_pinned_ranker():
    from patramguard.expansion.reporting import load_risk

    with pytest.raises(NotImplementedError):
        load_risk(None, [], {}, "fixture")
