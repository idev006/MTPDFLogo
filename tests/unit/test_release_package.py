from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_windows_source_installer_entrypoints_exist() -> None:
    expected_files = [
        "install.bat",
        "install.ps1",
        "start.bat",
        "start-debug.bat",
        "build.bat",
        "README_DISTRIBUTION_TH.md",
        "pyproject.toml",
        "constraints.txt",
    ]

    missing = [name for name in expected_files if not (PROJECT_ROOT / name).is_file()]

    assert missing == []


def test_installer_checks_what_it_downloads_and_ships_complete() -> None:
    raw = (PROJECT_ROOT / "install.ps1").read_bytes()
    script = raw.decode("utf-8-sig")

    assert raw.startswith(b"\xef\xbb\xbf")  # Windows PowerShell misreads Thai without it.
    assert "packageSha256" in script and "Get-FileHash" in script
    assert "install.ps1" in (PROJECT_ROOT / "install.bat").read_text(encoding="utf-8")
    build_script = (PROJECT_ROOT / "build.bat").read_text(encoding="utf-8")
    assert "install.ps1" in build_script and "constraints.txt" in build_script
    assert "constraints.txt" in script
    assert "pymanager.exe install" in script and "Test-Python 'py.exe'" in script


def test_build_package_includes_debug_start_script() -> None:
    build_script = (PROJECT_ROOT / "build.bat").read_text(encoding="utf-8")

    assert "start-debug.bat" in build_script
    assert 'constraints.txt" -e' in build_script
    assert "make_archive" in build_script  # Entry names need forward slashes.
    assert ".[dev]" in build_script


def test_runtime_package_data_contract_keeps_fonts_and_config() -> None:
    pyproject = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert "resources/config/*.toml" in pyproject
    assert "resources/assets/fonts/**/*.ttf" in pyproject
    assert "resources/assets/fonts/**/*.txt" in pyproject
