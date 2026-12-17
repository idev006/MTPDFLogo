"""User-writable TOML preferences for convenient file selection."""

from __future__ import annotations

import json
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mtpdflogo.config.portable_paths import from_saved, to_saved
from mtpdflogo.config.resources import program_folder

MAX_RECENT_SETTINGS = 10
AI_MODES = ("auto", "on", "off")
STARTUP_MODES = ("last", "default", "none")  # Which settings file to open at startup.


@dataclass(slots=True)
class UserPreferences:
    pdf_folder: Path | None = None
    output_folder: Path | None = None
    settings_folder: Path | None = None
    default_settings_file: Path | None = None
    recent_settings_files: list[Path] = field(default_factory=list)
    open_output_folder_on_finish: bool = False
    startup_settings: str = "last"  # One of STARTUP_MODES.
    ai_mode: str = "off"  # One of AI_MODES.
    ai_model: str = ""
    ai_send_words: bool = False  # Allow sending near words found in documents.
    layout: dict[str, str] = field(default_factory=dict)

    def remember_settings_file(self, path: Path) -> None:
        resolved = path.resolve()
        self.settings_folder = resolved.parent
        self.recent_settings_files = [
            item for item in self.recent_settings_files if item.resolve() != resolved
        ]
        self.recent_settings_files.insert(0, resolved)
        self.recent_settings_files = self.recent_settings_files[:MAX_RECENT_SETTINGS]


def preferences_path() -> Path:
    """Return the file in the program's own ``settings`` folder, which git ignores."""
    return program_folder() / "settings" / "preferences.toml"


def load_preferences(path: Path | None = None) -> UserPreferences:
    path = path or preferences_path()
    if not path.exists():
        return UserPreferences()
    try:
        with path.open("rb") as preferences_file:
            data = tomllib.load(preferences_file)
    except (OSError, tomllib.TOMLDecodeError):
        return UserPreferences()
    paths = data.get("paths", {})
    behavior = data.get("behavior", {})
    recent = data.get("recent", {})
    ai = data.get("ai", {})
    return UserPreferences(
        pdf_folder=_load_path(paths.get("pdf_folder")),
        output_folder=_load_path(paths.get("output_folder")),
        settings_folder=_load_path(paths.get("settings_folder")),
        default_settings_file=_load_path(paths.get("default_settings_file")),
        recent_settings_files=[
            found for value in recent.get("settings_files", []) if (found := _load_path(value))
        ][:MAX_RECENT_SETTINGS],
        open_output_folder_on_finish=bool(
            behavior.get("open_output_folder_on_finish", False)
        ),
        startup_settings=(
            behavior["startup_settings"]
            if behavior.get("startup_settings") in STARTUP_MODES
            else "last"
        ),
        ai_mode=_ai_mode(ai),
        ai_model=str(ai.get("model", "")),
        ai_send_words=ai.get("send_document_words") is True,
        layout={key: value for key, value in data.get("layout", {}).items()
                if key in {"geometry", "canvas", "batch"} and isinstance(value, str)},
    )


def _load_path(saved: Any) -> Path | None:
    return Path(from_saved(str(saved), program_folder())) if saved else None


def _quoted_path(path: Path | None) -> str:
    saved = to_saved(str(path), program_folder()) if path else ""
    return json.dumps(saved, ensure_ascii=False)


def _ai_mode(ai: dict[str, Any]) -> str:
    if ai.get("mode") in AI_MODES:
        return str(ai["mode"])
    return "on" if ai.get("enabled") is True else "off"  # Files from before modes.


def save_preferences(preferences: UserPreferences, path: Path | None = None) -> None:
    path = path or preferences_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    recent_settings_files = ", ".join(
        _quoted_path(path)
        for path in preferences.recent_settings_files[:MAX_RECENT_SETTINGS]
    )
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".tmp", dir=path.parent, delete=False
    ) as temporary:
        temporary_path = Path(temporary.name)
        temporary.write(
            "[paths]\n"
            f"pdf_folder = {_quoted_path(preferences.pdf_folder)}\n"
            f"output_folder = {_quoted_path(preferences.output_folder)}\n"
            f"settings_folder = {_quoted_path(preferences.settings_folder)}\n"
            f"default_settings_file = {_quoted_path(preferences.default_settings_file)}\n"
            "\n[recent]\n"
            f"settings_files = [{recent_settings_files}]\n"
            "\n[behavior]\n"
            "open_output_folder_on_finish = "
            f"{str(preferences.open_output_folder_on_finish).lower()}\n"
            f"startup_settings = {json.dumps(preferences.startup_settings)}\n"
            "\n[ai]\n"
            f"mode = {json.dumps(preferences.ai_mode)}\n"
            f"model = {json.dumps(preferences.ai_model)}\n"
            f"send_document_words = {str(preferences.ai_send_words).lower()}\n"
            "\n[layout]\n"
            + "".join(f"{key} = {json.dumps(value)}\n"
                      for key, value in preferences.layout.items()
                      if key in {"geometry", "canvas", "batch"})
        )
    temporary_path.replace(path)
