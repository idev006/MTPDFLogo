"""Keep a copy of each logo beside its settings file, so the set works after either moves.

In memory ``asset_path`` is always a usable path. The file stores it relative to itself,
plus ``asset_source``: where the user first picked the picture, tried when the copy is gone.
"""

from __future__ import annotations

import json
import tempfile
from itertools import count
from pathlib import Path
from typing import Any

_FOLDER_SUFFIX = "_files"


def logo_folder(preset: Path) -> Path:
    return preset.with_name(f"{preset.stem}{_FOLDER_SUFFIX}")


def is_logo_folder(folder: Path) -> bool:
    """True for the logo folder of a settings file that still lies beside it."""
    name = folder.name
    return name.endswith(_FOLDER_SUFFIX) and folder.with_name(
        f"{name.removesuffix(_FOLDER_SUFFIX)}.toml"
    ).is_file()


def store_logo(preset: Path, logo: str) -> str:
    """Copy the picture into the folder of this settings file and return the copy's path.

    The picked file is never changed, and neither is a different picture of the same name.
    A logo that cannot be found keeps its path.
    """
    source = Path(logo)
    if not logo or not source.is_file():
        return logo
    folder = logo_folder(preset).resolve()
    if source.resolve().parent == folder:
        return logo
    data = source.read_bytes()
    folder.mkdir(parents=True, exist_ok=True)
    for number in count(1):
        suffix = f" ({number})" if number > 1 else ""
        target = folder / f"{source.stem}{suffix}{source.suffix}"
        if not target.exists():
            break
        if target.read_bytes() == data:
            return str(target)
    with tempfile.NamedTemporaryFile(suffix=".tmp", dir=folder, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        temporary.write(data)
    temporary_path.replace(target)
    return str(target)


def logo_lines(preset: Path, item: dict[str, Any]) -> list[str]:
    saved = str(item.get("asset_path") or "")
    if saved and Path(saved).is_absolute():
        try:
            saved = Path(saved).resolve().relative_to(preset.resolve().parent).as_posix()
        except ValueError:
            pass  # Not beside the settings file, so only the full path finds it.
    lines = [f"asset_path = {json.dumps(saved, ensure_ascii=False)}"]
    if source := str(item.get("asset_source") or ""):
        lines.append(f"asset_source = {json.dumps(source, ensure_ascii=False)}")
    return lines


def load_logo(preset: Path, raw: dict[str, Any]) -> dict[str, str]:
    """Return the logo entries of one layer; files from older versions hold a full path."""
    saved = str(raw.get("asset_path", ""))
    source = str(raw.get("asset_source", ""))
    found = saved
    if saved and not Path(saved).is_absolute():
        found = str(preset.resolve().parent / saved)
    if source and not Path(found).is_file() and Path(source).is_file():
        found = source
    return {"asset_path": found, **({"asset_source": source} if source else {})}
