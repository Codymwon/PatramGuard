"""Freeze validated development settings into immutable config/frozen.json."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from patramguard.archive import sha256_file, sha256_json
from patramguard.contracts import CONTRACT_VERSION, PARSER_VERSION
from patramguard.prompts import all_prompt_hashes

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


def validate_for_freeze(dev_cfg: dict[str, Any]) -> list[str]:
    """Return list of missing or unresolved mandatory fields preventing freeze."""
    errors: list[str] = []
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

    return errors


def freeze_config(dev_path: Path, out_path: Path) -> dict[str, Any]:
    dev_cfg = json.loads(dev_path.read_text(encoding="utf-8"))
    errors = validate_for_freeze(dev_cfg)
    if errors:
        raise ValueError("Cannot freeze configuration:\n- " + "\n- ".join(errors))

    frozen = json.loads(json.dumps(dev_cfg))
    frozen["frozen"] = True
    frozen["frozen_at_utc"] = datetime.now(timezone.utc).isoformat()
    frozen["contract_version"] = CONTRACT_VERSION
    frozen["parser_version"] = PARSER_VERSION
    frozen["prompt_hashes"] = all_prompt_hashes()

    # Record checksums of referenced manifest files if present
    manifest_hashes: dict[str, str] = {}
    for k, v in frozen.get("manifests", {}).items():
        p = Path(v)
        if p.exists() and p.is_file():
            manifest_hashes[k] = sha256_file(p)
    frozen["manifest_hashes"] = manifest_hashes
    frozen["policy_hash"] = sha256_json(frozen)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return frozen


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Freeze config/dev.json into config/frozen.json")
    parser.add_argument("--config", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        frozen = freeze_config(Path(args.config), Path(args.out))
    except Exception as exc:
        print(f"Freeze failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"frozen": True, "policy_hash": frozen["policy_hash"], "out": args.out}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
