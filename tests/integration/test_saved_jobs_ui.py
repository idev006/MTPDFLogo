"""Reopening saved work: whole jobs, current file, unsaved changes, startup and drops."""

from pathlib import Path

import fitz
import pytest
from mtpdflogo.config import overlay_preset
from mtpdflogo.config.preferences import load_preferences
from mtpdflogo.domain.models import OverlayType
from mtpdflogo.presentation.main_window import MainWindow
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox


@pytest.fixture
def make_window(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *args, **kwargs: None)

    def make() -> MainWindow:
        window = MainWindow()
        qtbot.addWidget(window)
        return window

    return make


def _folder(path: Path, names: tuple[str, ...]) -> Path:
    path.mkdir(parents=True)
    for name in names:
        with fitz.open() as document:
            document.new_page()
            document.save(path / name)
    return path


def _job(window: MainWindow, source: Path, output: Path, text: str, target: Path) -> Path:
    """Set up and save one complete job through the window."""
    output.mkdir(exist_ok=True)
    window.batch_output_folder.setText(str(output))
    window.batch_input_folder.setText(str(source))
    window._load_input_folder_files()
    window._append_overlay(OverlayType.TEXT)
    window.text_input.setText(text)
    assert window._save_overlay_settings_to_file(target)
    return target


def _queue_names(window: MainWindow) -> list[str]:
    return [source.name for source in window._queue_sources()]


@pytest.mark.parametrize("with_rules", [False, True])
def test_reopened_program_is_ready_to_start(make_window, tmp_path, with_rules: bool) -> None:
    first = make_window()
    if with_rules:
        first._add_rule_group()
        first.rule_keyword.setText("x")
        first._rule_controls_changed()
    first.recursive_input.setChecked(False)
    first.preserve_structure.setChecked(False)
    _job(first, _folder(tmp_path / "in", ("a.pdf", "b.pdf")), tmp_path / "out", "DRAFT",
         tmp_path / "งานประจำวัน.toml")
    first.close()

    second = make_window()
    second.open_startup_settings()
    assert _queue_names(second) == ["a.pdf", "b.pdf"]
    assert second.batch_output_folder.text() == str(tmp_path / "out")
    assert not second.recursive_input.isChecked() and not second.preserve_structure.isChecked()
    assert second.start_batch_action.isEnabled()
    assert second.windowTitle() == "งานประจำวัน[*] — MTPDFLogo"
    assert not second.isWindowModified()


def test_switching_jobs_never_keeps_the_previous_files(make_window, tmp_path) -> None:
    window = make_window()
    one = _job(window, _folder(tmp_path / "in1", ("one.pdf",)), tmp_path / "out1", "1",
               tmp_path / "one.toml")
    _job(window, _folder(tmp_path / "in2", ("two.pdf",)), tmp_path / "out2", "2",
         tmp_path / "two.toml")
    assert window._open_settings_file(one)
    assert _queue_names(window) == ["one.pdf"]
    assert window._queue_jobs_from_table()[0][1].parent == tmp_path / "out1"
    # The folder of a saved job is gone: its queue is empty, not the other job's files.
    assert window._open_settings_file(tmp_path / "two.toml")
    (tmp_path / "in1" / "one.pdf").unlink()
    (tmp_path / "in1").rmdir()
    assert window._open_settings_file(one)
    assert window.queue_table.rowCount() == 0
    assert "Input Folder หาไม่พบ" in window.statusBar().currentMessage()


def test_hand_picked_files_stay_when_settings_are_opened(make_window, tmp_path) -> None:
    window = make_window()
    saved = _job(window, _folder(tmp_path / "in", ("folder.pdf",)), tmp_path / "out", "x",
                 tmp_path / "job.toml")
    picked = _folder(tmp_path / "today", ("today.pdf",)) / "today.pdf"
    window._use_input_files([picked])
    assert window._open_settings_file(saved)
    assert _queue_names(window) == ["today.pdf"]
    assert window.start_batch_action.isEnabled()
    window.text_input.setText("edited")
    assert window._save_overlay_settings()
    assert window._job_options()["input_folder"] == str(tmp_path / "in")


def test_older_files_keep_the_folders_on_screen(make_window, tmp_path) -> None:
    window = make_window()
    (tmp_path / "out").mkdir()
    window.batch_output_folder.setText(str(tmp_path / "out"))
    window._append_overlay(OverlayType.TEXT)
    old = tmp_path / "old.toml"
    overlay_preset.save_overlay_preset(old, window._overlays, window._page_filter_settings())
    assert "[job]" not in old.read_text(encoding="utf-8")
    assert window._open_settings_file(old)
    assert window.batch_output_folder.text() == str(tmp_path / "out")
    assert not window.isWindowModified()


def test_save_overwrites_the_current_file_without_asking(
    make_window, tmp_path, monkeypatch
) -> None:
    window = make_window()
    asked = []

    def choose(*args):
        asked.append(args[2])
        return str(tmp_path / f"set{len(asked)}.toml"), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose)
    window._append_overlay(OverlayType.TEXT)
    assert window._save_overlay_settings()
    window.text_input.setText("second version")
    assert window.isWindowModified()
    assert window._save_overlay_settings()
    assert len(asked) == 1 and not window.isWindowModified()
    assert "second version" in (tmp_path / "set1.toml").read_text(encoding="utf-8")
    assert window._save_overlay_settings(save_as=True)
    assert asked[1] == str(tmp_path / "set1.toml")
    assert window._settings_file == tmp_path / "set2.toml"
    # Saving the default is a copy; the open file stays the one Ctrl+S writes.
    window._save_default_overlay_settings()
    assert window._preferences.default_settings_file == tmp_path / "set3.toml"
    assert window._settings_file == tmp_path / "set2.toml"


def test_every_kind_of_edit_marks_the_file_until_it_is_undone(make_window, tmp_path) -> None:
    window = make_window()
    assert window.windowTitle() == "MTPDFLogo — PDF Overlay Studio"
    window._append_overlay(OverlayType.TEXT)
    assert window._save_overlay_settings_to_file(tmp_path / "set.toml")
    for control, value in (
        (window.font_size, 50), (window.page_filter_min, 3), (window.max_depth, 4),
    ):
        before = control.value()
        control.setValue(value)
        assert window.isWindowModified(), control
        control.setValue(before)
        assert not window.isWindowModified(), control
    window._toggle_layer_lock()
    assert window.isWindowModified()


@pytest.mark.parametrize("answer", ["save", "discard", "cancel"])
def test_closing_or_opening_another_file_offers_to_save(
    make_window, tmp_path, monkeypatch, answer: str
) -> None:
    window = make_window()
    current, other = tmp_path / "current.toml", tmp_path / "other.toml"
    window._append_overlay(OverlayType.TEXT)
    window._save_overlay_settings_to_file(other)
    window._save_overlay_settings_to_file(current)
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda _self: pytest.fail("nothing to save"))
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()

    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda _self: answer)
    window.text_input.setText("EDITED")
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted() is (answer != "cancel")
    assert ("EDITED" in current.read_text(encoding="utf-8")) is (answer == "save")

    window.text_input.setText("EDITED AGAIN")
    assert window._open_settings_file(other) is (answer != "cancel")
    expected = "EDITED AGAIN" if answer == "cancel" else "ข้อความตัวอย่าง"
    assert window._overlays[0]["text"] == expected


def test_startup_choice_is_remembered(make_window, tmp_path) -> None:
    window = make_window()
    window.open_startup_settings()  # Nothing saved yet.
    assert not window._overlays
    window._append_overlay(OverlayType.TEXT)
    window._preferences.default_settings_file = tmp_path / "default.toml"
    window._save_overlay_settings_to_file(tmp_path / "default.toml")
    window.text_input.setText("LATEST")
    window._save_overlay_settings_to_file(tmp_path / "latest.toml")
    for mode, texts in (("last", ["LATEST"]), ("default", ["ข้อความตัวอย่าง"]), ("none", [])):
        window.startup_actions[mode].trigger()
        assert load_preferences().startup_settings == mode
        # Opening the default must not become "latest" for this check.
        reopened = make_window()
        reopened.open_startup_settings()
        assert [item["text"] for item in reopened._overlays] == texts
    window.startup_actions["default"].trigger()
    (tmp_path / "default.toml").unlink()
    reopened = make_window()
    reopened.open_startup_settings()
    assert "หาไฟล์ไม่พบ" in reopened.statusBar().currentMessage()


def _drop(window: MainWindow, target, paths: list[Path]) -> None:
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    arguments = (
        Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    enter = QDragEnterEvent(QPointF(5, 5).toPoint(), *arguments)
    QApplication.sendEvent(target, enter)
    assert enter.isAccepted()
    QApplication.sendEvent(window, QDropEvent(QPointF(5, 5), *arguments))


def test_dropping_files_folders_and_settings(make_window, tmp_path, qtbot) -> None:
    window = make_window()
    (tmp_path / "out").mkdir()
    window.batch_output_folder.setText(str(tmp_path / "out"))
    first = _folder(tmp_path / "in1", ("a.pdf", "b.pdf"))
    second = _folder(tmp_path / "in2", ("c.pdf",))
    _drop(window, window, [first])
    qtbot.waitUntil(lambda: _queue_names(window) == ["a.pdf", "b.pdf"])
    assert window._input_root == first
    _drop(window, window, [first / "a.pdf", second, tmp_path / "notes.txt"])
    qtbot.waitUntil(lambda: _queue_names(window) == ["a.pdf", "c.pdf"])
    _drop(window, window, [tmp_path / "notes.txt"])
    qtbot.waitUntil(lambda: "ไม่ใช่ PDF" in window.statusBar().currentMessage())
    assert window.queue_table.rowCount() == 2
    window._append_overlay(OverlayType.TEXT)
    window.text_input.setText("FROM FILE")
    window._save_overlay_settings_to_file(tmp_path / "set.toml")
    window.text_input.setText("changed")
    _drop(window, window, [tmp_path / "set.toml"])
    qtbot.waitUntil(lambda: window.text_input.text() == "FROM FILE")
    assert not window.preview.viewport().acceptDrops()
    assert not window.batch_output_folder.acceptDrops()


def test_recent_list_holds_ten_files_and_tells_same_names_apart(make_window, tmp_path) -> None:
    window = make_window()
    window._append_overlay(OverlayType.TEXT)
    for index in range(11):
        window._save_overlay_settings_to_file(tmp_path / f"set{index}.toml")
    window._save_overlay_settings_to_file(tmp_path / "other" / "set10.toml")
    labels = [window.recent_settings.itemText(i) for i in range(window.recent_settings.count())]
    assert labels[0] == "Settings ล่าสุด (10)" and len(labels) == 11
    assert labels[1:4] == [
        f"set10.toml — {tmp_path / 'other'}", f"set10.toml — {tmp_path}", "set9.toml",
    ]
    window._load_recent_overlay_settings(3)
    assert window.windowTitle().startswith("set9[*]")


def test_running_numbers_follow_the_queue_and_survive_a_retry(
    make_window, tmp_path, monkeypatch
) -> None:
    window = make_window()
    source = _folder(tmp_path / "in", ("a.pdf", "b.pdf", "c.pdf"))
    _job(window, source, tmp_path / "out", "{ชื่อไฟล์} {เลขรัน:0051} {หน้า}", tmp_path / "s.toml")
    window._load_source(source / "b.pdf")
    assert window._fill_preview_text(window._overlays[0]["text"]) == "b 0052 1"
    window._fill_token_menu()
    labels = [action.text() for action in window.token_button.menu().actions()]
    assert "{ชื่อไฟล์}  →  b" in labels
    window.text_input.setCursorPosition(0)
    window.token_button.menu().actions()[4].trigger()
    assert window.text_input.text().startswith("{หน้า}{ชื่อไฟล์}")

    started = []

    class Worker:
        def __init__(self, jobs, *args):
            started.append({job[0].name: args[-1][job[0]].number for job in jobs})
            raise RuntimeError("stop here")

    monkeypatch.setattr("mtpdflogo.presentation.main_window.ExportWorker", Worker)
    jobs = window._queue_jobs_from_table()
    with pytest.raises(RuntimeError):
        window._start_export(jobs)
    window._show_file_error(str(source / "c.pdf"), "locked")
    window._capture_results("")
    window._thread = None
    window._worker = None
    window._clear_queue()
    with pytest.raises(RuntimeError):
        window._retry_failed_results()
    window._thread = None
    window._worker = None
    assert started == [{"a.pdf": 1, "b.pdf": 2, "c.pdf": 3}, {"c.pdf": 3}]
