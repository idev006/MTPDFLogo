from pathlib import Path

import fitz
import pytest
from mtpdflogo.application.near_matches import NearMatchScan
from mtpdflogo.config.preferences import load_preferences
from mtpdflogo.domain.models import OverlayType
from mtpdflogo.infrastructure.openrouter_client import OpenRouterClient
from mtpdflogo.presentation.ai_dialogs import AiSettingsDialog
from mtpdflogo.presentation.main_window import MainWindow
from mtpdflogo.presentation.near_words_dialog import NearWordsDialog
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch) -> MainWindow:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    created = MainWindow()
    qtbot.addWidget(created)
    path = tmp_path / "names.pdf"
    with fitz.open() as document:
        for text in ("Somprasong " * 5, "Somprasong " * 4 + "Somprasonq", "Somprasong"):
            document.new_page().insert_text((40, 72), text)
        document.save(path)
    created._populate_queue([(path, tmp_path / "names-out.pdf")])
    created._append_overlay(OverlayType.TEXT)
    return created


def _accept(monkeypatch, shown: list[NearWordsDialog], tick: bool = True) -> None:
    def run(dialog: NearWordsDialog) -> int:
        shown.append(dialog)
        for row in range(dialog.table.rowCount()):
            dialog.table.item(row, 0).setCheckState(
                Qt.CheckState.Checked if tick else Qt.CheckState.Unchecked
            )
        return NearWordsDialog.DialogCode.Accepted

    monkeypatch.setattr(NearWordsDialog, "exec", run)


def test_page_filter_counts_a_confirmed_spelling(window: MainWindow, monkeypatch) -> None:
    assert not window.near_words_button.isEnabled()
    window.page_filter_enabled.setChecked(True)
    window.page_filter_keyword.setText("Somprasong")
    window.page_filter_min.setValue(5)
    shown: list[NearWordsDialog] = []
    _accept(monkeypatch, shown)
    window.near_words_button.click()
    assert "ไม่นับรวม 1 หน้า → ตามที่ติ๊ก 2 หน้า" in shown[0].effect.text()
    assert window._page_text_rule().accepted_words == ("somprasonq",)
    assert "somprasonq" in window.page_filter_words_label.text()
    assert window._page_filter_settings()["accepted_words"] == ("somprasonq",)

    _accept(monkeypatch, shown, tick=False)
    window.near_words_button.click()
    assert window._page_text_rule().accepted_words == ()

    window._page_filter_words = ("somprasonq",)
    window.page_filter_keyword.setText("Other")
    assert window._page_text_rule().accepted_words == ()


def test_rule_condition_keeps_words_until_the_keyword_changes(
    window: MainWindow, monkeypatch
) -> None:
    window._add_rule_group()
    assert not window.rule_near_words_button.isEnabled()
    window.rule_keyword.setText("Somprasong")
    window.branch_min.setValue(5)
    window.branch_max.setValue(5)
    window._rule_controls_changed()
    _accept(monkeypatch, [])
    window.rule_near_words_button.click()
    condition = window._active_rule_condition()
    assert condition["accepted_words"] == ["somprasonq"]
    assert "somprasonq" in window.rule_words_label.text()
    assert window._rule_models()[0].branches[0].conditions[0].accepted_words == ("somprasonq",)
    window._add_rule_branch()
    assert window._active_rule_condition()["accepted_words"] == ["somprasonq"]
    window.rule_keyword.setText("Other")
    window._rule_controls_changed()
    assert "accepted_words" not in window._active_rule_condition()
    assert condition["accepted_words"] == ["somprasonq"]


def test_short_keywords_and_missing_files_are_explained(window: MainWindow, monkeypatch) -> None:
    messages: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))
    monkeypatch.setattr(NearWordsDialog, "exec", lambda _self: pytest.fail("unexpected dialog"))
    window.page_filter_enabled.setChecked(True)
    window.page_filter_keyword.setText("ab")
    window.near_words_button.click()
    window._clear_queue()
    window.page_filter_keyword.setText("Somprasong")
    window.near_words_button.click()
    assert "สั้นเกินไป" in messages[0] and "PDF ก่อน" in messages[-1]


def test_unreadable_file_is_reported_and_others_are_scanned(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    good = window._queue_sources()[0]
    window._populate_queue([(broken, tmp_path / "b.pdf"), (good, tmp_path / "g.pdf")])
    window.page_filter_enabled.setChecked(True)
    window.page_filter_keyword.setText("Somprasong")
    shown: list[NearWordsDialog] = []
    notes: list[str] = []
    original = NearWordsDialog.__init__

    def record(self, *args, **kwargs) -> None:
        notes.append(kwargs["note"])
        original(self, *args, **kwargs)

    monkeypatch.setattr(NearWordsDialog, "__init__", record)
    _accept(monkeypatch, shown)
    window.near_words_button.click()
    assert "อ่านไม่ได้ 1 ไฟล์: broken.pdf" in notes[0]
    assert shown[0].table.rowCount() == 1


def _scan() -> NearMatchScan:
    scan = NearMatchScan("Somprasong", lambda count: count >= 1, accepted=("oldword",))
    scan.add_page("private.pdf", 1, "secret Somprasonq context")
    return scan


def test_ai_button_follows_the_settings(qtbot) -> None:
    for options, hidden, enabled in (
        ({}, True, False),
        ({"ai_model": "a/b"}, False, False),
        ({"ai_model": "a/b", "ai_allowed": True}, False, True),
    ):
        dialog = NearWordsDialog(_scan(), keyword="Somprasong", **options)
        qtbot.addWidget(dialog)
        assert (dialog.ai_button.isHidden(), dialog.ai_button.isEnabled()) == (hidden, enabled)


def test_ai_only_advises_and_gets_only_confirmed_words(
    qtbot, monkeypatch, isolated_api_key
) -> None:
    sent: list[dict] = []
    allowed = [False]
    shown: list[tuple[str, ...]] = []

    def confirm(_self, _model: str, words: tuple[str, ...]) -> bool:
        shown.append(words)
        return allowed[0]

    def complete(_self, **kwargs) -> dict:
        sent.append(kwargs)
        return {"words": [{"number": 1, "verdict": "same", "reason": "g <b> q"}]}

    monkeypatch.setattr(NearWordsDialog, "_confirm_sending", confirm)
    monkeypatch.setattr(OpenRouterClient, "complete_json", complete)
    dialog = NearWordsDialog(_scan(), keyword="Somprasong", ai_model="a/b", ai_allowed=True)
    qtbot.addWidget(dialog)
    dialog.ai_button.click()
    assert "API key" in dialog.status.text() and not shown
    isolated_api_key["key"] = "key"
    dialog.ai_button.click()
    assert shown == [("somprasonq",)] and not sent
    allowed[0] = True
    dialog.ai_button.click()
    qtbot.waitUntil(lambda: not dialog.table.isColumnHidden(1))
    assert "private" not in str(sent) and "secret" not in str(sent)
    advice = {
        dialog.table.item(row, 0).text(): dialog.table.item(row, 1).text()
        for row in range(dialog.table.rowCount())
    }
    assert advice == {"oldword": "", "somprasonq": "น่าจะคำเดียวกัน: g <b> q"}
    assert dialog.selected_words() == ("oldword",)
    assert dialog.ai_button.isEnabled()


def test_sending_words_is_off_until_allowed_in_settings(window: MainWindow, monkeypatch) -> None:
    def save(dialog: AiSettingsDialog) -> int:
        assert not dialog.send_words.isChecked()
        dialog.mode.setCurrentIndex(dialog.mode.findData("auto"))
        dialog.send_words.setChecked(True)
        return AiSettingsDialog.DialogCode.Accepted

    monkeypatch.setattr(AiSettingsDialog, "exec", save)
    window._open_ai_settings()
    assert load_preferences().ai_send_words is True
    window.page_filter_enabled.setChecked(True)
    window.page_filter_keyword.setText("Somprasong")
    shown: list[NearWordsDialog] = []
    _accept(monkeypatch, shown)
    window.near_words_button.click()
    assert shown[0].ai_button.isEnabled()


def test_header_never_claims_ready_while_start_is_blocked(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "out").mkdir()
    window._delete_selected()
    window.batch_output_folder.setText(str(tmp_path / "out"))
    window._batch_output_text_changed()
    assert not window.start_batch_action.isEnabled()
    assert window.pipeline_summary.text() == "รอตั้ง Text/Logo"
    window._append_overlay(OverlayType.TEXT)
    assert window.pipeline_summary.text() == "พร้อมเริ่ม Batch"
    window.page_filter_enabled.setChecked(True)
    assert "ใส่คำ" in window.pipeline_summary.text()
    window.page_filter_keyword.setText("Somprasong")
    assert window.start_batch_action.isEnabled()
    assert window.pipeline_summary.text() == "พร้อมเริ่ม Batch"
