"""Keep the OpenRouter API key in the ``.env`` file next to the program.

``.env`` is ignored by git and is not copied into the installer.
The Windows variable of the same name is never read: other programs may keep another key there.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from mtpdflogo.config.resources import runtime_root

API_KEY_NAME = "OPENROUTER_API_KEY"
_KEY_LINE = re.compile(rf"\s*(?:export\s+)?{API_KEY_NAME}\s*=(.*)")


def env_path() -> Path:
    # A packaged exe unpacks its resources to a temporary folder, so use the exe's folder.
    root = Path(sys.executable).parent if getattr(sys, "frozen", False) else runtime_root()
    return root / ".env"


def load_api_key(path: Path | None = None) -> str:
    """Return the key from .env, or "" when the file has none."""
    for line in _lines(path or env_path()):
        match = _KEY_LINE.match(line)
        if match and (value := match[1].strip().strip("\"'").strip()):
            return value
    return ""


def save_api_key(value: str, path: Path | None = None) -> None:
    _write(path or env_path(), value)


def delete_api_key(path: Path | None = None) -> None:
    _write(path or env_path(), "")


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []


def _write(path: Path, value: str) -> None:
    """Replace only the key's line and keep everything else in the file."""
    lines = [line for line in _lines(path) if not _KEY_LINE.match(line)]
    if value:
        lines.append(f"{API_KEY_NAME}={value}")
    elif not path.exists():
        return
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    temporary.replace(path)
