"""Folders and folder options stored with a settings file, so one file holds a whole job."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

from mtpdflogo.config.portable_paths import from_saved, to_saved

MAX_DEPTH = 50


def job_lines(preset: Path, job: dict[str, Any] | None) -> list[str]:
    """TOML lines for the optional ``[job]`` table; older versions ignore the table."""
    if job is None:
        return []
    folders = {
        name: json.dumps(to_saved(job[name], preset.parent), ensure_ascii=False)
        for name in ("input_folder", "output_folder")
    }
    return [
        "[job]",
        f"input_folder = {folders['input_folder']}",
        f"output_folder = {folders['output_folder']}",
        f"recursive = {str(bool(job['recursive'])).lower()}",
        f"max_depth = {int(job['max_depth'])}",
        f"preserve_structure = {str(bool(job['preserve_structure'])).lower()}",
        "",
    ]


def load_job(path: Path) -> dict[str, Any] | None:
    """Return the saved job, or None for files written before jobs were stored."""
    with path.open("rb") as preset_file:
        raw = tomllib.load(preset_file).get("job")
    if not isinstance(raw, dict):
        return None
    depth = raw.get("max_depth", 10)
    return {
        "input_folder": from_saved(str(raw.get("input_folder", "")).strip(), path.parent),
        "output_folder": from_saved(str(raw.get("output_folder", "")).strip(), path.parent),
        "recursive": raw.get("recursive", True) is not False,
        "max_depth": max(0, min(MAX_DEPTH, depth)) if isinstance(depth, int) else 10,
        "preserve_structure": raw.get("preserve_structure", True) is not False,
    }
