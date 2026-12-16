"""A saved set keeps its logos wherever the pictures came from."""

import shutil
import tomllib
from pathlib import Path

import pytest
from mtpdflogo.application.batch import discover_supported_files
from mtpdflogo.application.export_policy import settings_fingerprint
from mtpdflogo.domain.models import OverlayType
from mtpdflogo.presentation.main_window import MainWindow
from PIL import Image
from PySide6.QtWidgets import QFileDialog, QMessageBox


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch) -> MainWindow:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *args, **kwargs: None)
    created = MainWindow()
    qtbot.addWidget(created)
    return created


def _picture(path: Path, color: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (20, 10), color).save(path)
    return path


@pytest.mark.parametrize("with_rules", [False, True])
def test_set_works_after_it_moves_and_the_picked_picture_is_gone(
    window: MainWindow, tmp_path: Path, with_rules: bool
) -> None:
    if with_rules:
        window._add_rule_group()
    picked = _picture(tmp_path / "usb" / "ตรา.png", "red")
    original = picked.read_bytes()
    window._append_overlay(OverlayType.IMAGE, str(picked))
    target = tmp_path / "sets" / "งาน.toml"
    assert window._save_overlay_settings_to_file(target)
    assert not window.isWindowModified()
    assert picked.read_bytes() == original
    assert 'asset_path = "งาน_files/ตรา.png"' in target.read_text(encoding="utf-8")
    tomllib.loads(target.read_text(encoding="utf-8"))

    shutil.rmtree(picked.parent)
    shutil.move(tmp_path / "sets", tmp_path / "other computer")
    assert window._load_overlay_settings_file(tmp_path / "other computer" / "งาน.toml")
    logo = Path(window._overlays[0]["asset_path"])
    assert logo.parent == tmp_path / "other computer" / "งาน_files"
    assert logo.read_bytes() == original
    # Saving again, and saving under another name, keeps every set complete on its own.
    assert window._save_overlay_settings()
    assert [item.name for item in logo.parent.iterdir()] == ["ตรา.png"]
    assert window._save_overlay_settings_to_file(tmp_path / "copy.toml")
    assert (tmp_path / "copy_files" / "ตรา.png").read_bytes() == original


def test_two_pictures_with_one_name_are_both_kept(window: MainWindow, tmp_path: Path) -> None:
    for folder, color in (("a", "red"), ("b", "blue"), ("c", "red")):
        window._append_overlay(
            OverlayType.IMAGE, str(_picture(tmp_path / folder / "logo.png", color))
        )
    assert window._save_overlay_settings_to_file(tmp_path / "set.toml")
    names = [Path(item["asset_path"]).name for item in window._overlays]
    assert sorted(names) == ["logo (2).png", "logo.png", "logo.png"]
    for item, color in zip(window._overlays, ("red", "blue", "red"), strict=True):
        with Image.open(item["asset_path"]) as image:
            assert image.getpixel((0, 0))[2] == (255 if color == "blue" else 0)


def test_picked_picture_is_used_again_when_the_copy_is_gone(
    window: MainWindow, tmp_path: Path
) -> None:
    picked = _picture(tmp_path / "pictures" / "logo.png", "red")
    window._append_overlay(OverlayType.IMAGE, str(picked))
    target = tmp_path / "set.toml"
    window._save_overlay_settings_to_file(target)
    shutil.rmtree(tmp_path / "set_files")
    assert window._load_overlay_settings_file(target)
    assert Path(window._overlays[0]["asset_path"]) == picked
    assert window._save_overlay_settings()
    assert (tmp_path / "set_files" / "logo.png").is_file()


def test_older_file_opens_and_missing_logo_does_not_block_saving(
    window: MainWindow, tmp_path: Path
) -> None:
    picked = _picture(tmp_path / "pictures" / "logo.png", "red")
    old = tmp_path / "old.toml"
    old.write_text(
        'schema_version = 4\n[[overlays]]\ntype = "image"\n'
        f"asset_path = '{picked}'\n", encoding="utf-8",
    )
    assert window._load_overlay_settings_file(old)
    assert window._overlays[0]["asset_path"] == str(picked)
    picked.unlink()
    window.logo_size.setValue(30)
    assert window._save_overlay_settings()
    assert window._overlays[0]["asset_path"] == str(picked)


def test_default_is_a_copy_and_choosing_another_logo_replaces_the_first(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    first = _picture(tmp_path / "p" / "first.png", "red")
    second = _picture(tmp_path / "p" / "second.png", "blue")
    window._append_overlay(OverlayType.IMAGE, str(first))
    window._save_overlay_settings_to_file(tmp_path / "set.toml")
    before = settings_fingerprint(window._to_specs(), None)
    window._save_overlay_settings_to_file(tmp_path / "default.toml", as_current=False)
    assert Path(window._overlays[0]["asset_path"]).parent.name == "set_files"
    assert (tmp_path / "default_files" / "first.png").is_file()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(first), ""))
    window._choose_logo()
    # The same picture from another place does not make finished files run again.
    assert settings_fingerprint(window._to_specs(), None) == before
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(second), ""))
    window._choose_logo()
    assert settings_fingerprint(window._to_specs(), None) != before
    assert window._save_overlay_settings()
    assert window._overlays[0]["asset_source"] == str(second)
    assert window.logo_value.text() == "second.png"


def test_stored_logos_are_not_loaded_as_documents(window: MainWindow, tmp_path: Path) -> None:
    folder = tmp_path / "documents"
    photo = _picture(folder / "photo.png", "white")
    other = _picture(folder / "holiday_files" / "beach.png", "white")
    window._append_overlay(
        OverlayType.IMAGE, str(_picture(tmp_path / "pictures" / "logo.png", "red"))
    )
    window._save_overlay_settings_to_file(folder / "set.toml")
    assert (folder / "set_files" / "logo.png").is_file()
    assert discover_supported_files(folder) == sorted([other, photo])
