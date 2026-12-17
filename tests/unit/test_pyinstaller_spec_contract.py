from __future__ import annotations

from pathlib import Path


def test_pyinstaller_spec_uses_repo_root_and_matching_resource_layout() -> None:
    spec = Path("scripts/mtpdflogo.spec").read_text(encoding="utf-8")

    assert "project_root = Path(SPECPATH).parent\n" in spec
    assert 'resource_root = app_root / "mtpdflogo" / "resources"' in spec
    assert '(str(resource_root / "assets"), "app/assets")' in spec
    assert '(str(resource_root / "config"), "config")' in spec
    assert "COLLECT(" in spec  # The exe must sit beside the user's .env and settings.


def test_portable_package_never_contains_the_users_files() -> None:
    script = Path("build-portable.bat").read_text(encoding="utf-8")

    assert "scripts\\mtpdflogo.spec" in script and "MTPDFLogo-portable.zip" in script
    assert ".env" not in script and "settings" not in script
