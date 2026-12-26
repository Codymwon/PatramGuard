"""Integrity checks that run before inference, training or result comparison."""
from __future__ import annotations

import json
import os
from pathlib import Path

from patramguard.archive import sha256_file, sha256_json
from patramguard.contracts import CONTRACT_VERSION, PARSER_VERSION, VERIFIER_VERSION
from patramguard.prompts import all_prompt_hashes
from patramguard.readers.patram import MODEL_ID_DEFAULT, PatramConfig, SHA40_RE

COUNTS = {"invoices": 100, "invoices_blur": 100, "receipts": 100, "stress": 240, "roles": 80}
SPLITS = {"fit": 1200, "threshold": 400, "compare": 200, "audit": 500}


def put_new(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
        f.write("\n")


def reader_config(cfg: dict, *, direct_format="json", rows_format="json"):
    model, pilot = cfg.get("model", {}), cfg.get("pilot", {})
    rev = os.environ.get("PATRAM_REVISION") or model.get("revision", "")
    if model.get("revision", rev) != rev or not SHA40_RE.fullmatch(rev):
        raise ValueError("Missing or conflicting pinned Patram revision")
    if (model.get("model_id", MODEL_ID_DEFAULT) != MODEL_ID_DEFAULT
            or model.get("dtype", "bfloat16") != "bfloat16" or model.get("do_sample", False) is not False):
        raise ValueError("Only the pinned greedy BF16 Patram reader is supported")
    sizes = {k: model.get(k, v) for k, v in (
        ("max_image_side", 1600), ("max_new_tokens_direct", 256),
        ("max_new_tokens_rows", 1024), ("max_new_tokens_probe", 512))}
    if any(type(n) is not int or n < 1 for n in sizes.values()):
        raise ValueError("Invalid preprocessing or decoding limits")
    direct = pilot.get("selected_direct_format", direct_format)
    rows = pilot.get("selected_rows_format", rows_format)
    if direct not in ("json", "plain") or rows not in ("json", "table"):
        raise ValueError("Unknown prompt format")
    return PatramConfig(revision=rev, direct_format=direct, rows_format=rows, **sizes)


def runtime_hashes():
    root = Path(__file__).resolve().parent
    return {str(p.relative_to(root.parent)): sha256_file(p)
            for p in sorted([*root.rglob("*.py"), *root.glob("assets/fonts/*.ttf"), root.parent / "evaluate.py"])
            if p.is_file()}


def validate_frozen(cfg: dict):
    from patramguard.freeze import validate_for_freeze

    if cfg.get("frozen") and cfg.get("verifier_version") != VERIFIER_VERSION:
        raise ValueError("Historical policy. Use its original source or freeze a separate v2 config.")
    if cfg.get("frozen") is not True:
        raise ValueError("A complete frozen config is required")
    if cfg.get("policy_hash") != sha256_json({k: v for k, v in cfg.items() if k != "policy_hash"}):
        raise ValueError("Frozen policy hash mismatch")
    errors = validate_for_freeze(cfg)
    if errors:
        raise ValueError("Invalid frozen config: " + ", ".join(errors))
    if (cfg.get("parser_version"), cfg.get("verifier_version"), cfg.get("contract_version")) != (
            PARSER_VERSION, VERIFIER_VERSION, CONTRACT_VERSION):
        raise ValueError("Historical policy. Use its original source or freeze a separate v2 config.")
    required_prompts = {"direct_invoice_json", "direct_invoice_plain", "direct_receipt_json",
                        "direct_receipt_plain", "rows_json", "rows_table", "locate_boxes",
                        "locate_ids", "crop_transcribe"}
    if not {name + ".txt" for name in required_prompts} <= cfg.get("prompt_hashes", {}).keys():
        raise ValueError("Prompt assets missing")
    if cfg.get("prompt_hashes") != all_prompt_hashes() or cfg.get("runtime_hashes") != runtime_hashes():
        raise ValueError("Prompt, source or font hash mismatch")
    paths = cfg["manifests"]
    if set(paths) != set(cfg.get("manifest_hashes", {})):
        raise ValueError("Incomplete manifest pins")
    for name, path in paths.items():
        if not Path(path).is_file() or sha256_file(Path(path)) != cfg["manifest_hashes"][name]:
            raise ValueError(f"Missing or changed manifest: {name}")
    if cfg.get("risk_model_path"):
        from patramguard.risk import RiskModelArtifact
        model_path = Path(cfg["risk_model_path"])
        if sha256_file(model_path) != cfg.get("risk_model_sha256"):
            raise ValueError("Risk model hash mismatch")
        model = RiskModelArtifact.load(model_path)
        if not model.available or model.fit_manifest_hash != checked_split(cfg, "fit")["manifest_hash"]:
            raise ValueError("Invalid risk model lineage")
    reader_config(cfg)


def checked_split(cfg, split):
    if split not in SPLITS:
        raise ValueError("Unexpected partition")
    path = Path(cfg["manifests"][split])
    if cfg.get("frozen") and sha256_file(path) != cfg["manifest_hashes"][split]:
        raise ValueError("Split pin mismatch")
    data = json.loads(path.read_text())
    rows = data["cases"]
    if (data.get("split") != split or data["count"] != len(rows) or len(rows) != SPLITS[split]
            or any(r["split"] != split for r in rows)
            or data.get("manifest_hash") != sha256_json({k: v for k, v in data.items() if k != "manifest_hash"})):
        raise ValueError(f"Invalid {split} manifest")
    for key in ("case_id", "base_id", "case_seed"):
        if len({r[key] for r in rows}) != len(rows):
            raise ValueError(f"Repeated {key} in {split}")
    return data


def validate_split_inputs(cfg, split, rows):
    if split not in ("fit", "threshold", "compare"):
        raise ValueError("Cannot use held-out inputs")
    manifest = checked_split(cfg, split)
    expected = {(r["case_id"], r["base_id"]) for r in manifest["cases"]}
    actual = {(r["case_id"], r["base_id"]) for r in rows}
    if (len(rows) != len(expected) or actual != expected
            or any(r.get("split") != split or r.get("manifest_hash") != manifest["manifest_hash"]
                   or r.get("reader") != "patram" for r in rows)):
        raise ValueError("Wrong, duplicate or missing split records")
    return manifest["manifest_hash"]


def validate_development(cfg):
    """Training and selection never need to open the audit or final manifests."""
    from patramguard.challenges import verify_no_split_leakage
    parts = {name: checked_split(cfg, name)["cases"] for name in ("fit", "threshold", "compare")}
    verify_no_split_leakage(parts)


def validate_partitions(cfg, *, new_audit=False):
    from patramguard.challenges import verify_no_split_leakage
    from patramguard.stress import _theme_for_layout

    splits = {name: checked_split(cfg, name)["cases"] for name in SPLITS}
    verify_no_split_leakage(splits)
    seeds = [r["case_seed"] for rows in splits.values() for r in rows]
    if len(seeds) != len(set(seeds)):
        raise ValueError("Case seed shared across partitions")
    seen = {r[k] for s, rows in splits.items() if s != "audit" for r in rows for k in ("case_id", "base_id")}
    for name, field in (("roles", "cases"), ("photos", "captures")):
        if name in cfg["manifests"]:
            seen.update(r["case_id"] for r in json.loads(Path(cfg["manifests"][name]).read_text())[field])
    if any(seen.intersection((r["case_id"], r["base_id"])) for r in splits["audit"]):
        raise ValueError("Audit ID collision")
    if new_audit:
        if any(not r["case_id"].startswith("v2_") for r in splits["audit"]):
            raise ValueError("The historical audit is closed")
        themes = set()
        for layout in sorted({r["layout_id"] for rows in splits.values() for r in rows}):
            theme = _theme_for_layout(layout)
            signature = (theme.summary_position, theme.font_family, theme.border_style, theme.accent_rgb)
            if signature in themes:
                raise ValueError("Repeated rendered template")
            themes.add(signature)
    return seen


def validate_cases(name, cases, expected):
    if len(cases) != expected or len({c["case_id"] for c in cases}) != expected:
        raise ValueError(f"Missing or duplicate cases in {name}")
    task = "receipt_total" if name == "receipts" else "invoice_payable"
    if any(not c["case_id"] or c["task"] != task for c in cases):
        raise ValueError(f"Invalid identifier or task in {name}")


def check_keys(decisions, expected):
    keys = [(d["suite"], d["case_id"], d["policy"]) for d in decisions]
    if not keys or len(keys) != len(set(keys)) or set(keys) != set(expected):
        raise ValueError("Missing, duplicate or unexpected decision keys")
    return dict(zip(keys, decisions, strict=True))
