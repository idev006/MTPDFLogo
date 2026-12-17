"""AI settings and the assistant that proposes page conditions from a sentence."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mtpdflogo.application.rule_assistant import (
    MAX_REQUEST_CHARACTERS,
    RESPONSE_SCHEMA,
    SCHEMA_NAME,
    SYSTEM_PROMPT,
    AssistantError,
    RuleProposal,
    describe_proposal,
    matched_pages,
    parse_proposal,
    understand_locally,
)
from mtpdflogo.infrastructure import secret_store
from mtpdflogo.infrastructure.openrouter_client import (
    ModelInfo,
    OpenRouterClient,
    OpenRouterError,
)
from mtpdflogo.presentation.background_task import run_in_background
from mtpdflogo.presentation.wheel_guard import WheelGuard

_MAX_LISTED_PAGES = 12
_MODES = (
    ("auto", "Auto — โปรแกรมทำเองก่อน ถาม AI เมื่อจำเป็น"),
    ("on", "Use AI — ให้ AI ช่วยทุกครั้ง"),
    ("off", "Not use AI — ไม่ใช้ AI"),
)


class NetworkDialog(QDialog):
    """Run one request at a time off the UI thread and ignore abandoned answers."""

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        self._request_id = 0
        self._on_success: Callable[[Any], None] = lambda _result: None
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)

    def _set_busy(self, busy: bool) -> None:
        raise NotImplementedError

    def _start(self, work: Callable[[], Any], on_success: Callable[[Any], None]) -> None:
        self._request_id += 1
        self._on_success = on_success
        request_id = self._request_id

        def run() -> tuple[Any, str]:
            try:
                return work(), ""
            except (OpenRouterError, AssistantError) as error:
                return None, str(error)
            except Exception as error:  # A bug must not leave the dialog waiting forever.
                return None, f"เกิดข้อผิดพลาด: {error}"

        self._set_busy(True)
        # urllib cannot be interrupted, so a closed dialog just ignores the late answer.
        run_in_background(run, lambda outcome: self._request_finished(request_id, *outcome))

    def _request_finished(self, request_id: int, result: Any, message: str) -> None:
        if request_id != self._request_id:
            return
        self._set_busy(False)
        if message:
            self.status.setText(message)
        else:
            self._on_success(result)

    def done(self, result: int) -> None:
        self._request_id += 1
        super().done(result)


class AiSettingsDialog(NetworkDialog):
    """Let the user choose how AI is used, store a key and pick a model."""

    def __init__(
        self,
        *,
        mode: str,
        model: str,
        send_words: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("ตั้งค่า OpenRouter (AI)")
        self.setMinimumWidth(560)
        self._prices: dict[str, str] = {}
        self._busy = False
        layout = QVBoxLayout(self)
        self.mode = QComboBox()
        for value, label in _MODES:
            self.mode.addItem(label, value)
        self.mode.setCurrentIndex(self.mode.findData(mode))
        self.mode.currentIndexChanged.connect(self._refresh)
        layout.addWidget(self.mode)
        note = QLabel(
            "AI ได้รับประโยคที่คุณพิมพ์ขอให้ช่วยตั้งเงื่อนไข ไม่ได้รับไฟล์หรือเนื้อหาเอกสาร "
            "ยกเว้นคำใกล้เคียงถ้าคุณอนุญาตด้านล่าง "
            "ค่าใช้จ่ายคิดกับบัญชี OpenRouter ของคุณตามโมเดลที่เลือก"
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        self.options = QWidget()
        form = QFormLayout(self.options)
        form.setContentsMargins(0, 0, 0, 0)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.delete_key_button = QPushButton("ลบ key")
        self.delete_key_button.clicked.connect(self._delete_key)
        key_row = QHBoxLayout()
        key_row.addWidget(self.api_key, 1)
        key_row.addWidget(self.delete_key_button)
        form.addRow("API key", key_row)
        storage = QLabel(f"เก็บในไฟล์ .env ชื่อ {secret_store.API_KEY_NAME}")
        storage.setToolTip(str(secret_store.env_path()))
        form.addRow("", storage)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.model.lineEdit().setPlaceholderText("กดโหลดรายชื่อ หรือพิมพ์ชื่อ เช่น ผู้พัฒนา/รุ่น")
        self.model.setEditText(model)
        self.model.editTextChanged.connect(self._show_price)
        self.load_models_button = QPushButton("โหลดรายชื่อ")
        self.load_models_button.clicked.connect(self._load_models)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model, 1)
        model_row.addWidget(self.load_models_button)
        form.addRow("โมเดล", model_row)
        self.price = QLabel()
        form.addRow("ราคา", self.price)
        self.test_button = QPushButton("ทดสอบการเชื่อมต่อ")
        self.test_button.setToolTip("ตรวจ key และตรวจว่าโมเดลยังเปิดให้บริการ ไม่เสียค่าใช้จ่าย")
        self.test_button.clicked.connect(self._test_connection)
        form.addRow("", self.test_button)
        self.send_words = QCheckBox("อนุญาตให้ส่งคำใกล้เคียงที่พบในเอกสารไปถาม AI")
        self.send_words.setChecked(send_words)
        self.send_words.setToolTip(
            "ใช้กับปุ่ม “ให้ AI ช่วยดู” ในหน้าต่างหาคำใกล้เคียง\n"
            "ส่งเฉพาะคำค้นและคำที่คล้ายกัน ซึ่งอาจเป็นชื่อคน และแสดงให้ดูก่อนส่งทุกครั้ง"
        )
        form.addRow("", self.send_words)
        layout.addWidget(self.options)
        layout.addWidget(self.status)
        layout.addStretch()
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("บันทึก")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("ยกเลิก")
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        # An earlier "connected" message says nothing about a newly typed key or model.
        self.api_key.textChanged.connect(lambda _text: self.status.clear())
        self.model.editTextChanged.connect(lambda _text: self.status.clear())
        self._wheel_guard = WheelGuard(self)
        self._saved_key = self._read_key()
        self._refresh()
        self._show_price()

    @property
    def ai_mode(self) -> str:
        return str(self.mode.currentData())

    @property
    def model_id(self) -> str:
        return self.model.currentText().strip()

    def _read_key(self) -> str:
        try:
            return secret_store.load_api_key()
        except (OSError, UnicodeDecodeError) as error:
            self.status.setText(f"อ่าน API key ที่บันทึกไว้ไม่ได้: {error}")
            return ""

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._refresh()

    def _refresh(self) -> None:
        self.options.setEnabled(self.ai_mode != "off" and not self._busy)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(not self._busy)
        self.delete_key_button.setEnabled(bool(self._saved_key))
        # Four characters of a very short value would give most of it away.
        ending = f" (ลงท้าย {self._saved_key[-4:]})" if len(self._saved_key) >= 12 else ""
        self.api_key.setPlaceholderText(
            f"มี key อยู่แล้ว{ending} — เว้นว่างเพื่อใช้ตัวเดิม" if self._saved_key else "sk-or-..."
        )

    def _show_price(self) -> None:
        self.price.setText(
            self._prices.get(
                self.model_id,
                "ไม่มีในรายชื่อที่ใช้ได้" if self._prices and self.model_id else "โหลดรายชื่อเพื่อดูราคา",
            )
        )

    def _load_models(self) -> None:
        self.status.setText("กำลังโหลดรายชื่อโมเดล...")
        self._start(lambda: OpenRouterClient().list_models(), self._models_loaded)

    def _models_loaded(self, models: list[ModelInfo]) -> None:
        current = self.model_id
        self._prices = {model.id: model.summary for model in models}
        self.model.blockSignals(True)
        self.model.clear()
        for model in models:
            self.model.addItem(model.id)
            self.model.setItemData(
                self.model.count() - 1,
                f"{model.name}\n{model.summary}",
                Qt.ItemDataRole.ToolTipRole,
            )
        completer = QCompleter(self.model.model(), self.model)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.model.setCompleter(completer)
        self.model.setCurrentIndex(self.model.findText(current))
        self.model.setEditText(current)
        self.model.blockSignals(False)
        self._show_price()
        self.status.setText(
            self._missing_model_text()
            or f"พบ {len(models)} โมเดลที่ใช้ได้ — พิมพ์บางส่วนของชื่อเพื่อค้นหา"
        )

    def _missing_model_text(self) -> str:
        """Say that the chosen model is gone; the program never picks another one itself."""
        if not self.model_id or self.model_id in self._prices:
            return ""
        return f"โมเดล {self.model_id} ไม่มีในรายชื่อที่ใช้ได้แล้ว เลือกโมเดลใหม่จากรายการ"

    def _test_connection(self) -> None:
        key = self.api_key.text().strip() or self._read_key()
        if not key or not self.model_id:
            self.status.setText("ใส่ API key และเลือกโมเดลก่อนทดสอบ")
            return

        def work() -> list[ModelInfo]:
            client = OpenRouterClient(key)
            client.check_key()
            return client.list_models()

        self.status.setText("กำลังทดสอบ...")
        self._start(work, self._connection_tested)

    def _connection_tested(self, models: list[ModelInfo]) -> None:
        self._models_loaded(models)
        self.status.setText(
            self._missing_model_text() or "เชื่อมต่อได้ key ใช้ได้ และโมเดลนี้ยังเปิดให้บริการ"
        )

    def _delete_key(self) -> None:
        answer = QMessageBox.question(
            self,
            "ลบ API key?",
            "ลบ key ออกจากไฟล์ .env ทันที กดยกเลิกหน้าต่างนี้ภายหลังจะไม่ได้ key คืน",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            secret_store.delete_api_key()
        except (OSError, UnicodeDecodeError) as error:
            self.status.setText(f"ลบ API key ไม่สำเร็จ: {error}")
            return
        self.api_key.clear()
        self._saved_key = ""
        self.status.setText("ลบ API key แล้ว")
        self._refresh()

    def _save(self) -> None:
        key = self.api_key.text().strip()
        if self.ai_mode == "on":  # Auto also works alone, for the sentences it understands.
            if not key and not self._saved_key:
                self.status.setText("ใส่ API key ก่อนเลือก Use AI")
                return
            if not self.model_id:
                self.status.setText("เลือกโมเดลก่อนเลือก Use AI")
                return
        if self.ai_mode != "off" and self.model_id and (
            "/" not in self.model_id or (self._prices and self.model_id not in self._prices)
        ):
            self.status.setText("ไม่พบโมเดลชื่อนี้ — เลือกชื่อเต็มจากรายการ เช่น ผู้พัฒนา/รุ่น")
            return
        if key:
            try:
                OpenRouterClient(key)
                secret_store.save_api_key(key)
            except OpenRouterError as error:
                if self.ai_mode != "off":  # A malformed key must not block turning AI off.
                    self.status.setText(f"บันทึก API key ไม่สำเร็จ: {error}")
                    return
            except (OSError, UnicodeDecodeError) as error:
                self.status.setText(f"บันทึก API key ไม่สำเร็จ: {error}")
                return
        self.accept()


class RuleAssistantDialog(NetworkDialog):
    """Ask for conditions in plain language; nothing changes until the user accepts."""

    def __init__(
        self,
        *,
        mode: str,
        model: str,
        page_texts: Callable[[], list[str]],
        apply_note: Callable[[RuleProposal], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("ตั้งเงื่อนไขด้วย AI")
        self.setMinimumSize(560, 460)
        self._mode = mode
        self._model = model
        self._page_texts = page_texts
        self._apply_note = apply_note
        self.proposal: RuleProposal | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("อยากประทับหน้าไหนบ้าง พิมพ์เป็นประโยคธรรมดาได้เลย"))
        self.request = QPlainTextEdit()
        self.request.setPlaceholderText(
            "เช่น\n"
            "ทุกหน้ายกเว้นหน้าสุดท้าย\n"
            "เฉพาะหน้าที่มีคำว่า \"อนุมัติ\" 2 ครั้งขึ้นไป"
        )
        self.request.setTabChangesFocus(True)
        self.request.setMaximumHeight(110)
        self.request.textChanged.connect(self._request_changed)
        layout.addWidget(self.request)
        row = QHBoxLayout()
        privacy = QLabel(
            f"ส่งเฉพาะข้อความในช่องนี้ไปที่ OpenRouter ({model}) ไม่ส่งเนื้อหาเอกสาร"
            if mode == "on"
            else "โปรแกรมลองอ่านประโยคเองก่อน ถ้าไม่เข้าใจจึงส่งเฉพาะข้อความในช่องนี้ให้ AI"
        )
        privacy.setWordWrap(True)
        self.ask_button = QPushButton("ให้ AI เสนอ" if mode == "on" else "เสนอเงื่อนไข")
        self.ask_button.clicked.connect(self._ask)
        row.addWidget(privacy, 1)
        row.addWidget(self.ask_button)
        layout.addLayout(row)
        layout.addWidget(self.status, 1)
        self.status.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.apply_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.apply_button.setText("ใช้เงื่อนไขนี้")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("ยกเลิก")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._request_changed()

    def _set_busy(self, busy: bool) -> None:
        self.request.setReadOnly(busy)
        self.ask_button.setEnabled(not busy)
        self.ask_button.setDefault(not busy)

    def _request_changed(self) -> None:
        # A proposal only answers the sentence it was made from.
        self.proposal = None
        self.apply_button.setEnabled(False)
        self.status.clear()

    def _ask(self) -> None:
        text = self.request.toPlainText().strip()
        self._request_changed()
        if not text:
            self.status.setText("พิมพ์ก่อนว่าต้องการประทับหน้าไหน")
            return
        if len(text) > MAX_REQUEST_CHARACTERS:
            self.status.setText(f"ข้อความยาวเกินไป จำกัด {MAX_REQUEST_CHARACTERS} ตัวอักษร")
            return
        if self._mode == "auto" and (proposal := understand_locally(text)):
            self._show_proposal(proposal, "โปรแกรมอ่านเอง ไม่ได้ส่งให้ AI")
            return
        model = self._model
        try:
            key = secret_store.load_api_key()
        except (OSError, UnicodeDecodeError) as error:
            self.status.setText(f"อ่าน API key ไม่ได้: {error}")
            return
        if not key or not model:
            hint = 'ลองใส่คำค้นใน "..." หรือ' if self._mode == "auto" else "ให้"
            self.status.setText(
                f"ยังถาม AI ไม่ได้ {hint}ใส่ API key และเลือกโมเดลในเมนูตั้งค่า OpenRouter"
            )
            return

        def work() -> RuleProposal:
            return parse_proposal(
                OpenRouterClient(key).complete_json(
                    model=model,
                    system=SYSTEM_PROMPT,
                    user=text,
                    schema_name=SCHEMA_NAME,
                    schema=RESPONSE_SCHEMA,
                )
            )

        self.status.setText("กำลังถาม AI...")
        self._start(work, self._show_proposal)

    def _show_proposal(self, proposal: RuleProposal, source: str = "AI เสนอ") -> None:
        lines = [f"เงื่อนไขที่จะใช้ ({source})", *describe_proposal(proposal)]
        result = self._try_on_current_file(proposal)
        if result:
            lines += ["", *result]
        note = self._apply_note(proposal)
        if note:
            lines += ["", note]
        self.status.setText("\n".join(lines))
        self.proposal = proposal
        self.apply_button.setEnabled(True)

    def _try_on_current_file(self, proposal: RuleProposal) -> list[str]:
        """Run the proposal locally on the previewed PDF so mistakes are visible."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            texts = self._page_texts()
            if not texts:
                return []
            matches = matched_pages(proposal, texts)
        except Exception as error:
            return [f"ลองกับไฟล์ที่เปิดอยู่ไม่ได้: {error}"]
        finally:
            QApplication.restoreOverrideCursor()
        names = {branch.id: branch.name for branch in proposal.branches}
        lines = [f"ลองกับไฟล์ที่เปิดอยู่ ({len(texts)} หน้า)"]
        for branch_id, pages in matches.items():
            label = f"{names[branch_id]}: " if len(matches) > 1 else ""
            if not pages:
                lines.append(f"{label}ไม่มีหน้าที่ตรง")
                continue
            listed = ", ".join(map(str, pages[:_MAX_LISTED_PAGES]))
            more = len(pages) - _MAX_LISTED_PAGES
            suffix = f" และอีก {more} หน้า" if more > 0 else ""
            lines.append(f"{label}ตรง {len(pages)} หน้า — หน้า {listed}{suffix}")
        if not any(text.strip() for text in texts) and not proposal.pages_only:
            lines.append("ไฟล์นี้ไม่มีข้อความให้ค้น (อาจเป็นไฟล์สแกน) เงื่อนไขตามคำจะใช้ไม่ได้ผล")
        return lines
