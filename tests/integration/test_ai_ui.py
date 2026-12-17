import gc
import threading
from pathlib import Path

import fitz
import pytest
from mtpdflogo.application.rule_assistant import parse_proposal
from mtpdflogo.config.preferences import load_preferences
from mtpdflogo.domain.models import OverlayType
from mtpdflogo.infrastructure import secret_store
from mtpdflogo.infrastructure.openrouter_client import (
    ModelInfo,
    OpenRouterClient,
    OpenRouterError,
)
from mtpdflogo.infrastructure.secret_store import delete_api_key, load_api_key, save_api_key
from mtpdflogo.presentation import main_window as main_window_module
from mtpdflogo.presentation.ai_dialogs import AiSettingsDialog, RuleAssistantDialog
from mtpdflogo.presentation.background_task import run_in_background
from mtpdflogo.presentation.main_window import MainWindow
from PySide6.QtWidgets import QApplication, QMessageBox

CONTAINS = {
    "keyword": "STAMP",
    "use_regex": False,
    "negate": False,
    "scope": "page",
    "min_occurrences": 1,
    "max_occurrences": None,
}


def _answer(conditions: list[dict], **changes: object) -> dict:
    branches = [{"name": "ข้อ 1", "logic": "all", "conditions": conditions}] if conditions else []
    base = {"understood": True, "question": "", "page_ranges": "", "has_else": False}
    return base | {"branches": branches} | changes


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch) -> MainWindow:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    created = MainWindow()
    qtbot.addWidget(created)
    return created


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    path = tmp_path / "three.pdf"
    with fitz.open() as document:
        for text in ("STAMP", "other", "STAMP VOID"):
            document.new_page().insert_text((72, 72), text)
        document.save(path)
    return path


def test_page_choice_works_without_keyword(window: MainWindow) -> None:
    combo = window.page_choice

    def choose(value: str) -> None:
        combo.setCurrentIndex(combo.findData(value))
        combo.activated.emit(combo.currentIndex())

    assert combo.currentText() == "ทุกหน้า"
    choose("last")
    rule = window._page_text_rule()
    assert [page for page in range(1, 5) if rule.matches_page(page, 4)] == [4]
    assert combo.currentData() == "last"
    choose("custom")
    assert combo.currentData() == "custom"
    window.page_filter_ranges.setText("2,4")
    assert combo.currentData() == "custom"
    window.page_filter_ranges.setText("!1")
    assert combo.currentData() == "!1"
    choose("")
    assert window._page_text_rule() is None
    window.page_filter_enabled.setChecked(True)
    window.page_filter_keyword.setText("word")
    choose("1")
    choose("")
    assert window._page_text_rule().keyword == "word"


def test_rule_group_page_choice_is_saved_in_the_group(window: MainWindow) -> None:
    window._add_rule_group()
    combo = window.rule_page_choice
    combo.setCurrentIndex(combo.findData("!last"))
    combo.activated.emit(combo.currentIndex())
    assert window._rule_groups[0]["page_ranges"] == "!last"
    assert combo.currentData() == "!last"


def test_ai_is_off_and_hidden_until_enabled(window: MainWindow, monkeypatch) -> None:
    assert window.page_filter_ai_button.isHidden() and window.rule_ai_button.isHidden()

    def accept(dialog: AiSettingsDialog) -> int:
        dialog.mode.setCurrentIndex(dialog.mode.findData("on"))
        dialog.model.setEditText("maker/model")
        dialog.api_key.setText("secret-key")
        dialog._save()
        return dialog.result()

    monkeypatch.setattr(AiSettingsDialog, "exec", accept)
    window._open_ai_settings()
    assert not window.page_filter_ai_button.isHidden() and not window.rule_ai_button.isHidden()
    saved = load_preferences()
    assert saved.ai_mode == "on" and saved.ai_model == "maker/model"
    folder = Path(main_window_module.os.environ["APPDATA"])
    assert all(b"secret-key" not in item.read_bytes() for item in folder.rglob("*.toml"))


def test_settings_need_a_key_and_a_model_only_when_enabled(qtbot, isolated_api_key) -> None:
    dialog = AiSettingsDialog(mode="off", model="")
    qtbot.addWidget(dialog)
    assert not dialog.options.isEnabled()
    dialog.mode.setCurrentIndex(dialog.mode.findData("on"))
    dialog._save()
    assert "API key" in dialog.status.text() and dialog.result() == 0
    dialog.api_key.setText("good-key")
    dialog._save()
    assert "โมเดล" in dialog.status.text() and not isolated_api_key
    dialog.model.setEditText("maker/model")
    dialog.api_key.setText("bad key")
    dialog._save()
    assert "ไม่สำเร็จ" in dialog.status.text() and dialog.result() == 0
    dialog.mode.setCurrentIndex(dialog.mode.findData("off"))
    dialog._save()
    assert dialog.result() == AiSettingsDialog.DialogCode.Accepted and not isolated_api_key


def test_loading_models_keeps_the_choice_and_shows_price(qtbot, monkeypatch) -> None:
    models = [
        ModelInfo("a/one", "One", 1.0, 2.0, "2999-12-31"),
        ModelInfo("b/two", "Two", 0.0, 0.0),
    ]
    monkeypatch.setattr(OpenRouterClient, "list_models", lambda _self: models)
    dialog = AiSettingsDialog(mode="on", model="b/two")
    qtbot.addWidget(dialog)
    dialog.load_models_button.click()
    qtbot.waitUntil(lambda: dialog.model.count() == 2)
    assert dialog.model_id == "b/two" and dialog.price.text() == "ฟรี"
    dialog.model.setEditText("a/one")
    assert "$1 / $2" in dialog.price.text() and "2999-12-31" in dialog.price.text()
    dialog.model.setEditText("old/gone")
    dialog.load_models_button.click()
    qtbot.waitUntil(lambda: "เลือกโมเดลใหม่" in dialog.status.text())
    assert dialog.model_id == "old/gone"  # Never replaced without the user.


def test_connection_test_reports_failure_then_success(qtbot, monkeypatch) -> None:
    dialog = AiSettingsDialog(mode="on", model="a/one")
    qtbot.addWidget(dialog)
    dialog.test_button.click()
    assert "ใส่ API key" in dialog.status.text()

    def refuse(_self) -> None:
        raise OpenRouterError("key ใช้ไม่ได้")

    monkeypatch.setattr(OpenRouterClient, "check_key", refuse)
    asked: list[dict] = []
    monkeypatch.setattr(OpenRouterClient, "complete_json", lambda _self, **kw: asked.append(kw))
    models = [ModelInfo("a/one", "One", 1.0, 2.0)]
    monkeypatch.setattr(OpenRouterClient, "list_models", lambda _self: models)
    dialog.api_key.setText("typed-key")
    dialog.test_button.click()
    qtbot.waitUntil(lambda: dialog.status.text() == "key ใช้ไม่ได้")
    monkeypatch.setattr(OpenRouterClient, "check_key", lambda _self: None)
    dialog.test_button.click()
    qtbot.waitUntil(lambda: "เชื่อมต่อได้" in dialog.status.text())
    dialog.model.setEditText("old/gone")
    dialog.test_button.click()
    qtbot.waitUntil(lambda: "เลือกโมเดลใหม่" in dialog.status.text())
    assert not asked  # Testing must not cost anything.


def test_settings_use_only_this_programs_env_file(qtbot, window, tmp_path, monkeypatch) -> None:
    path = tmp_path / "program" / ".env"
    path.parent.mkdir()
    path.write_text("OTHER=1\n", encoding="utf-8")
    monkeypatch.setattr(secret_store, "env_path", lambda: path)
    for function in (load_api_key, save_api_key, delete_api_key):
        monkeypatch.setattr(secret_store, function.__name__, function)
    monkeypatch.setenv(secret_store.API_KEY_NAME, "key-of-another-program")
    assistant = _assistant(window)
    assistant.request.setPlainText("หน้าสำคัญ")
    assistant.ask_button.click()
    assert "ใส่ API key" in assistant.status.text()

    dialog = AiSettingsDialog(mode="on", model="a/one")
    qtbot.addWidget(dialog)
    assert not dialog.delete_key_button.isEnabled()
    dialog.api_key.setText("own-secret-key-9876")
    dialog._save()
    assert path.read_text(encoding="utf-8") == "OTHER=1\nOPENROUTER_API_KEY=own-secret-key-9876\n"

    again = AiSettingsDialog(mode="on", model="a/one")
    qtbot.addWidget(again)
    hint = again.api_key.placeholderText()
    assert "9876" in hint and "key-9876" not in hint and not again.api_key.text()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    again.delete_key_button.click()
    assert path.read_text(encoding="utf-8") == "OTHER=1\n"
    assert not again.delete_key_button.isEnabled() and "ลบ API key แล้ว" in again.status.text()


def test_nothing_is_requested_while_ai_is_off(qtbot, window, monkeypatch, isolated_api_key) -> None:
    isolated_api_key["key"] = "key"
    requests: list[str] = []
    monkeypatch.setattr(
        OpenRouterClient, "_request", lambda _self, path, *_args, **_kwargs: requests.append(path)
    )
    assert window._preferences.ai_mode == "off"
    window._preferences.ai_model = "a/one"
    opened: list[object] = []
    monkeypatch.setattr(RuleAssistantDialog, "exec", lambda dialog: opened.append(dialog))
    window.page_filter_ai_button.click()
    window._open_rule_assistant()
    assert not opened
    dialog = AiSettingsDialog(mode="off", model="a/one")
    qtbot.addWidget(dialog)
    dialog.load_models_button.click()
    dialog.test_button.click()
    qtbot.wait(50)
    assert not requests


def _assistant(window: MainWindow, mode: str = "on") -> RuleAssistantDialog:
    return RuleAssistantDialog(
        mode=mode,
        model="maker/model",
        page_texts=window._preview_page_texts,
        apply_note=window._proposal_note,
        parent=window,
    )


def test_assistant_sends_only_the_sentence_and_previews_locally(
    qtbot, window, pdf, monkeypatch, isolated_api_key
) -> None:
    isolated_api_key["key"] = "key"
    sent: list[dict] = []

    def complete(_self, **kwargs) -> dict:
        sent.append(kwargs)
        return _answer([CONTAINS])

    monkeypatch.setattr(OpenRouterClient, "complete_json", complete)
    window._load_source(pdf)
    dialog = _assistant(window)
    assert not dialog.apply_button.isEnabled()
    dialog.request.setPlainText("เฉพาะหน้าที่มี STAMP")
    dialog.ask_button.click()
    qtbot.waitUntil(dialog.apply_button.isEnabled)
    assert sent[0]["user"] == "เฉพาะหน้าที่มี STAMP"
    assert "VOID" not in str(sent) and pdf.name not in str(sent)
    assert "ตรง 2 หน้า — หน้า 1, 3" in dialog.status.text()
    dialog.request.setPlainText("เปลี่ยนใจ")
    assert dialog.proposal is None and not dialog.apply_button.isEnabled()


def test_assistant_question_and_closed_dialog(qtbot, window, monkeypatch, isolated_api_key) -> None:
    isolated_api_key["key"] = "key"
    monkeypatch.setattr(
        OpenRouterClient,
        "complete_json",
        lambda _self, **_kwargs: _answer([], understood=False, question="หน้าไหนครับ"),
    )
    dialog = _assistant(window)
    dialog.request.setPlainText("ประทับ")
    dialog.ask_button.click()
    qtbot.waitUntil(lambda: dialog.status.text() == "หน้าไหนครับ")
    assert not dialog.apply_button.isEnabled()

    release, returned = threading.Event(), threading.Event()

    def slow(_self, **_kwargs) -> dict:
        release.wait(5)
        returned.set()
        return _answer([CONTAINS])

    monkeypatch.setattr(OpenRouterClient, "complete_json", slow)
    dialog.ask_button.click()
    dialog.reject()
    release.set()
    assert returned.wait(5)
    qtbot.wait(50)
    QApplication.processEvents()
    assert dialog.proposal is None


def test_simple_proposal_fills_the_page_filter(window: MainWindow) -> None:
    window._append_overlay(OverlayType.TEXT)
    window._apply_rule_proposal(parse_proposal(_answer([CONTAINS], page_ranges="!last")))
    assert not window._rule_groups
    rule = window._page_text_rule()
    assert (rule.keyword, rule.min_occurrences, rule.max_occurrences) == ("STAMP", 1, None)
    assert rule.page_ranges == "!last"
    window._apply_rule_proposal(parse_proposal(_answer([])))
    assert window._page_text_rule() is None


def test_complex_proposal_becomes_a_rule_group_with_current_layers(window: MainWindow) -> None:
    window._append_overlay(OverlayType.TEXT)
    original = window._overlays
    proposal = parse_proposal(
        _answer([CONTAINS, CONTAINS | {"keyword": "VOID", "negate": True}], has_else=True)
    )
    window._apply_rule_proposal(proposal)
    first, other = window._rule_groups[0]["branches"]
    assert len(first["overlays"]) == 1 and first["overlays"][0] is not original[0]
    assert other["is_else"] and other["overlays"] == []
    assert window._rule_error() is None
    # A later proposal must not duplicate the stamps that are already set up.
    window._apply_rule_proposal(parse_proposal(_answer([], page_ranges="last")))
    assert len(window._rule_groups) == 2
    assert window._rule_groups[1]["branches"][0]["overlays"] == []
    assert window._rule_error() is None


def test_background_work_never_collects_qt_objects(qtbot) -> None:
    """Deleting widgets from a worker thread would crash the whole application."""
    caller = threading.get_ident()
    release = threading.Event()
    seen: list[tuple[str, bool, bool]] = []

    def work(name: str, wait: bool) -> str:
        if wait:
            release.wait(5)
        seen.append((name, gc.isenabled(), threading.get_ident() == caller))
        return name

    done: list[tuple[str, bool]] = []

    def finished(name: str) -> None:
        done.append((name, threading.get_ident() == caller))

    run_in_background(lambda: work("slow", True), finished)
    run_in_background(lambda: work("fast", False), finished)
    qtbot.waitUntil(lambda: len(done) == 1)
    assert not gc.isenabled()
    release.set()
    qtbot.waitUntil(lambda: len(done) == 2)
    assert gc.isenabled()
    assert seen == [("fast", False, False), ("slow", False, False)]
    assert done == [("fast", True), ("slow", True)]


def test_auto_reads_simple_sentences_itself_and_asks_ai_for_the_rest(
    qtbot, window, pdf, monkeypatch, isolated_api_key
) -> None:
    sent: list[str] = []

    def complete(_self, **kwargs) -> dict:
        sent.append(kwargs["user"])
        return _answer([CONTAINS])

    monkeypatch.setattr(OpenRouterClient, "complete_json", complete)
    window._load_source(pdf)
    dialog = _assistant(window, "auto")
    dialog.request.setPlainText('เฉพาะหน้าที่มีคำว่า "STAMP"')
    dialog.ask_button.click()
    assert dialog.apply_button.isEnabled() and not sent
    assert "ไม่ได้ส่งให้ AI" in dialog.status.text()
    assert "ตรง 2 หน้า — หน้า 1, 3" in dialog.status.text()

    dialog.request.setPlainText("หน้าสำคัญที่มี STAMP")
    dialog.ask_button.click()
    assert "ยังถาม AI ไม่ได้" in dialog.status.text() and not sent
    isolated_api_key["key"] = "key"
    dialog.ask_button.click()
    qtbot.waitUntil(dialog.apply_button.isEnabled)
    assert sent == ["หน้าสำคัญที่มี STAMP"]

    always = _assistant(window, "on")
    always.request.setPlainText("ทุกหน้า")
    always.ask_button.click()
    qtbot.waitUntil(always.apply_button.isEnabled)
    assert sent[-1] == "ทุกหน้า"


def test_auto_can_be_saved_without_key_or_model(qtbot, isolated_api_key) -> None:
    dialog = AiSettingsDialog(mode="auto", model="")
    qtbot.addWidget(dialog)
    assert dialog.ai_mode == "auto" and dialog.options.isEnabled()
    dialog._save()
    assert dialog.result() == AiSettingsDialog.DialogCode.Accepted and not isolated_api_key
