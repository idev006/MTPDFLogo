import os
import subprocess
import sys
from pathlib import Path

import pytest
from mtpdflogo.infrastructure import secret_store

# conftest replaces the module's functions; these are the real ones.
from mtpdflogo.infrastructure.secret_store import delete_api_key, load_api_key, save_api_key


def test_key_is_saved_and_deleted_without_touching_other_lines(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    delete_api_key(path)
    assert not path.exists()
    path.write_text("# หมายเหตุ\nOTHER=1\nOPENROUTER_API_KEY=old\n", encoding="utf-8")
    save_api_key("new", path)
    assert load_api_key(path) == "new"
    assert path.read_text(encoding="utf-8") == "# หมายเหตุ\nOTHER=1\nOPENROUTER_API_KEY=new\n"
    delete_api_key(path)
    assert load_api_key(path) == ""
    assert path.read_text(encoding="utf-8") == "# หมายเหตุ\nOTHER=1\n"


@pytest.mark.parametrize(
    "line",
    ["OPENROUTER_API_KEY=abc", 'OPENROUTER_API_KEY = "abc" ', "export OPENROUTER_API_KEY='abc'"],
)
def test_common_env_styles_and_notepad_bom(tmp_path: Path, line: str) -> None:
    path = tmp_path / ".env"
    path.write_text(f"{line}\r\n", encoding="utf-8-sig")
    assert load_api_key(path) == "abc"


def test_windows_variable_is_never_used(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(secret_store.API_KEY_NAME, "key-of-another-program")
    path = tmp_path / ".env"
    assert load_api_key(path) == ""
    path.write_text("OPENROUTER_API_KEY=\n", encoding="utf-8")
    assert load_api_key(path) == ""
    path.write_text("OPENROUTER_API_KEY=own-key\n", encoding="utf-8")
    assert load_api_key(path) == "own-key"


def test_env_file_does_not_depend_on_the_current_folder(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    (tmp_path / ".env").write_text("OPENROUTER_API_KEY=wrong\n", encoding="utf-8")
    code = "from mtpdflogo.infrastructure import secret_store; print(secret_store.env_path())"
    # Coverage would follow the child into its folder, where it cannot find our settings.
    inherited = {name: value for name, value in os.environ.items() if "COV" not in name}
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=inherited | {"PYTHONPATH": str(root / "app"), "PYTHONUTF8": "1"},
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=60,
    )
    assert Path(result.stdout.strip()) == root / ".env"


def test_env_file_is_next_to_the_program_and_ignored_by_git() -> None:
    root = Path(__file__).resolve().parents[2]
    assert secret_store.env_path() == root / ".env"
    ignored = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert {".env", ".env.*", "!.env.example"} <= set(ignored)
    assert load_api_key(root / ".env.example") == ""
    assert ".env" not in (root / "build.bat").read_text(encoding="utf-8")
