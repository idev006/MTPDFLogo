from pathlib import Path

import pytest
from mtpdflogo.config import portable_paths
from mtpdflogo.config import preferences as preferences_module
from mtpdflogo.config.job_options import job_lines, load_job

# conftest replaces the module's function; this is the real one.
from mtpdflogo.config.preferences import (
    UserPreferences,
    load_preferences,
    preferences_path,
    save_preferences,
)


def test_file_is_in_the_program_folder_but_not_in_git_or_the_installer() -> None:
    root = Path(__file__).resolve().parents[2]
    assert preferences_path() == root / "settings" / "preferences.toml"
    assert "/settings/" in (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "DIR%settings" not in (root / "build.bat").read_text(encoding="utf-8")


def test_paths_follow_the_program_when_its_folder_moves(tmp_path: Path, monkeypatch) -> None:
    first, second, elsewhere = tmp_path / "first", tmp_path / "ที่ใหม่", tmp_path / "elsewhere"
    monkeypatch.setattr(preferences_module, "program_folder", lambda: first)
    monkeypatch.setattr(portable_paths, "program_folder", lambda: first)
    path = first / "settings" / "preferences.toml"
    save_preferences(
        UserPreferences(
            pdf_folder=elsewhere,
            output_folder=first / "ผลลัพธ์",
            recent_settings_files=[first / "settings" / "a.toml", elsewhere / "b.toml"],
        ),
        path,
    )
    assert "first" not in path.read_text(encoding="utf-8")
    first.rename(second)
    monkeypatch.setattr(preferences_module, "program_folder", lambda: second)
    moved = load_preferences(second / "settings" / "preferences.toml")
    assert moved.pdf_folder == elsewhere and moved.output_folder == second / "ผลลัพธ์"
    assert moved.recent_settings_files == [second / "settings" / "a.toml", elsewhere / "b.toml"]


def test_job_folders_follow_the_settings_file(tmp_path: Path, monkeypatch) -> None:
    program = tmp_path / "program"
    monkeypatch.setattr(portable_paths, "program_folder", lambda: program)
    preset = program / "settings" / "job.toml"
    preset.parent.mkdir(parents=True)
    job = {
        "input_folder": str(program / "เข้า"),
        "output_folder": str(tmp_path / "elsewhere"),
        "recursive": True,
        "max_depth": 3,
        "preserve_structure": True,
    }
    preset.write_text("\n".join(job_lines(preset, job)), encoding="utf-8")
    assert 'input_folder = "../เข้า"' in preset.read_text(encoding="utf-8")
    assert load_job(preset) == job
    moved = tmp_path / "moved"
    program.rename(moved)
    loaded = load_job(moved / "settings" / "job.toml")
    assert loaded["input_folder"] == str(moved / "เข้า")
    assert loaded["output_folder"] == str(tmp_path / "elsewhere")


def test_preferences_round_trip_as_toml(tmp_path: Path) -> None:
    path = tmp_path / "preferences.toml"
    original = UserPreferences(
        pdf_folder=tmp_path / "pdfs",
        output_folder=tmp_path / "outputs",
        settings_folder=tmp_path / "settings",
        default_settings_file=tmp_path / "settings" / "default.toml",
        recent_settings_files=[
            tmp_path / "settings" / "one.toml",
            tmp_path / "settings" / "two.toml",
        ],
        open_output_folder_on_finish=True,
    )

    save_preferences(original, path)
    loaded = load_preferences(path)

    assert loaded.pdf_folder == original.pdf_folder
    assert loaded.output_folder == original.output_folder
    assert loaded.settings_folder == original.settings_folder
    assert loaded.default_settings_file == original.default_settings_file
    assert loaded.recent_settings_files == original.recent_settings_files
    assert loaded.open_output_folder_on_finish == original.open_output_folder_on_finish


def test_preferences_default_open_output_folder_is_off() -> None:
    assert UserPreferences().open_output_folder_on_finish is False


def test_remember_settings_file_keeps_recent_unique_and_limited(tmp_path: Path) -> None:
    preferences = UserPreferences()
    files = [tmp_path / f"preset-{index}.toml" for index in range(12)]

    for path in files:
        preferences.remember_settings_file(path)
    preferences.remember_settings_file(files[3])

    assert preferences.settings_folder == files[3].resolve().parent
    assert preferences.recent_settings_files[0] == files[3].resolve()
    assert len(preferences.recent_settings_files) == 10
    assert len(set(preferences.recent_settings_files)) == 10


def test_ai_preferences_default_off_and_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "preferences.toml"
    assert (UserPreferences().ai_mode, UserPreferences().ai_model) == ("off", "")
    save_preferences(UserPreferences(ai_mode="auto", ai_model='maker/"x"'), path)
    loaded = load_preferences(path)
    assert (loaded.ai_mode, loaded.ai_model) == ("auto", 'maker/"x"')


@pytest.mark.parametrize(
    ("content", "mode"),
    [("enabled = true", "on"), ("enabled = false", "off"), ('mode = "strange"', "off")],
)
def test_old_or_unknown_ai_settings(tmp_path, content: str, mode: str) -> None:
    path = tmp_path / "preferences.toml"
    path.write_text(f"[ai]\n{content}\n", encoding="utf-8")
    assert load_preferences(path).ai_mode == mode
