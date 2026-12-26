"""Real camera intake for the eight fictional cards and optional new invoice retakes."""

from patramguard.archive import sha256_file
from patramguard.readers.image_io import load_sanitized_image, image_sha256
from patramguard.tasks.core import Answer
from patramguard.tasks.fields import iso_date
from .examples import Example
from .printable import PILOT_KEY
from .pack import opaque
import json

GUIDE = {
    "blur": "Rest the phone on a support. Tap the text to focus and hold still.",
    "glare": "Turn off flash and move away from reflections.",
    "cropped": "Include all four edges, the footer and both margins.",
    "obstruction": "Uncover the printed row and keep fingers out of the frame.",
    "low_light": "Move to even, diffuse light. Avoid hard shadows.",
    "tilt": "Hold the lens parallel to the sheet, directly above its centre.",
}


def ingest(path, run):
    if not path:
        raise NotImplementedError("NO_PHOTOGRAPHS")
    doc = json.loads(path.read_text())
    if doc["study"] == "study":
        raise NotImplementedError("LARGE_STUDY_PENDING_PILOT")
    if doc["study"] not in ("cards", "financial"):
        raise ValueError("Unknown collection")
    cards = doc["study"] == "cards"
    if not all(
        doc.get(k) is True
        for k in (
            "fictional",
            "real_camera",
            "consent",
            "reviewed_before_inference",
            "background_screened",
            "unchanged_sheet",
        )
    ):
        raise ValueError("Missing provenance")
    if cards and doc.get("fluent_review") is not True:
        raise NotImplementedError("MALAYALAM_REVIEW_REQUIRED")
    ids = [r[0] for r in PILOT_KEY] if cards else doc["sheets"]
    views = ["clear", "difficult"] if cards else ["difficult", "guided"]
    expected = {(key, condition) for key in ids for condition in views}
    seen = set()
    images = set()
    results = []
    for r in doc["records"]:
        pair = r["id"], r["condition"]
        if pair not in expected or pair in seen:
            raise ValueError("Unknown or duplicate capture")
        seen.add(pair)
        if r.get("failed") is True:
            continue
        if not r.get("visible_evidence") or r.get("reviewed") is not True:
            raise ValueError("Audit each view")
        file = path.parent / r["path"]
        if (
            not file.resolve().is_relative_to(path.parent.resolve())
            or sha256_file(file) != r["sha256"]
        ):
            raise ValueError("Unverified file")
        img = load_sanitized_image(file)
        h = image_sha256(img)
        if h in images:
            raise ValueError("Duplicate capture")
        images.add(h)
        answer = Answer.model_validate(r["answer"]) if r["answer"] is not None else None
        if r["route"] not in ("accept", "review", "abstain") or (
            r["route"] == "accept"
        ) != (answer is not None):
            raise ValueError("Invalid reference route")
        if (
            cards
            and answer
            and (answer.role != "card_dob" or iso_date(answer.value) != answer.value)
        ):
            raise ValueError("Invalid full date")
        if not cards and answer and answer.role not in ("total", "balance_due"):
            raise ValueError("Invalid payable role")
        results.append(
            Example(
                "camera_cards" if cards else "camera_financial",
                "card_dob" if cards else "invoice_payable",
                opaque("sheet", r["id"]),
                r["condition"],
                [img],
                [{}],
                answer,
                r["route"],
                "en-ml" if cards else "en",
                opaque("layout", r["layout"]),
                extra={
                    "visible_evidence": r["visible_evidence"],
                    "source_sha256": r["sha256"],
                    "pair": opaque(r["id"][0]) if cards else None,
                },
                kind="photo",
            )
        )
    run.append_local_trace("capture.jsonl", doc)
    run.write_artifact_json(
        "capture_counts.json",
        dict(
            reader=run.reader,
            expected=len(expected),
            actual=len(results),
            failed=len(seen) - len(results),
            missing=len(expected - seen),
        ),
    )
    if seen != expected or len(seen) != len(results):
        raise ValueError("Incomplete capture collection")
    yield from results


def authored(path, run):
    """New, independently reviewed fictional pages. No official labels or fixture scripts."""
    from patramguard.tasks import TASKS

    if not path:
        raise NotImplementedError("NEW_REVIEWED_FICTIONAL_INPUTS_REQUIRED")
    doc = json.loads(path.read_text())
    if doc["split"] not in {"dev", "validation", "benchmark"}:
        raise ValueError("Unsupported split")
    if not all(
        doc.get(k) is True
        for k in (
            "fictional",
            "new_material",
            "no_official_data",
            "rights_confirmed",
            "marked_sample",
            "reviewed_before_inference",
            "second_check",
        )
    ):
        raise ValueError("Independent review required")
    run.append_local_trace("authored.jsonl", doc)
    run.model_info["datasets"] = {
        "authored": dict(
            name="Independent fictional collection",
            revision=sha256_file(path),
            file_hashes=sorted(doc["files"].values()),
            split=doc["split"],
        )
    }
    for row in doc["records"]:
        task = TASKS[row["task"]]
        if row["lang"] != "en" and doc.get("fluent_review") is not True:
            raise NotImplementedError("LANGUAGE_REVIEW_REQUIRED")
        if not row.get("visible_evidence") or not all(
            row.get(k) for k in ("family", "layout", "condition", "pages")
        ):
            raise ValueError("Missing provenance")
        pages = []
        for name in row["pages"]:
            file = path.parent / name
            if (
                not file.resolve().is_relative_to(path.parent.resolve())
                or sha256_file(file) != doc["files"][name]
            ):
                raise ValueError("Changed page")
            pages.append(load_sanitized_image(file))
        q = task.request(row["query"])
        answer = (
            Answer.model_validate(row["answer"]) if row["answer"] is not None else None
        )
        if answer:
            if task.financial:
                allowed = (
                    {"total", "balance_due"}
                    if task.name == "invoice_payable"
                    else {"total"}
                )
                if answer.role not in allowed:
                    raise ValueError("Wrong financial reference")
            elif answer.role != task.name:
                raise ValueError("Wrong role")
            if task.name in ("table_cell", "marksheet_marks") and (
                not answer.unit or answer.header != q.column or answer.row != q.row
            ):
                raise ValueError("Query mismatch")
            if task.name == "document_qa" and (
                not answer.page or answer.page > len(pages)
            ):
                raise ValueError("Unsupported page")
            if task.name == "card_dob" and iso_date(answer.value) != answer.value:
                raise ValueError("Need a complete date")
        elif task.name == "ocr_block":
            raise ValueError("OCR requires a reference")
        yield Example(
            "authored",
            task.name,
            opaque(row["family"]),
            opaque(row["condition"]),
            pages,
            [{} for _ in pages],
            answer,
            row["route"],
            row["lang"],
            opaque(row["layout"]),
            q.model_dump(),
            extra={"visible_evidence": row["visible_evidence"]},
            split=doc["split"],
            kind="authored",
        )
