"""Build a fresh source tree without Git history, private captures or old run directories."""
import json
from pathlib import Path
import re
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from patramguard.archive import RunArchiver, sha256_file
from patramguard.integrity import put_new

# An explicit list keeps an untracked research script, local credential or test image
# out of the distribution, even when it happens to have a source-like extension.
FILES = """
.gitignore AGENTS.md README.md DEVELOPMENT.md EXPANSION.md DATASETS.md
pyproject.toml constraints-gpu.txt requirements.lock app.py evaluate.py
scripts/build_release.py scripts/test_offline.py scripts/verify_batch_parity.py
scripts/colab_g4_pipeline.py scripts/colab_milestone2_pilot.py scripts/colab_milestone2b_pilots.py
tests/test_batch_inference.py tests/test_cli_metrics_and_hygiene.py tests/test_t01_t28_core.py
tests/test_t29_t44_extensions.py tests/test_safety_v2.py tests/test_repro_v2.py
data/manifests/receipt_keys.json data/manifests/roles.json
data/manifests/split_fit.json data/manifests/split_threshold.json
data/manifests/split_compare.json data/manifests/split_audit.json
examples/advance.png
""".split()
MODULES = """__init__ archive audit challenges colab contracts data evidence freeze geometry infer
integrity metrics money photos pipeline prompts repro risk roles select_policy stress telemetry verify
readers/__init__ readers/fixture readers/image_io readers/patram""".split()
FILES.extend(f"patramguard/{name}.py" for name in MODULES)
FILES.extend(f"prompts/{name}.txt" for name in (
    "direct_invoice_json", "direct_invoice_plain", "direct_receipt_json", "direct_receipt_plain",
    "locate_boxes", "locate_ids", "crop_transcribe", "rows_json", "rows_table"))
FILES.extend(f"patramguard/assets/fonts/{name}" for name in (
    "NotoSans-Regular.ttf", "NotoSans-Bold.ttf", "NotoSans-Italic.ttf", "NotoSerif-Regular.ttf",
    "NotoSerif-Bold.ttf", "DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf",
    "LICENSE-DejaVu.txt", "OFL-Noto.txt"))


FILES.extend("""
docs/EXPANSION_CHECKLIST.md docs/X1.md docs/SOURCES.md data/manifests/expansion/protocol.json
notebooks/Expansion_comparison.ipynb notebooks/Expansion_development.ipynb
scripts/colab_expansion.py scripts/verify_expansion_release.py
patramguard/expand.py patramguard/assets/fonts/NotoSansMalayalam-Regular.ttf
patramguard/assets/fonts/NotoSansDevanagari-Regular.ttf patramguard/assets/fonts/OFL-Indic.txt
tests/expansion/test_tasks.py tests/expansion/test_workflow.py
""".split())
for package,modules in {
    'tasks':'__init__ core fields finance marked_option passage_span table_cell',
    'expansion':'__init__ capture examples pack printable reader reporting reviewer runner settings render',
    'benchmarks':'__init__ catalogue native structures',
}.items():
    FILES.extend(f'patramguard/{package}/{name}.py' for name in modules.split())
FILES.extend(f'config/expansion/{name}.json' for name in
    'default bilingual card_dob controls fields financial marked_option ocr short study table_cell workflows'.split())


def build(destination):
    destination.mkdir(parents=True, exist_ok=False)
    cfg = json.loads((ROOT / "config/dev.json").read_text())
    cfg["photos"] = {"status": "pending"}
    cfg["manifests"].pop("photos", None)
    put_new(destination / "config/dev.json", cfg)
    for name in FILES:
        src = ROOT / name
        if src.resolve() != src or not src.is_file():
            raise ValueError(f"Missing or linked release input {name}")
        out = destination / name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
    entries = {}
    for file in sorted(destination.rglob("*")):
        if file.is_file():
            if file.suffix not in (".ttf", ".png"):
                text = file.read_text()
                if re.search(r"\b\d{8}_\d{6}\.jpe?g\b|(?<![\w.])/home/[a-z0-9_-]+/|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", text, re.I):
                    raise ValueError(f"Private material in {file.name}")
            entries[file.relative_to(destination).as_posix()] = sha256_file(file)
    put_new(destination / "SOURCE_SHA256.json", entries)
    return entries


def pack(destination: Path, entries: dict[str, str]) -> Path:
    """Use fixed metadata and the allowlist, independent of local timestamps."""
    archive = destination.with_suffix(".zip")
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as output:
        for name in sorted([*entries, "SOURCE_SHA256.json"]):
            source = destination / name
            if name in entries and sha256_file(source) != entries[name]:
                raise ValueError(f"Source changed while packaging {name}")
            member = zipfile.ZipInfo(f"PatramGuard/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            output.writestr(member, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return archive


def main():
    with RunArchiver(stage="repro", tag="source_release", reader="fixture") as run:
        destination = Path("work") / run.run_id / "PatramGuard"
        entries = build(destination)
        run.write_artifact_json("SOURCE_SHA256.json", entries)
        archive = pack(destination, entries)
        print(f"Built {archive} ({len(entries)} files)")
        run.finalize(metrics={"source_files": len(entries), "zip_sha256": sha256_file(archive)},
                     note="Local source-only export. No model calls or publishing.", log_milestone=True)


if __name__ == "__main__":
    main()
