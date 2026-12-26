"""Separate inputs, mock traces, and scoring data. Bind the three to a run archive."""

import json
import secrets
from collections import Counter
from pathlib import Path
from PIL import features
from patramguard.archive import sha256_json, sha256_file
from patramguard.integrity import put_new
from patramguard.readers.image_io import image_sha256, load_sanitized_image
from patramguard.tasks import TASKS
from patramguard.tasks.core import Answer
from . import VERSION
from .examples import GENERATORS
from .printable import booklet, qa_sheet


def opaque(*parts):
    return sha256_json(parts)[:24]


def key(image, task, query, stage):
    return opaque(image_sha256(image), task, query, stage)


def signature(page):
    gray = page.convert("L").resize((17, 16))
    return hex(
        sum(
            (gray.getpixel((x, y)) < gray.getpixel((x + 1, y))) << (y * 16 + x)
            for x in range(16)
            for y in range(16)
        )
    )


def validate_partitions(items):
    seen = {}
    cluster = {}
    signatures = {}
    origins = {}
    for item in items:
        split = item["split"]
        if split not in ("dev", "validation", "benchmark", "reserved"):
            raise ValueError("Unknown split")
        for field in ("family", "layout", "source"):
            if (
                field in item
                and cluster.setdefault((field, item[field]), split) != split
            ):
                raise ValueError("Overlapping " + field)
        for digest in item["pixels"]:
            if seen.setdefault(digest, split) != split:
                raise ValueError("Duplicate pixels across partitions")
        for sig in item["signatures"]:
            h = int(sig, 16)
            for other, partition in signatures.items():
                if partition != split and (h ^ other).bit_count() <= 4:
                    raise ValueError("Near duplicate across partitions")
            signatures[h] = split
        ident = (
            item["family"],
            item["task"],
            item["lang"],
            item["condition"],
            item["dataset"],
        )
        if ident in origins:
            raise ValueError("Duplicate family-condition request")
        origins[ident] = True


def materialize(root, examples, run):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    images = root / "pixels"
    images.mkdir()
    scripts = {}
    inputs = []
    gold = {}
    cards = []
    counts = Counter()
    names = set()
    for ex in examples:
        task = TASKS[ex.task]
        task.request(ex.query)
        if ex.route not in ("accept", "review", "abstain") or (
            ex.route == "accept"
        ) != (ex.answer is not None):
            raise ValueError("Invalid reference")
        if (
            not ex.pages
            or len(ex.pages) != len(ex.scripts)
            or (len(ex.pages) > 1 and ex.task != "document_qa")
        ):
            raise ValueError("Invalid page scope")
        request_id = opaque(ex.dataset, ex.task, ex.family, ex.condition, ex.lang)
        if request_id in gold:
            raise ValueError("Duplicate request")
        pixels = []
        for image, script in zip(ex.pages, ex.scripts):
            digest = image_sha256(image)
            path = images / (digest + ".png")
            if not path.exists():
                image.save(path, compress_level=3)
            pixels.append(digest)
            for stage, response in script.items():
                k = opaque(digest, ex.task, ex.query, stage)
                raw = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
                if scripts.setdefault(k, raw) != raw:
                    raise ValueError("Fixture collision on identical input")
        if ex.dataset in ("study", "cards"):
            cards.append((ex.extra["card"], ex.pages[0]))
        inputs.append(dict(id=request_id, task=ex.task, query=ex.query, pixels=pixels))
        gold[request_id] = dict(
            dataset=ex.dataset,
            lang=ex.lang,
            layout=ex.layout,
            family=ex.family,
            condition=ex.condition,
            split=ex.split,
            kind=ex.kind,
            route=ex.route,
            answer=ex.answer.model_dump() if ex.answer else None,
            reason=ex.extra.get("case", ex.condition),
            extra=ex.extra,
            signatures=[signature(p) for p in ex.pages],
        )
        counts[(ex.dataset, ex.route)] += 1
        names.add(ex.dataset)
        run.checkpoint(dict(request_id=request_id, pixels=pixels, stage="render"))
        run.model_info.update(actual_cases=len(inputs))
    if not inputs:
        raise ValueError("No eligible examples")
    if cards:
        large = "study" in names
        booklet(
            cards,
            root / ("Reserved_study.pdf" if large else "PatramGuard_ID_Pilot.pdf"),
            large,
        )
        conditions = (
            ["clear", "perspective", "low_light", "glare", "obstruction", "motion_blur"]
            if large
            else ["clear", "difficult"]
        )
        put_new(
            root / "shot_list.json",
            [
                dict(card=c, condition=v, captured=False, reviewed=False)
                for c, _ in cards
                for v in conditions
            ],
        )
    if "bilingual" in names or "controls" in names:
        qa_sheet(root / "Indic_QA.png")
    put_new(root / "inputs.json", inputs)
    put_new(root / "references.json", gold)
    put_new(root / "fixture.json", {"reader": "fixture", "responses": scripts})
    if any(row["kind"] != "synthetic" for row in gold.values()):
        # Never publish a guessable digest of a short private answer such as a date.
        (root / "comparison.key").write_bytes(secrets.token_bytes(32))
    seal = dict(
        version=VERSION,
        reader=run.reader,
        run_id=run.run_id,
        requests=len(inputs),
        routes={
            k: {s: counts[k, s] for s in ("accept", "review", "abstain")}
            for k in sorted(names)
        },
        shaping={s: features.version(s) for s in ("raqm", "harfbuzz", "freetype2")},
        files={
            str(p.relative_to(root)): sha256_file(p)
            for p in sorted(root.rglob("*"))
            if p.is_file()
        },
    )
    seal["lineage"] = run.model_info.get("datasets")
    put_new(root / "manifest.json", seal)
    if run.drive_mirror:
        import shutil

        shutil.copytree(root, run.drive_mirror / "local_traces" / run.run_id / "pack")
    return seal


def validate(root, expected=None, other=()):
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest["version"] != VERSION or (
        expected and expected != sha256_file(root / "manifest.json")
    ):
        raise ValueError("Manifest mismatch")
    actual = {
        str(p.relative_to(root)): sha256_file(p)
        for p in root.rglob("*")
        if p.is_file() and p != root / "manifest.json"
    }
    if actual != manifest["files"] or any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("Changed pack contents")
    inputs = json.loads((root / "inputs.json").read_text())
    gold = json.loads((root / "references.json").read_text())
    if any(row["kind"] != "synthetic" for row in gold.values()):
        if (root / "comparison.key").stat().st_size != 32:
            raise ValueError("Missing comparison key")
    if not (
        len(inputs)
        == len(gold)
        == manifest["requests"]
        == len({r["id"] for r in inputs})
    ):
        raise ValueError("Request count or duplicate")
    joined = []
    for item in inputs:
        if set(item) != {"id", "task", "query", "pixels"} or not item["pixels"]:
            raise ValueError("Forbidden input fields")
        TASKS[item["task"]].request(item["query"])
        if len(item["pixels"]) > 1 and item["task"] != "document_qa":
            raise ValueError("Invalid scope")
        g = gold[item["id"]]
        if item["id"] != opaque(
            g["dataset"], item["task"], g["family"], g["condition"], g["lang"]
        ):
            raise ValueError("Opaque request key mismatch")
        if g["kind"] not in (
            "authored",
            "photo",
            "derived",
            "synthetic",
            "native_subset",
        ) or g["lang"] not in ("en", "en-hi", "en-ml", "hi", "ml", "mr", "mixed", "te"):
            raise ValueError("Unknown origin")
        if g["kind"] == "authored":
            src = (manifest.get("lineage") or {}).get("authored")
            if g["dataset"] != "authored" or not src or src["split"] != g["split"]:
                raise ValueError("Missing authored source")
        if g["kind"] in ("native_subset", "derived"):
            from patramguard.benchmarks import catalogue

            meta = catalogue(g["dataset"])[g["dataset"]]
            src = manifest.get("lineage", {}).get(g["dataset"])
            if (
                not src
                or not meta["sample_schema_checked"]
                or src["revision"] != meta["revision"]
            ):
                raise ValueError("Unpinned or restricted data")
        if g["route"] not in ("accept", "review", "abstain") or (
            g["route"] == "accept"
        ) != (g["answer"] is not None):
            raise ValueError("Invalid scoring record")
        if g["answer"]:
            Answer.model_validate(g["answer"])
        for digest, sig in zip(item["pixels"], g["signatures"], strict=True):
            if "pixels/" + digest + ".png" not in actual:
                raise ValueError("Missing image")
            image = load_sanitized_image(root / "pixels" / (digest + ".png"))
            if image_sha256(image) != digest or signature(image) != sig:
                raise ValueError("Changed pixels")
        joined.append({**item, **g})
    validate_partitions([*other, *joined])
    return inputs, gold


def generate(dataset, task=None, lang=None):
    if dataset != "all" and dataset not in GENERATORS:
        from patramguard.benchmarks import catalogue

        if dataset in catalogue():
            raise NotImplementedError(catalogue(dataset)[dataset]["reason"])
        raise ValueError("Unknown synthetic dataset")
    names = [k for k in GENERATORS if k != "study"] if dataset == "all" else [dataset]
    for name in names:
        for ex in GENERATORS[name]():
            if (not task or task == ex.task) and (not lang or ex.lang == lang):
                yield ex
