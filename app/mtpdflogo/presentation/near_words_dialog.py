"""Let the user decide which almost-matching words count as the keyword."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mtpdflogo.application.near_matches import NearMatchScan, NearWord
from mtpdflogo.application.word_judge import (
    JUDGE_PROMPT,
    JUDGE_SCHEMA,
    JUDGE_SCHEMA_NAME,
    WordJudgement,
    judge_request,
    parse_judgements,
)
from mtpdflogo.infrastructure import secret_store
from mtpdflogo.infrastructure.openrouter_client import OpenRouterClient
from mtpdflogo.presentation.ai_dialogs import NetworkDialog

_MAX_LISTED_LOCATIONS = 5
_AI_COLUMN = 1


class NearWordsDialog(NetworkDialog):
    """Show every spelling found; neither the program nor AI ticks one for the user."""

    def __init__(
        self,
        scan: NearMatchScan,
        *,
        keyword: str,
        note: str = "",
        show_effect: bool = True,
        ai_model: str | None = None,  # None when AI is off.
        ai_allowed: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("หาคำใกล้เคียง")
        self.resize(760, 460)
        self._scan = scan
        self._show_effect = show_effect
        self._keyword = keyword
        self._ai_model = ai_model
        self._ai_allowed = ai_allowed
        layout = QVBoxLayout(self)
        intro = QLabel(
            f"คำที่เกือบตรงกับ “{keyword}” จาก {scan.page_count} หน้า{note}\n"
            "ติ๊กเฉพาะคำที่เป็นคำเดียวกันแต่อ่านเพี้ยน โปรแกรมจะนับรวมให้ทั้งตอนทดสอบและ Export"
        )
        intro.setTextFormat(Qt.TextFormat.PlainText)
        intro.setWordWrap(True)
        layout.addWidget(intro)
        words = scan.words
        self.table = QTableWidget(len(words), 5)
        self.table.setHorizontalHeaderLabels(
            ["นับรวมคำนี้", "AI แนะนำ", "พบ (ครั้ง)", "ข้อความรอบ ๆ", "อยู่ที่"]
        )
        self.table.setColumnHidden(_AI_COLUMN, True)
        self.table.verticalHeader().hide()
        self.table.setTabKeyNavigation(False)  # Let Tab reach the buttons.
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        for row, word in enumerate(words):
            name = QTableWidgetItem(word.word)
            name.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            name.setCheckState(
                Qt.CheckState.Checked if word.word in scan.accepted else Qt.CheckState.Unchecked
            )
            self.table.setItem(row, 0, name)
            self.table.setItem(row, _AI_COLUMN, QTableWidgetItem())
            self.table.setItem(row, 2, QTableWidgetItem(str(word.count)))
            self.table.setItem(row, 3, QTableWidgetItem(word.context))
            places = QTableWidgetItem(_locations_text(word))
            places.setToolTip(places.text())
            self.table.setItem(row, 4, places)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._update_effect)
        layout.addWidget(self.table, 1)
        self._ai_words = tuple(word.word for word in words if word.count)
        self.ai_button = QPushButton("ให้ AI ช่วยดู...")
        self.ai_button.clicked.connect(self._ask_ai)
        self.ai_button.setVisible(ai_model is not None and bool(self._ai_words))
        self._set_busy(False)
        if not ai_allowed:
            self.ai_button.setToolTip("เปิดก่อนที่เมนู ตั้งค่า OpenRouter: อนุญาตให้ส่งคำใกล้เคียงไปถาม AI")
        ai_row = QHBoxLayout()
        ai_row.addWidget(self.ai_button)
        ai_row.addWidget(self.status, 1)
        layout.addLayout(ai_row)
        self.effect = QLabel()
        self.effect.setWordWrap(True)
        layout.addWidget(self.effect)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("ใช้ตามที่ติ๊ก")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("ยกเลิก")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_effect()

    def selected_words(self) -> tuple[str, ...]:
        items = (self.table.item(row, 0) for row in range(self.table.rowCount()))
        return tuple(
            item.text() for item in items if item.checkState() == Qt.CheckState.Checked
        )

    def _set_busy(self, busy: bool) -> None:
        self.ai_button.setEnabled(self._ai_allowed and not busy)

    def _ask_ai(self) -> None:
        model, words = self._ai_model, self._ai_words
        try:
            key = secret_store.load_api_key()
        except (OSError, UnicodeDecodeError) as error:
            self.status.setText(f"อ่าน API key ไม่ได้: {error}")
            return
        if not key or not model:
            self.status.setText("ใส่ API key และเลือกโมเดลในเมนูตั้งค่า OpenRouter ก่อน")
            return
        if not self._confirm_sending(model, words):
            return
        request = judge_request(self._keyword, words)

        def work() -> dict[str, WordJudgement]:
            answer = OpenRouterClient(key).complete_json(
                model=model,
                system=JUDGE_PROMPT,
                user=request,
                schema_name=JUDGE_SCHEMA_NAME,
                schema=JUDGE_SCHEMA,
            )
            return parse_judgements(answer, words)

        self.status.setText("กำลังถาม AI...")
        self._start(work, self._show_judgements)

    def _confirm_sending(self, model: str, words: tuple[str, ...]) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("ส่งคำไปถาม AI")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"จะส่ง {len(words) + 1} คำนี้ไปที่ OpenRouter ({model})")
        box.setInformativeText(f"คำค้น: {self._keyword}\nคำใกล้เคียง: {', '.join(words)}")
        send = box.addButton("ส่ง", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton("ยกเลิก", QMessageBox.ButtonRole.RejectRole))
        box.exec()
        return box.clickedButton() is send

    def _show_judgements(self, judgements: dict[str, WordJudgement]) -> None:
        for row in range(self.table.rowCount()):
            judgement = judgements.get(self.table.item(row, 0).text())
            if judgement:
                item = self.table.item(row, _AI_COLUMN)
                item.setText(judgement.text)
                item.setToolTip(f"<p>{escape(judgement.text)}</p>")
        self.table.setColumnHidden(_AI_COLUMN, False)
        # Leave room for the surrounding text; the tooltip holds the full reason.
        self.table.horizontalHeader().setSectionResizeMode(
            _AI_COLUMN, QHeaderView.ResizeMode.Interactive
        )
        self.table.setColumnWidth(_AI_COLUMN, 200)
        self.status.setText("AI อาจตัดสินผิด ดูข้อความรอบ ๆ แล้วติ๊กเอง")

    def _update_effect(self) -> None:
        if not self.table.rowCount():
            self.effect.setText("ไม่พบคำใกล้เคียง")
        elif not self._show_effect:
            self.effect.setText("เงื่อนไขนี้นับรวมทั้งเอกสาร ดูผลได้ที่ Preview หลังกดใช้")
        else:
            before = self._scan.matched_pages()
            after = self._scan.matched_pages(self.selected_words())
            self.effect.setText(f"หน้าที่ตรงเงื่อนไขนี้: ไม่นับรวม {before} หน้า → ตามที่ติ๊ก {after} หน้า")


def _locations_text(word: NearWord) -> str:
    if not word.locations:
        return "ไม่พบในไฟล์ที่ตรวจ"
    pages: dict[str, list[str]] = {}
    for source, page in word.locations[:_MAX_LISTED_LOCATIONS]:
        pages.setdefault(source, []).append(str(page))
    text = "; ".join(f"{source} หน้า {', '.join(numbers)}" for source, numbers in pages.items())
    return text + (" ..." if len(word.locations) > _MAX_LISTED_LOCATIONS else "")
