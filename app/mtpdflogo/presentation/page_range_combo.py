"""Plain-language page choices that fill in a page range text box."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox

ALL_PAGES = ""
CUSTOM_PAGES = "custom"


class PageRangeCombo(QComboBox):
    """Offer common page selections; ``chosen`` carries the matching expression."""

    chosen = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        for label, expression in (
            ("ทุกหน้า", ALL_PAGES),
            ("หน้าแรก", "1"),
            ("หน้าสุดท้าย", "last"),
            ("ทุกหน้า ยกเว้นหน้าแรก", "!1"),
            ("ทุกหน้า ยกเว้นหน้าสุดท้าย", "!last"),
            ("กำหนดเอง...", CUSTOM_PAGES),
        ):
            self.addItem(label, expression)
        # The wheel must not change which pages get stamped while scrolling the panel.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.activated.connect(lambda _index: self.chosen.emit(str(self.currentData())))

    def wheelEvent(self, event) -> None:  # noqa: N802, ANN001 - Qt API
        event.ignore()

    def show_expression(self, expression: str) -> None:
        """Reflect a typed or loaded expression without emitting ``chosen``."""
        index = self.findData(expression.strip().casefold())
        self.setCurrentIndex(index if index >= 0 else self.findData(CUSTOM_PAGES))
