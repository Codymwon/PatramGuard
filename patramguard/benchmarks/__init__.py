"""Offline, explicitly reviewed intake. Never accept licence terms or fetch images on a user's behalf."""

import json
from pathlib import Path
from collections import defaultdict
from .catalogue import catalogue, SOURCES
from .native import ocr_scores as ocr_scores
from patramguard.archive import sha256_file, sha256_json
from patramguard.expansion.examples import Example, marked, passage
from patramguard.expansion.pack import opaque
from patramguard.tasks.core import Answer, TableQuery
from patramguard.readers.image_io import load_sanitized_image


def require(record, *keys):
    if not isinstance(record, dict) or any(k not in record for k in keys):
        raise ValueError("Source schema mismatch")


def sample(items, limit):
    if len({r["id"] for r in items}) != len(items):
        raise ValueError("Duplicate source")
    return sorted(items, key=lambda x: sha256_json(["X1", x["id"]]))[:limit]


def bhasha(row, lang):
    fields = ["question_translated", *[f"option_{k}_translated" for k in "abcd"]]
    require(row, "id", "target_lang", "correct_answer", "question", *fields)
    if (
        row["target_lang"] != lang
        or lang not in ("ml", "hi")
        or row["correct_answer"] not in tuple("ABCD")
        or not all(isinstance(row[k], str) and row[k].strip() for k in fields)
    ):
        raise ValueError("Invalid translation")
    return row[fields[0]], [row[k] for k in fields[1:]], row["correct_answer"]


def indicqa(raw):
    require(raw, "version", "data")
    for doc in raw["data"]:
        require(doc, "paragraphs")
        for p in doc["paragraphs"]:
            require(p, "context", "qas")
            for q in p["qas"]:
                require(q, "id", "answers", "question")
                for a in q["answers"]:
                    require(a, "text", "answer_start")
                    start = a["answer_start"]
                    if (
                        start < 0
                        or p["context"][start : start + len(a["text"])] != a["text"]
                    ):
                        raise ValueError("Answer offset mismatch")
                if len({a["text"] for a in q["answers"]}) == 1:
                    yield dict(
                        id=q["id"],
                        context=p["context"],
                        question=q["question"],
                        answer=q["answers"][0]["text"],
                    )


def government(annotation):
    require(annotation, "doc_id", "image", "blocks")
    for block in annotation["blocks"]:
        require(block, "id", "type", "order", "scope", "poly", "text")
    return [
        b
        for b in annotation["blocks"]
        if str(b["type"]).lower() == "table" and b.get("html")
    ]


def sarvam(row):
    require(row, "image", "image_name", "language", "gt")
    if not isinstance(row["gt"], str) or not row["gt"].strip():
        raise ValueError("No transcription")
    return {"Hindi": "hi", "Malayalam": "ml", "English": "en"}[row["language"]]


def local(root, path):
    target = (root / path).resolve()
    if (
        not target.is_relative_to(root.resolve())
        or not target.is_file()
        or "raw_responses" in target.parts
    ):
        raise ValueError("Unsafe source path")
    return target


def records(path):
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq

        for batch in pq.ParquetFile(path).iter_batches(batch_size=16):
            yield from batch.to_pylist()
    else:
        for line in path.read_text().splitlines():
            yield json.loads(line)


def intake(source, path, run):
    meta = catalogue(source)[source]
    if SOURCES[source][4]:
        raise NotImplementedError(meta["reason"])
    if not path:
        raise NotImplementedError("REVIEWED_LOCAL_INTAKE_REQUIRED")
    root = path.parent
    doc = json.loads(path.read_text())
    require(
        doc,
        "source",
        "revision",
        "files",
        "review",
        "evaluation",
        "adaptation",
        "redistribution",
        "split",
        "access_date",
        "attribution",
        "modifications",
        "license",
    )
    if (
        doc["source"] != source
        or doc["revision"] != meta["revision"]
        or doc["license"] != meta["license"]
    ):
        raise ValueError("Unexpected revision or licence")
    if doc["evaluation"] is not True or (
        source != "sarvam" and doc["adaptation"] is not True
    ):
        raise NotImplementedError("PERMISSION_REQUIRED")
    if doc["split"] not in ("validation", "benchmark"):
        raise ValueError("Official data cannot enter development")
    checked = {}
    for name, digest in doc["files"].items():
        file = local(root, name)
        if sha256_file(file) != digest:
            raise ValueError("Source hash mismatch")
        checked[name] = file
    if len({r["id"] for r in doc["review"]}) != len(doc["review"]):
        raise ValueError("Duplicate reviews")
    eligible = {
        r["id"]: r
        for r in doc["review"]
        if all(
            r.get(k) is True
            for k in (
                "non_sensitive",
                "permitted",
                "reviewed",
                "legible",
                "second_check",
            )
        )
    }
    run.model_info.update(
        datasets={
            source: dict(
                name=meta["title"],
                revision=doc["revision"],
                intake_sha256=sha256_file(path),
                file_hashes=sorted(doc["files"].values()),
                approved=len(eligible),
                excluded=len(doc["review"]) - len(eligible),
            )
        }
    )
    run.append_local_trace("lineage.jsonl", doc)
    if not eligible:
        raise NotImplementedError("NO_REVIEWED_SOURCES")
    split = doc["split"]
    if source in ("indicgov", "pubtables"):
        for r in sample(list(eligible.values()), 30):
            raw = json.loads(checked[r["annotation"]].read_text())
            if source == "indicgov":
                if (
                    raw["doc_id"] != r["id"]
                    or not government(raw)
                    or Path(r["image"]).stem != r["id"]
                ):
                    raise ValueError("Unpaired or unverified table")
            else:
                from .structures import pubtables_cells, pubtables_xml

                candidates = [t for t in raw if t["structure_id"] == r["id"]]
                if len(candidates) != 1 or Path(r["image"]).stem != r["id"]:
                    raise ValueError("Unpaired table crop")
                pubtables_cells(candidates[0])
                pubtables_xml(checked[r["structure"]].read_bytes())
                if r.get("no_medical_content") is not True:
                    raise ValueError("Requires separate subject screen")
            image = load_sanitized_image(checked[r["image"]])
            queries = r["queries"]
            if len({sha256_json(x["query"]) for x in queries}) != 3 or [
                x["route"] for x in queries
            ] != ["accept", "accept", "abstain"]:
                raise ValueError("Need target, nearby, verified absent")
            for condition, request in zip(("target", "nearby", "absent"), queries):
                q = TableQuery.model_validate(request["query"])
                ans = (
                    Answer.model_validate(request["answer"])
                    if request["answer"]
                    else None
                )
                if ans and (
                    ans.row != q.row
                    or ans.header != q.column
                    or not ans.unit
                    or ans.role != "table_cell"
                ):
                    raise ValueError("Missing full cell evidence")
                if r["language"] not in ("en", "hi", "mr", "mixed"):
                    raise ValueError("Language")
                yield Example(
                    source,
                    "table_cell",
                    opaque(r["id"]),
                    condition,
                    [image],
                    [{}],
                    ans,
                    request["route"],
                    r["language"],
                    "public-table",
                    q.model_dump(),
                    split=split,
                    kind="derived",
                )
    elif source == "sarvam":
        if doc.get("source_split") != "small_representative":
            raise ValueError("Wrong OCR split")
        buckets = defaultdict(list)
        for name in doc["records"]:
            for row in records(checked[name]):
                if row["image_name"] in eligible:
                    buckets[sarvam(row)].append(dict(id=row["image_name"], row=row))
        for lang, items in buckets.items():
            for item in sample(items, 20):
                row = item["row"]
                data = row["image"]
                image = load_sanitized_image(
                    data["bytes"]
                    if isinstance(data, dict) and data.get("bytes")
                    else checked[data]
                )
                review = eligible[item["id"]]
                yield Example(
                    source,
                    "ocr_block",
                    opaque(review.get("family", item["id"])),
                    "block-" + opaque(item["id"]),
                    [image],
                    [{}],
                    Answer(role="ocr_block", value=row["gt"]),
                    lang=lang,
                    layout="crop",
                    extra={"numbers": review.get("numbers", [])},
                    split=split,
                    kind="native_subset",
                )
    elif source == "bhasha":
        if doc.get("configuration") != "BBF":
            raise ValueError("Wrong configuration")
        pairs = defaultdict(dict)
        for lang in ("hi", "ml"):
            for row in records(checked[doc["records"][lang]]):
                if row["id"] in eligible:
                    if lang in pairs[row["id"]]:
                        raise ValueError("Duplicate translation")
                    pairs[row["id"]][lang] = row
        aligned = []
        for ident, pair in pairs.items():
            if set(pair) == {"hi", "ml"} and all(
                pair["hi"][k] == pair["ml"][k]
                for k in (
                    "question",
                    "correct_answer",
                    "option_a",
                    "option_b",
                    "option_c",
                    "option_d",
                )
            ):
                aligned.append(dict(id=ident, pair=pair))
        if not aligned:
            raise NotImplementedError("NO_VERIFIED_LANGUAGE_PAIRS")
        for i, item in enumerate(sample(aligned, 24)):
            for lang, row in item["pair"].items():
                for ex in marked(i, lang, *bhasha(row, lang), opaque(item["id"])):
                    ex.split = split
                    ex.scripts = [{}]
                    yield ex
    elif source == "indicqa":
        for lang, name in doc["records"].items():
            if lang not in ("ml", "hi"):
                raise ValueError("Language")
            for item in indicqa(json.loads(checked[name].read_text())):
                if (
                    item["id"] in eligible
                    and eligible[item["id"]].get("only_support_confirmed") is True
                ):
                    for ex in passage(
                        opaque(item["context"]),
                        lang,
                        item["context"],
                        item["question"],
                        item["answer"],
                        "derived",
                    ):
                        ex.condition += "-" + opaque(item["id"])
                        ex.split = split
                        ex.scripts = [{}]
                        yield ex
