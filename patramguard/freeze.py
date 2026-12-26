"""Seal a new versioned configuration without altering previous freezes."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from patramguard.archive import sha256_file, sha256_json
from patramguard.contracts import CONTRACT_VERSION, PARSER_VERSION, VERIFIER_VERSION
from patramguard.integrity import put_new, reader_config, runtime_hashes, validate_frozen, validate_partitions
from patramguard.prompts import all_prompt_hashes

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


def validate_for_freeze(dev_cfg: dict[str, Any]) -> list[str]:
    """Return list of missing or unresolved mandatory fields preventing freeze."""
    errors: list[str] = []
    if not {"model_id","revision","dtype","do_sample","max_image_side","max_new_tokens_direct",
            "max_new_tokens_rows"}.issubset(dev_cfg.get("model", {})):
        errors.append("Missing model settings")
    if dev_cfg.get("blur_radius") != 1.2:
        errors.append("Use the registered blur radius 1.2")
    if dev_cfg.get("seed") != 24122026:
        errors.append("Use the registered seed 24122026")
    model_rev = dev_cfg.get("model", {}).get("revision", "")
    if not SHA40_RE.fullmatch(str(model_rev)):
        errors.append("model.revision must be a full 40-char Hugging Face commit SHA")

    datasets = dev_cfg.get("datasets", {})
    for ds_name in ("hyperbots", "sroie"):
        rev = datasets.get(ds_name, {}).get("revision", "")
        if not SHA40_RE.fullmatch(str(rev)):
            errors.append(f"datasets.{ds_name}.revision must be a full 40-char commit SHA")

    pilot = dev_cfg.get("pilot", {})
    if not pilot.get("completed", False):
        errors.append("pilot.completed must be true before freezing")
    if pilot.get("selected_direct_format") not in ("json", "plain"):
        errors.append("pilot.selected_direct_format must be 'json' or 'plain'")
    if pilot.get("selected_rows_format") not in ("json", "table"):
        errors.append("pilot.selected_rows_format must be 'json' or 'table'")

    if not dev_cfg.get("manifests_audited", False):
        errors.append("manifests_audited must be true before freezing")

    if dev_cfg.get("selected_policy") not in ("B3", "B3E", "B3R", "B3ER"):
        errors.append("selected_policy must be one of B3, B3E, B3R, B3ER")

    photo_status = dev_cfg.get("photos", {}).get("status")
    if photo_status not in ("pending", "audited"):
        errors.append("photos.status must be explicitly 'pending' or 'audited'")

    for ds, name in (("hyperbots", "hyperbots-inc/synthetic-invoice-totals"),
                     ("sroie", "jsdnrs/ICDAR2019-SROIE")):
        info = datasets.get(ds, {})
        if info.get("name") != name or info.get("split") != "test":
            errors.append(f"Unsupported {ds} dataset or split")
    required = {"fit", "threshold", "compare", "audit", "roles", "receipt_keys"}
    if photo_status == "audited":
        required.add("photos")
        if dev_cfg["photos"].get("n_photos", 0) <= 0 or dev_cfg["photos"]["n_photos"] != 2 * dev_cfg["photos"].get("n_sheets", 0):
            errors.append("Audited photos require two views per sheet")
    if not required.issubset(dev_cfg.get("manifests", {})):
        errors.append("Required manifests are missing")
    base = dev_cfg.get("enabled_base_policies", [])
    ext = dev_cfg.get("enabled_advanced_policies", [])
    if (not set(base) <= {"B0", "B1", "B2", "B3", "B4"} or "B3" not in base
            or not set(ext) <= {"B3E", "B3R", "B3ER"} or len(set(base + ext)) != len(base + ext)
            or dev_cfg.get("selected_policy") not in base + ext):
        errors.append("Inconsistent policy set")
    if any(p in ext for p in ("B3R", "B3ER")) and (
            not dev_cfg.get("risk_model_path") or dev_cfg.get("risk_threshold") is None
            or not dev_cfg.get("b3r", {}).get("enabled")):
        errors.append("Risk extension requires a trained model and threshold")
    if any(p in ext for p in ("B3E", "B3ER")) and (
            not dev_cfg.get("b3e", {}).get("enabled") or dev_cfg["b3e"]["method"] not in ("boxes", "ids")):
        errors.append("Evidence extension requires a qualified localisation method")
    return errors


def freeze_config(dev_path: Path, out_path: Path, *, public: bool = False) -> dict[str, Any]:
    dev_cfg = json.loads(dev_path.read_text(encoding="utf-8"))
    if out_path.exists():
        raise FileExistsError("Freeze requires a new path")
    if dev_cfg.get("frozen"):
        raise ValueError("Use an unfrozen development config")
    if public:
        dev_cfg["photos"] = {"status": "pending"}
        dev_cfg["manifests"].pop("photos", None)
    errors = validate_for_freeze(dev_cfg)
    if errors:
        raise ValueError("Cannot freeze configuration:\n- " + "\n- ".join(errors))

    frozen = json.loads(json.dumps(dev_cfg))
    frozen["frozen"] = True
    frozen["frozen_at_utc"] = datetime.now(timezone.utc).isoformat()
    frozen["contract_version"] = CONTRACT_VERSION
    frozen["parser_version"] = PARSER_VERSION
    frozen["prompt_hashes"] = all_prompt_hashes()
    frozen["verifier_version"] = VERIFIER_VERSION
    frozen["runtime_hashes"] = runtime_hashes()
    reader_config(frozen)
    if frozen.get("risk_model_path"):
        frozen["risk_model_sha256"] = sha256_file(Path(frozen["risk_model_path"]))

    # Every declared input must exist before writing any output.
    manifest_hashes: dict[str, str] = {}
    for k, v in frozen.get("manifests", {}).items():
        p = Path(v)
        if not p.is_file():
            raise ValueError(f"Missing manifest: {k}")
        manifest_hashes[k] = sha256_file(p)
    frozen["manifest_hashes"] = manifest_hashes
    frozen["policy_hash"] = sha256_json(frozen)

    validate_frozen(frozen)
    validate_partitions(frozen)
    put_new(out_path, frozen)
    return frozen


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seal development settings in a new v2 output file")
    parser.add_argument("--config", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--public", action="store_true", help="Explicit 620-request profile without photos")
    args = parser.parse_args(argv)
    from patramguard.archive import RunArchiver
    try:
        with RunArchiver(stage="select", tag="freeze_v2", reader="patram",
                         scientific_status="exploratory_post_hoc") as run:
            frozen = freeze_config(Path(args.config), Path(args.out), public=args.public)
            run.configure(Path(args.out), frozen)
            run.model_info.update(live_inference=False)
            run.copy_into_artifacts(Path(args.out))
            run.finalize(metrics={"policy_hash": frozen["policy_hash"]}, log_milestone=True,
                         note="Versioned configuration sealed without model calls.")
    except Exception as exc:
        print(f"Freeze failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"frozen": True, "policy_hash": frozen["policy_hash"], "out": args.out}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
