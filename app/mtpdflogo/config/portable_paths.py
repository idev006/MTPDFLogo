"""Store folders inside the program or beside a settings file relative to that file.

The whole folder then still works on another drive letter or another computer. Anything
elsewhere keeps its full path.
"""

from __future__ import annotations

import os
from pathlib import Path

from mtpdflogo.config.resources import program_folder


def to_saved(path: str, base: Path) -> str:
    """Return the text to write for ``path`` in a file that lies in ``base``."""
    if not path or not Path(path).is_absolute():
        return path
    base = Path(os.path.abspath(base))
    target = Path(os.path.abspath(path))
    for folder in (base, program_folder()):
        if base.is_relative_to(folder) and target.is_relative_to(folder):
            return Path(os.path.relpath(target, base)).as_posix()
    return path


def from_saved(saved: str, base: Path) -> str:
    """Undo ``to_saved``; full paths, also from earlier versions, stay as they are."""
    if not saved or Path(saved).is_absolute():
        return saved
    return os.path.normpath(Path(os.path.abspath(base)) / saved)
