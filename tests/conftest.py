from __future__ import annotations

from pathlib import Path

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-installer-smoke",
        action="store_true",
        default=False,
        help="run slow clean-machine source zip installer smoke tests",
    )
    parser.addoption(
        "--installer-zip",
        action="store",
        default="dist/MTPDFLogo-installer.zip",
        help="path to source installer zip for smoke tests",
    )
    parser.addoption(
        "--installer-smoke-cache-dir",
        action="store",
        default="",
        help="optional cache folder for extracted installer smoke environments",
    )
    parser.addoption(
        "--force-installer-reinstall",
        action="store_true",
        default=False,
        help="force installer smoke tests to recreate the cached environment",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "installer_smoke: slow tests that install and verify the source zip package",
    )


@pytest.fixture(autouse=True)
def no_unsaved_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """A window closed at the end of a test must not wait for an answer."""
    from mtpdflogo.presentation.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda _self: "discard")
    monkeypatch.setattr(
        MainWindow, "_ask_output_conflict", lambda _self, _conflicts, can_skip: "cancel"
    )


@pytest.fixture(autouse=True)
def isolated_preferences(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """Keep tests away from the user's own settings."""
    from mtpdflogo.config import preferences
    from mtpdflogo.presentation import main_window

    path = tmp_path_factory.mktemp("program") / "settings" / "preferences.toml"
    monkeypatch.setattr(preferences, "preferences_path", lambda: path)
    monkeypatch.setattr(main_window, "preferences_path", lambda: path)
    return path


@pytest.fixture(autouse=True)
def isolated_api_key(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Keep tests away from the real .env, the Windows key and the real service."""
    from mtpdflogo.infrastructure import openrouter_client, secret_store

    def no_network(*_args: object) -> None:
        raise AssertionError("a test tried to reach the real OpenRouter")

    monkeypatch.setattr(openrouter_client._QuickHTTPSHandler, "https_open", no_network)
    saved: dict[str, str] = {}
    monkeypatch.delenv(secret_store.API_KEY_NAME, raising=False)
    monkeypatch.setattr(secret_store, "load_api_key", lambda: saved.get("key", ""))
    monkeypatch.setattr(secret_store, "save_api_key", lambda value: saved.update(key=value))
    monkeypatch.setattr(secret_store, "delete_api_key", lambda: saved.pop("key", None))
    return saved
