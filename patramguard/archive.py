"""Immutable research-paper archiving and telemetry helper (enforces AGENTS.md)."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

Stage = Literal[
    "smoke",
    "test",
    "pilot",
    "localisation_pilot",
    "splits",
    "fit",
    "threshold",
    "select",
    "benchmark",
    "audit",
    "ablation",
    "repro",
]
ReaderKind = Literal["patram", "fixture"]
RunStatus = Literal["complete", "partial", "failed", "unavailable"]
ScientificStatus = Literal["dev", "frozen_primary", "frozen_repro", "exploratory_post_hoc"]

_SECRET_PATTERNS = [
    re.compile(r"hf_[A-Za-z0-9]{12,}"),
    re.compile(r"(HF_TOKEN\s*[=:]\s*)([^\s\"']+)", re.IGNORECASE),
    re.compile(r"(Bearer\s+)([A-Za-z0-9._-]{12,})", re.IGNORECASE),
]


def scrub_secrets(text: str) -> str:
    """Remove tokens or secret values before writing logs or artifacts."""
    cleaned = text
    hf_tok = os.environ.get("HF_TOKEN")
    if hf_tok and len(hf_tok) >= 6:
        cleaned = cleaned.replace(hf_tok, "[REDACTED_HF_TOKEN]")
    for pat in _SECRET_PATTERNS:
        if pat.groups == 2:
            cleaned = pat.sub(r"\1[REDACTED]", cleaned)
        else:
            cleaned = pat.sub("[REDACTED_HF_TOKEN]", cleaned)
    return cleaned


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(obj: Any) -> str:
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return sha256_bytes(encoded)


def _pkg_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _git_info(repo_root: Path) -> tuple[str | None, bool, str]:
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo_root, stderr=subprocess.DEVNULL, text=True
        ).strip()
    except Exception:
        commit = None
    try:
        status = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=repo_root, stderr=subprocess.DEVNULL, text=True
        )
        dirty = bool(status.strip())
    except Exception:
        dirty = False
    diff_text = ""
    if dirty:
        try:
            diff_text = subprocess.check_output(
                ["git", "diff"], cwd=repo_root, stderr=subprocess.DEVNULL, text=True
            )
        except Exception:
            diff_text = ""
    return commit, dirty, diff_text


def collect_hardware_telemetry(inspect_torch: bool = False) -> dict[str, Any]:
    """Collect hardware and package telemetry without forcing torch import on CPU."""
    runtime_host = "colab" if ("COLAB_GPU" in os.environ or Path("/content").exists()) else "local"
    info: dict[str, Any] = {
        "runtime_host": runtime_host,
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "gpu_name": "CPU",
        "compute_capability": None,
        "vram_total_gb": None,
        "peak_vram_allocated_gb": None,
        "peak_vram_reserved_gb": None,
        "cuda_version": None,
        "driver_version": None,
        "packages": {
            "torch": _pkg_version("torch"),
            "torchvision": _pkg_version("torchvision"),
            "transformers": _pkg_version("transformers"),
            "pillow": _pkg_version("pillow"),
            "scipy": _pkg_version("scipy"),
            "scikit-learn": _pkg_version("scikit-learn"),
            "pydantic": _pkg_version("pydantic"),
            "numpy": _pkg_version("numpy"),
            "pandas": _pkg_version("pandas"),
            "matplotlib": _pkg_version("matplotlib"),
            "streamlit": _pkg_version("streamlit"),
        },
    }
    if inspect_torch or "torch" in sys.modules:
        try:
            import torch  # type: ignore

            info["cuda_version"] = torch.version.cuda
            if torch.cuda.is_available():
                props = torch.cuda.get_device_properties(0)
                info["gpu_name"] = props.name
                info["compute_capability"] = f"{props.major}.{props.minor}"
                info["vram_total_gb"] = round(props.total_memory / (1024**3), 3)
                info["peak_vram_allocated_gb"] = round(
                    torch.cuda.max_memory_allocated(0) / (1024**3), 4
                )
                info["peak_vram_reserved_gb"] = round(
                    torch.cuda.max_memory_reserved(0) / (1024**3), 4
                )
        except Exception:
            pass
    try:
        smi = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if smi:
            parts = [p.strip() for p in smi.splitlines()[0].split(",")]
            if info["gpu_name"] == "CPU" and parts:
                info["gpu_name"] = parts[0]
            if len(parts) > 1:
                info["driver_version"] = parts[1]
    except Exception:
        pass
    return info


def save_dual_figure(
    fig: Any,
    base_path: Path,
    csv_rows: list[dict[str, Any]] | None = None,
    dpi: int = 300,
) -> dict[str, str]:
    """Save a Matplotlib figure as 300-DPI PNG + vector PDF + optional backing CSV."""
    base_path.parent.mkdir(parents=True, exist_ok=True)
    png_path = base_path.with_suffix(".png")
    pdf_path = base_path.with_suffix(".pdf")
    fig.savefig(png_path, dpi=dpi, bbox_inches="tight")
    fig.savefig(pdf_path, bbox_inches="tight")
    saved = {"png": str(png_path), "pdf": str(pdf_path)}
    if csv_rows is not None:
        import csv

        csv_path = base_path.with_suffix(".csv")
        if csv_rows:
            fieldnames = list(csv_rows[0].keys())
            with csv_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(csv_rows)
        else:
            csv_path.write_text("", encoding="utf-8")
        saved["csv"] = str(csv_path)
    return saved


@dataclass
class RunArchiver:
    """Manages an immutable archived run directory under paper_artifacts/runs/."""

    stage: Stage
    tag: str
    reader: ReaderKind
    scientific_status: ScientificStatus = "dev"
    repo_root: Path = field(default_factory=lambda: Path.cwd())
    command: str = ""
    seed: int = 24122026
    drive_mirror: Path | None = None

    run_id: str = field(init=False)
    run_dir: Path = field(init=False)
    artifacts_dir: Path = field(init=False)
    local_trace_dir: Path = field(init=False)
    started_at_utc: str = field(init=False)
    _t0: float = field(init=False)

    def __post_init__(self) -> None:
        self.repo_root = Path(self.repo_root).resolve()
        if self.drive_mirror is None:
            env_mirror = os.environ.get("PATRAMGUARD_DRIVE_MIRROR")
            if env_mirror:
                self.drive_mirror = Path(env_mirror)
        now = datetime.now(timezone.utc)
        self.started_at_utc = now.isoformat()
        self._t0 = time.perf_counter()
        safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", self.tag).strip("_") or "run"
        base_id = f"{now.strftime('%Y%m%d_%H%M%S')}_{self.stage}_{safe_tag}"
        runs_root = self.repo_root / "paper_artifacts" / "runs"
        runs_root.mkdir(parents=True, exist_ok=True)
        # Never overwrite an existing run directory
        candidate = base_id
        suffix = 1
        while (runs_root / candidate).exists():
            candidate = f"{base_id}_{suffix:02d}"
            suffix += 1
        self.run_id = candidate
        self.run_dir = runs_root / self.run_id
        self.artifacts_dir = self.run_dir / "artifacts"
        self.artifacts_dir.mkdir(parents=True, exist_ok=False)
        self.local_trace_dir = self.repo_root / "local_traces" / self.run_id
        self.local_trace_dir.mkdir(parents=True, exist_ok=True)
        if not self.command:
            self.command = " ".join(sys.argv)
        (self.run_dir / "command.txt").write_text(
            scrub_secrets(self.command) + "\n", encoding="utf-8"
        )

    def write_artifact_json(self, rel_name: str, payload: Any) -> Path:
        path = self.artifacts_dir / rel_name
        path.parent.mkdir(parents=True, exist_ok=True)
        text = scrub_secrets(json.dumps(payload, indent=2, sort_keys=True, default=str))
        path.write_text(text + "\n", encoding="utf-8")
        return path

    def copy_into_artifacts(self, src: Path, rel_name: str | None = None) -> Path:
        dest = self.artifacts_dir / (rel_name or src.name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return dest

    def append_local_trace(self, filename: str, record: dict[str, Any]) -> Path:
        """Append incremental JSONL trace (and mirror to Drive if configured)."""
        path = self.local_trace_dir / filename
        line = scrub_secrets(json.dumps(record, default=str)) + "\n"
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
        if self.drive_mirror is not None:
            mirror_path = self.drive_mirror / "local_traces" / self.run_id / filename
            mirror_path.parent.mkdir(parents=True, exist_ok=True)
            with mirror_path.open("a", encoding="utf-8") as f:
                f.write(line)
        return path

    def finalize(
        self,
        *,
        exit_code: int = 0,
        run_status: RunStatus = "complete",
        metrics: dict[str, Any] | None = None,
        console_log: str = "",
        config_info: dict[str, Any] | None = None,
        model_info: dict[str, Any] | None = None,
        cost_latency: dict[str, Any] | None = None,
        policies: dict[str, Any] | None = None,
        note: str = "",
        log_milestone: bool = False,
        inspect_torch: bool = False,
    ) -> dict[str, Any]:
        finished_at_utc = datetime.now(timezone.utc).isoformat()
        duration_sec = round(time.perf_counter() - self._t0, 4)

        commit, dirty, diff_text = _git_info(self.repo_root)
        if dirty and diff_text:
            (self.run_dir / "git_diff.patch").write_text(
                scrub_secrets(diff_text), encoding="utf-8"
            )
        (self.run_dir / "console.log").write_text(
            scrub_secrets(console_log), encoding="utf-8"
        )
        if metrics is not None:
            (self.run_dir / "metrics.json").write_text(
                scrub_secrets(json.dumps(metrics, indent=2, sort_keys=True, default=str)) + "\n",
                encoding="utf-8",
            )

        output_manifest: list[dict[str, Any]] = []
        for p in sorted(self.run_dir.rglob("*")):
            if p.is_file() and p.name != "run_meta.json":
                output_manifest.append(
                    {
                        "path": str(p.relative_to(self.run_dir)),
                        "bytes": p.stat().st_size,
                        "sha256": sha256_file(p),
                    }
                )

        meta: dict[str, Any] = {
            "run_id": self.run_id,
            "started_at_utc": self.started_at_utc,
            "finished_at_utc": finished_at_utc,
            "duration_sec": duration_sec,
            "exit_code": exit_code,
            "stage": self.stage,
            "reader": self.reader,
            "run_status": run_status,
            "scientific_status": self.scientific_status,
            "code_provenance": {
                "command": scrub_secrets(self.command),
                "git_commit": commit,
                "git_dirty": dirty,
                "seed": self.seed,
                "config": config_info or {},
                "policies": policies or {},
            },
            "model_data_provenance": model_info or {},
            "hardware": collect_hardware_telemetry(inspect_torch=inspect_torch),
            "cost_latency": cost_latency or {},
            "output_manifest": output_manifest,
            "note": scrub_secrets(note),
        }

        meta_path = self.run_dir / "run_meta.json"
        meta_path.write_text(
            scrub_secrets(json.dumps(meta, indent=2, sort_keys=True, default=str)) + "\n",
            encoding="utf-8",
        )

        # Append compact index record
        index_path = self.repo_root / "paper_artifacts" / "experiment_index.jsonl"
        index_path.parent.mkdir(parents=True, exist_ok=True)
        index_entry = {
            "run_id": self.run_id,
            "started_at_utc": self.started_at_utc,
            "stage": self.stage,
            "reader": self.reader,
            "run_status": run_status,
            "scientific_status": self.scientific_status,
            "exit_code": exit_code,
            "duration_sec": duration_sec,
            "gpu_name": meta["hardware"]["gpu_name"],
            "git_commit": commit,
            "git_dirty": dirty,
            "note": scrub_secrets(note),
            "path": str(self.run_dir.relative_to(self.repo_root)),
        }
        with index_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(index_entry, sort_keys=True) + "\n")

        if log_milestone:
            self._append_experiment_log(meta)

        if self.drive_mirror is not None:
            self._sync_to_drive()

        return meta

    def _append_experiment_log(self, meta: dict[str, Any]) -> None:
        log_path = self.repo_root / "paper_artifacts" / "EXPERIMENT_LOG.md"
        if not log_path.exists():
            log_path.write_text(
                "# PatramGuard Experiment Log\n\n"
                "Chronological record of every archived milestone, pilot, ablation, benchmark, "
                "and policy decision.\n\n",
                encoding="utf-8",
            )
        entry = (
            f"## {self.run_id}\n"
            f"- **Timestamp (UTC):** {meta['started_at_utc']} → {meta['finished_at_utc']} "
            f"({meta['duration_sec']}s)\n"
            f"- **Stage / Reader / Status:** `{meta['stage']}` / `{meta['reader']}` / "
            f"`{meta['run_status']}` (`{meta['scientific_status']}`)\n"
            f"- **Hardware:** {meta['hardware']['gpu_name']} ({meta['hardware']['runtime_host']})\n"
            f"- **Command:** `{meta['code_provenance']['command']}`\n"
            f"- **Note:** {meta['note'] or '—'}\n\n"
        )
        with log_path.open("a", encoding="utf-8") as f:
            f.write(entry)

    def _sync_to_drive(self) -> None:
        if self.drive_mirror is None:
            return
        dest = self.drive_mirror / "paper_artifacts" / "runs" / self.run_id
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self.run_dir, dest, dirs_exist_ok=True)
        for name in ("experiment_index.jsonl", "EXPERIMENT_LOG.md"):
            src = self.repo_root / "paper_artifacts" / name
            if src.exists():
                m_dst = self.drive_mirror / "paper_artifacts" / name
                m_dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, m_dst)
