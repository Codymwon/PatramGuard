"""Colab L4 Milestone 2b runner: Format Pilot v2 + Localisation Pilot (boxes vs IDs) + T01/T04/T05 live check."""

from __future__ import annotations

import json
import os
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from patramguard.archive import RunArchiver, sha256_file
from patramguard.contracts import BBox
from patramguard.data import project_pixel_only
from patramguard.evidence import _parse_locator_response
from patramguard.geometry import box_coverage, boxes_overlap, propose_cc_regions, render_id_marked_copy
from patramguard.money import parse_money
from patramguard.pipeline import evaluate_policies_for_image
from patramguard.readers.patram import PatramConfig, PatramReader
from patramguard.roles import labels_compatible
from patramguard.stress import build_smoke_specs, generate_dev_and_pilot_specs, render_invoice


def _resolve_token_and_drive() -> Path | None:
    token = os.environ.get("HF_TOKEN")
    if not token:
        try:
            from google.colab import userdata  # type: ignore

            token = userdata.get("HF_TOKEN")
            if token:
                os.environ["HF_TOKEN"] = token
        except Exception:
            pass
    if not token:
        raise RuntimeError("HF_TOKEN missing from env / Colab Secrets.")

    drive_root = Path("/content/drive/MyDrive/PatramGuard_Artifacts")
    if Path("/content/drive/MyDrive").exists():
        drive_root.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("PATRAMGUARD_DRIVE_MIRROR", str(drive_root))
        hf_home = drive_root / "hf_cache"
        hf_home.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("HF_HOME", str(hf_home))
        return drive_root
    return None


def _run_localisation_pilot(reader: PatramReader, cfg_path: Path, out_dir: Path) -> dict[str, Any]:
    """Compare native 0-1000 boxes vs connected-component margin IDs on dev_loc_11..20 (10 dev pages)."""
    loc_specs = [s for s in generate_dev_and_pilot_specs() if s.metadata.get("in_localisation_pilot")]
    assert len(loc_specs) == 10

    archiver = RunArchiver(
        stage="localisation_pilot",
        tag="boxes_vs_ids",
        reader="patram",
        scientific_status="dev",
    )
    results: dict[str, list[dict[str, Any]]] = {"boxes": [], "ids": []}

    for spec in loc_specs:
        img, rinfo = render_invoice(spec)
        pix = project_pixel_only({"image": img}, "invoice_payable")
        # Reference box for the target row (used ONLY post-hoc to score localisation quality on dev!)
        target_ref = None
        for rb in rinfo["reference_boxes"]:
            if rb["role"] == ("balance_due" if spec.expected_role == "balance_due" else "invoice_total"):
                target_ref = rb
        assert target_ref is not None
        ref_v = BBox(
            x1=target_ref["value_box"][0],
            y1=target_ref["value_box"][1],
            x2=target_ref["value_box"][2],
            y2=target_ref["value_box"][3],
        )
        ref_l = BBox(
            x1=target_ref["label_box"][0],
            y1=target_ref["label_box"][1],
            x2=target_ref["label_box"][2],
            y2=target_ref["label_box"][3],
        )
        target_mag = parse_money(spec.amount_or_null).magnitude

        for method in ("boxes", "ids"):
            id_map = None
            if method == "ids":
                id_map = propose_cc_regions(pix.image)
                marked = render_id_marked_copy(pix.image, id_map)
                raw = reader.locate(marked, method="ids")
            else:
                raw = reader.locate(pix.image, method="boxes")
            cm = reader.last_call_metrics
            items, _, err = _parse_locator_response(
                raw, pix.image.width, pix.image.height, method=method, id_map=id_map  # type: ignore[arg-type]
            )
            matched = None
            if err is None:
                for it in items:
                    pm = parse_money(it.get("value_text"))
                    if pm.magnitude == target_mag and labels_compatible(target_ref["label"], it.get("label")):
                        matched = it
                        break

            val_cov = 0.0
            label_intact = False
            fully_enclosed_clean = False
            if matched is not None:
                pred_v: BBox = matched["value_box"]
                val_cov = box_coverage(pred_v, ref_v)
                label_intact = not boxes_overlap(pred_v, ref_l)
                fully_enclosed_clean = (val_cov >= 0.85) and label_intact

            rec = {
                "case_id": spec.case_id,
                "method": method,
                "parse_error": err,
                "n_items": len(items),
                "matched_target": matched is not None,
                "target_value_coverage": round(val_cov, 4),
                "adjacent_label_intact": label_intact,
                "fully_enclosed_clean": fully_enclosed_clean,
                "latency_sec": cm.latency_sec if cm else None,
                "raw_output": raw[:800],
            }
            results[method].append(rec)

    boxes_clean = sum(1 for r in results["boxes"] if r["fully_enclosed_clean"])
    ids_clean = sum(1 for r in results["ids"] if r["fully_enclosed_clean"])
    if max(boxes_clean, ids_clean) >= 7:
        selected = "boxes" if boxes_clean >= ids_clean else "ids"
        b3e_enabled = True
        rationale = f"Selected '{selected}' ({max(boxes_clean, ids_clean)}/10 clean target enclosures >= 7/10 threshold)"
    else:
        selected = "none"
        b3e_enabled = False
        rationale = (
            f"Neither localisation method met >=7/10 reliability threshold "
            f"(boxes={boxes_clean}/10, ids={ids_clean}/10); disabling B3E and B3ER cleanly."
        )

    out = {
        "n_pages": 10,
        "boxes_clean_enclosures": boxes_clean,
        "ids_clean_enclosures": ids_clean,
        "selected_method": selected,
        "b3e_enabled": b3e_enabled,
        "rationale": rationale,
        "results": results,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "localisation_pilot.json"
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    archiver.copy_into_artifacts(out_path)
    archiver.finalize(
        exit_code=0,
        run_status="complete",
        metrics=out,
        config_info={"path": str(cfg_path), "sha256": sha256_file(cfg_path)},
        note=rationale,
        log_milestone=True,
        inspect_torch=True,
    )
    return out


def _run_t01_t05_live_sanity(reader: PatramReader, direct_fmt: str, rows_fmt: str, out_dir: Path) -> dict[str, Any]:
    """Live real-Patram sanity check on T01 (accept), T04 (conflict review), T05 (obscured abstain)."""
    reader.config.direct_format = direct_fmt  # type: ignore[assignment]
    reader.config.rows_format = rows_fmt  # type: ignore[assignment]
    specs = {s.case_id: s for s in build_smoke_specs()}
    out_cases: dict[str, Any] = {}
    for cid in ("T01", "T04", "T05"):
        img, _ = render_invoice(specs[cid])
        pix = project_pixel_only({"image": img}, "invoice_payable")
        decs, trace, _, _ = evaluate_policies_for_image(
            pix.image,
            pix.task,
            reader,
            ["B0", "B3"],
            direct_format=direct_fmt,  # type: ignore[arg-type]
            rows_format=rows_fmt,  # type: ignore[arg-type]
        )
        out_cases[cid] = {
            "expected_action": specs[cid].expected_action,
            "expected_amount": specs[cid].amount_or_null,
            "B0": decs["B0"].to_public_dict(),
            "B3": decs["B3"].to_public_dict(),
            "direct_raw": trace.direct_raw,
            "rows_raw": trace.rows_raw,
            "token_stats": trace.token_stats,
            "lat_a": trace.latency_direct_sec,
            "lat_b": trace.latency_rows_sec,
        }
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "t01_t04_t05_live.json"
    p.write_text(json.dumps(out_cases, indent=2) + "\n", encoding="utf-8")
    return out_cases


def main() -> int:
    drive_root = _resolve_token_and_drive()
    cfg_path = Path("config/dev.json")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    revision = cfg["model"]["revision"]
    os.environ["PATRAM_REVISION"] = revision

    # Load ONE PatramReader once for the entire process (keeps L4 peak VRAM ~16.5 GB, zero OOM!)
    import evaluate as ev_mod

    reader = PatramReader(
        PatramConfig(
            model_id=cfg["model"]["model_id"],
            revision=revision,
            direct_format="plain",
            rows_format="table",
        )
    )

    arch_pilot = RunArchiver(stage="pilot", tag="fmt4way_v2", reader="patram", scientific_status="dev")
    pilot_out, rc = ev_mod._run_pilot_suite(cfg, Path("results/pilot_v2"), arch_pilot, reader=reader)
    arch_pilot.finalize(
        exit_code=rc,
        run_status="complete" if rc == 0 else "failed",
        metrics=pilot_out,
        config_info={"path": str(cfg_path), "sha256": sha256_file(cfg_path)},
        note=(
            f"Format Pilot v2 (official hf_examples.py adapter + refined dev prompts): "
            f"winner_a={pilot_out['selected_direct_format']}, winner_b={pilot_out['selected_rows_format']}"
        ),
        log_milestone=True,
        inspect_torch=True,
    )
    print("\n=== FORMAT PILOT V2 SUMMARY ===")
    print(f"Winner A: {pilot_out['selected_direct_format']} | Winner B: {pilot_out['selected_rows_format']}")
    print(f"Token logprob alignments: {pilot_out['token_logprob_alignment_count']}/10")
    for row in pilot_out["b3_dev_diagnostic"]:
        print(f"  {row['case_id']}: exp={row['expected_action']}({row['expected_amount']}) -> B3={row['b3_status']}({row['b3_amount']}) [{row['b3_reason']}] ok={row['b3_correct']}")

    reader.config.direct_format = pilot_out["selected_direct_format"]
    reader.config.rows_format = pilot_out["selected_rows_format"]

    # Part B: Localisation Pilot (20 calls on dev_loc_11..20)
    print("\n=== RUNNING LOCALISATION PILOT (20 calls) ===")
    loc_out = _run_localisation_pilot(reader, cfg_path, Path("results/localisation_pilot"))
    print(f"Localisation result: {loc_out['rationale']}")

    # Part C: T01 / T04 / T05 live real-Patram sanity check (6 calls)
    print("\n=== RUNNING LIVE T01 / T04 / T05 DEMO SANITY CHECK (6 calls) ===")
    live_out = _run_t01_t05_live_sanity(
        reader,
        pilot_out["selected_direct_format"],
        pilot_out["selected_rows_format"],
        Path("results/t01_t05_real"),
    )
    for cid, d in live_out.items():
        print(f"  {cid}: B0={d['B0']['status']}({(d['B0']['answer'] or {}).get('amount')}) | B3={d['B3']['status']}({(d['B3']['answer'] or {}).get('amount')}) [{d['B3']['reason_code']}]")

    # Update config/dev.json with Pilot v2 + Localisation Pilot verdicts
    cfg["pilot"]["completed"] = True
    cfg["pilot"]["selected_direct_format"] = pilot_out["selected_direct_format"]
    cfg["pilot"]["selected_rows_format"] = pilot_out["selected_rows_format"]
    cfg["pilot"]["run2_id"] = arch_pilot.run_id
    cfg["b3e"]["enabled"] = loc_out["b3e_enabled"]
    cfg["b3e"]["method"] = loc_out["selected_method"]
    cfg["b3e"]["reason"] = loc_out["rationale"]
    cfg["b3r"]["include_token_features"] = pilot_out["token_logprob_alignment_count"] >= 4
    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

    # Bundle everything for 1-click download back to local workspace
    bundle_zip = Path("return_bundle_m2b.zip")
    with zipfile.ZipFile(bundle_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in [
            Path("config/dev.json"),
            Path("results/pilot_v2/pilot_results.json"),
            Path("results/localisation_pilot/localisation_pilot.json"),
            Path("results/t01_t05_real/t01_t04_t05_live.json"),
            Path("paper_artifacts/experiment_index.jsonl"),
            Path("paper_artifacts/EXPERIMENT_LOG.md"),
        ]:
            if rel.exists():
                zf.write(rel, arcname=str(rel))
        for run_p in sorted(Path("paper_artifacts/runs").glob("*pilot*")):
            for f in run_p.rglob("*"):
                if f.is_file():
                    zf.write(f, arcname=str(f))

    if drive_root is not None:
        shutil.copy2(bundle_zip, drive_root / bundle_zip.name)
        print(f"\nCopied bundle to Google Drive: {drive_root / bundle_zip.name}")
    print(f"Done! Download {bundle_zip} and drop it into Cresults/ locally.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
