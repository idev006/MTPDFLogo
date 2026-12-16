from __future__ import annotations

import os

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


@pytest.fixture(autouse=True)
def isolated_api_key(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Keep tests away from the real .env and environment key."""
    from mtpdflogo.infrastructure import secret_store

    saved: dict[str, str] = {}
    monkeypatch.delenv(secret_store.API_KEY_NAME, raising=False)
    monkeypatch.setattr(
        secret_store,
        "load_api_key",
        lambda: saved.get("key") or os.environ.get(secret_store.API_KEY_NAME, ""),
    )
    monkeypatch.setattr(secret_store, "save_api_key", lambda value: saved.update(key=value))
    monkeypatch.setattr(secret_store, "delete_api_key", lambda: saved.pop("key", None))
    return saved
