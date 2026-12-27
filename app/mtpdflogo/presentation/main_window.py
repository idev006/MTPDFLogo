"""Usable PDF overlay workspace and batch export UI."""

from __future__ import annotations

import os
from collections import deque
from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from time import monotonic
from typing import Any

import fitz
from PySide6.QtCore import QByteArray, QPointF, QRect, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QDesktopServices,
    QFont,
    QImage,
    QImageReader,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mtpdflogo import __updated__, __version__
from mtpdflogo.application.batch import (
    SUPPORTED_IMAGE_SUFFIXES,
    SUPPORTED_INPUT_SUFFIXES,
    build_jobs,
    discover_supported_files,
    is_stamped_output,
    output_is_inside_input,
)
from mtpdflogo.application.export_policy import (
    evaluate_batch_readiness,
    preflight_batch_export,
)
from mtpdflogo.application.near_matches import NearMatchScan, allowed_errors
from mtpdflogo.application.overlay_identity import (
    ensure_unique_overlay_ids,
    new_overlay_id,
)
from mtpdflogo.application.overlay_mapper import (
    front_first,
    has_effective_overlay,
    missing_logo_paths,
    overlays_to_specs,
    page_filter_error,
    page_text_rule_from_options,
)
from mtpdflogo.application.page_ranges import page_in_ranges, parse_page_ranges
from mtpdflogo.application.page_search import search_pdf_batch, search_pdf_pages
from mtpdflogo.application.positioning import point_to_percent, resolve_overlay_top_left
from mtpdflogo.application.queue_state import (
    blocked_start_message,
    queue_summary_text,
    stamp_report_text,
)
from mtpdflogo.application.rule_assistant import RuleProposal
from mtpdflogo.application.rule_mapper import all_rule_overlays, rule_groups_to_models
from mtpdflogo.application.rule_pipeline import (
    blocking_rule_issues,
    evaluate_rule_group,
    validate_rule_groups,
)
from mtpdflogo.application.text_tokens import (
    THAI_MONTHS,
    TOKENS,
    TextTokens,
    tokens_for_jobs,
)
from mtpdflogo.config import (
    font_directory,
    is_rule_preset,
    load_config,
    load_overlay_preset,
    load_page_filter_options,
    load_preferences,
    load_rule_preset,
    preferences_path,
    save_overlay_preset,
    save_preferences,
    save_rule_preset,
)
from mtpdflogo.config.job_options import load_job
from mtpdflogo.config.logo_files import store_logo
from mtpdflogo.domain.models import OverlayType, Position, PositionMode, StampReport
from mtpdflogo.domain.rules import RuleScope
from mtpdflogo.infrastructure.image_overlay_service import TEXT_RASTER_SCALE, render_image_text
from mtpdflogo.infrastructure.pdf.overlay_service import (
    PageTextRule,
    PdfOverlaySpec,
    render_physical_layer,
    render_text_layer,
)
from mtpdflogo.presentation.ai_dialogs import AiSettingsDialog, RuleAssistantDialog
from mtpdflogo.presentation.near_words_dialog import NearWordsDialog
from mtpdflogo.presentation.page_range_combo import CUSTOM_PAGES, PageRangeCombo
from mtpdflogo.presentation.preview_cache import PreviewCache, file_version
from mtpdflogo.presentation.progress_delegate import (
    FileNameDelegate,
    ProgressDelegate,
    StatusDelegate,
)
from mtpdflogo.presentation.qt_export_worker import ExportWorker
from mtpdflogo.presentation.resize_handle import OverlayResizeHandle
from mtpdflogo.presentation.wheel_guard import WheelGuard

_COUNTED_AT_ONCE = 20  # Queue rows whose PDF is opened immediately to show its page count.

PAGE_RANGE_HELP = (
    "เว้นว่าง = ทุกหน้า\n"
    "1-3,5 = หน้า 1 ถึง 3 และหน้า 5\n"
    "10- = ตั้งแต่หน้า 10 เป็นต้นไป\n"
    "last = หน้าสุดท้าย, last-1 = รองสุดท้าย, last-2-last = สามหน้าท้าย\n"
    "!1 = ยกเว้นหน้าแรก, !last = ยกเว้นหน้าสุดท้าย"
)


NEAR_WORDS_HELP = (
    "หาคำที่สะกดเกือบตรงกับคำค้นใน PDF ทุกไฟล์ใน Queue (หรือไฟล์ที่เปิดอยู่)\n"
    "แล้วเลือกเองว่าคำไหนให้นับรวม ทำในเครื่องทั้งหมด"
)


class RangeSlider(QWidget):
    """Small native-palette range slider for integer min/max settings."""

    rangeChanged = Signal(int, int)

    def __init__(
        self,
        minimum: int,
        maximum: int,
        lower: int,
        upper: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._minimum = minimum
        self._maximum = maximum
        self._lower = max(minimum, min(lower, maximum))
        self._upper = max(self._lower, min(upper, maximum))
        self._active_handle: str | None = None
        self.setMinimumHeight(28)
        self.setMinimumWidth(180)
        self.setMouseTracking(True)

    def lowerValue(self) -> int:
        return self._lower

    def upperValue(self) -> int:
        return self._upper

    def setValues(self, lower: int, upper: int) -> None:
        lower = max(self._minimum, min(lower, self._maximum))
        upper = max(lower, min(upper, self._maximum))
        if lower == self._lower and upper == self._upper:
            return
        self._lower = lower
        self._upper = upper
        self.update()
        self.rangeChanged.emit(self._lower, self._upper)

    def setLowerValue(self, value: int) -> None:
        self.setValues(value, self._upper)

    def setUpperValue(self, value: int) -> None:
        self.setValues(self._lower, value)

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        groove = self._groove_rect()
        palette = self.palette()
        disabled = not self.isEnabled()
        base_color = palette.mid().color()
        highlight = palette.highlight().color()
        handle_color = palette.button().color()
        if disabled:
            highlight = palette.mid().color()
            handle_color = palette.window().color()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(base_color)
        painter.drawRoundedRect(groove, 3, 3)
        lower_x = self._value_to_x(self._lower)
        upper_x = self._value_to_x(self._upper)
        selected = QRect(lower_x, groove.y(), max(1, upper_x - lower_x), groove.height())
        painter.setBrush(highlight)
        painter.drawRoundedRect(selected, 3, 3)
        painter.setBrush(handle_color)
        painter.setPen(palette.dark().color())
        radius = 7
        center_y = groove.center().y()
        painter.drawEllipse(lower_x - radius, center_y - radius, radius * 2, radius * 2)
        painter.drawEllipse(upper_x - radius, center_y - radius, radius * 2, radius * 2)

    def mousePressEvent(self, event: Any) -> None:
        if not self.isEnabled():
            return
        value = self._x_to_value(event.position().x())
        lower_distance = abs(value - self._lower)
        upper_distance = abs(value - self._upper)
        self._active_handle = "lower" if lower_distance <= upper_distance else "upper"
        self._move_active_handle(value)

    def mouseMoveEvent(self, event: Any) -> None:
        if self._active_handle is None or not self.isEnabled():
            return
        self._move_active_handle(self._x_to_value(event.position().x()))

    def mouseReleaseEvent(self, _event: Any) -> None:
        self._active_handle = None

    def _move_active_handle(self, value: int) -> None:
        if self._active_handle == "lower":
            self.setLowerValue(value)
        elif self._active_handle == "upper":
            self.setUpperValue(value)

    def _groove_rect(self) -> QRect:
        margin = 14
        return QRect(margin, self.height() // 2 - 3, max(1, self.width() - margin * 2), 6)

    def _value_to_x(self, value: int) -> int:
        groove = self._groove_rect()
        span = max(1, self._maximum - self._minimum)
        return groove.left() + round((value - self._minimum) / span * groove.width())

    def _x_to_value(self, x_position: float) -> int:
        groove = self._groove_rect()
        ratio = (x_position - groove.left()) / max(1, groove.width())
        ratio = max(0.0, min(1.0, ratio))
        return self._minimum + round(ratio * (self._maximum - self._minimum))


_FINAL_STATUSES = frozenset({"Completed", "Failed", "Cancelled"})
_RULES_REPLACE_FILTER = "ใช้ Rule Group อยู่ (แท็บ เงื่อนไข) — ตัวกรองหน้านี้จึงไม่มีผล"
_PDF_PREVIEW_SCALE = 1.25  # Preview pixels per PDF point.


def _version_text() -> str:
    year, month, day = __updated__.split("-")
    updated = f"{int(day)} {THAI_MONTHS[int(month) - 1]} {int(year) + 543}"
    return f"เวอร์ชัน {__version__} · อัปเดต {updated}"


class DraggablePixmapItem(QGraphicsPixmapItem):
    """Preview layer that reports its final dropped position."""

    def __init__(self, pixmap: QPixmap, overlay_id: str, owner: MainWindow) -> None:
        super().__init__(pixmap)
        self.overlay_id = overlay_id
        self.owner = owner
        self._press_pos = self.pos()
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def grab_anywhere(self) -> None:
        """Let the gaps between letters be dragged too, not only the drawn strokes."""
        self.setShapeMode(QGraphicsPixmapItem.ShapeMode.BoundingRectShape)

    def mousePressEvent(self, event: Any) -> None:
        self._press_pos = self.pos()
        self.owner._select_overlay_from_preview(self.overlay_id)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        super().mouseReleaseEvent(event)
        if (self.pos() - self._press_pos).manhattanLength() >= 2:
            self.owner._preview_item_dropped(self.overlay_id, self)


class PreviewGraphicsView(QGraphicsView):
    """Preview view with Ctrl+wheel zoom while keeping normal scroll behavior."""

    def __init__(self, scene: QGraphicsScene, owner: MainWindow) -> None:
        super().__init__(scene)
        self.owner = owner

    def wheelEvent(self, event: Any) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y() > 0:
                self.owner._zoom_preview_in()
            else:
                self.owner._zoom_preview_out()
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(0, self.owner._apply_preview_zoom)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self._document: fitz.Document | None = None
        self._config = load_config()
        self._preferences = load_preferences()
        self._source_path: Path | None = None
        self._pdf_path: Path | None = None
        self._image_path: Path | None = None
        self._input_root: Path | None = None
        self._scene = QGraphicsScene(self)
        self._page_cache = PreviewCache(4)
        self._logo_cache = PreviewCache(4)  # Full-size pictures.
        self._layer_cache = PreviewCache(8)
        self._page_counts: dict[tuple[str, int, int], str] = {}
        self._listed_sources: list[str] = []
        self._uncounted_sources: deque[Path] = deque()
        self._row_by_source: dict[str, int] = {}
        self._summary_outdated = False
        self._summary_timer = QTimer(self)
        self._summary_timer.setSingleShot(True)
        self._summary_timer.timeout.connect(self._update_outdated_summary)
        self._count_timer = QTimer(self)
        self._count_timer.timeout.connect(self._count_queued_pages)
        self._overlays: list[dict[str, Any]] = []
        self._legacy_overlays = self._overlays
        self._rule_groups: list[dict[str, Any]] = []
        self._active_rule_group_id: str | None = None
        self._active_rule_branch_id: str | None = None
        self._active_condition_id: str | None = None
        self._updating_rules = False
        self._pending_batch_jobs: list[tuple[Path, Path]] = []
        self._last_export_jobs: list[tuple[Path, Path]] = []
        self._export_started_at: float | None = None
        self._batch_readiness_reason = "missing_jobs"
        self._batch_block_detail: str | None = None
        self._finished_state: Any = None  # Settings used by the last run.
        self._finished_summary: str | None = None  # Set until the queue or settings change.
        self._skipped_stamped_count = 0
        self._page_filter_words: tuple[str, ...] = ()
        self._stamp_reports: dict[str, StampReport] = {}
        self._document_text: str | None = None
        self._settings_file: Path | None = None  # The file that Ctrl+S writes.
        self._saved_state: Any = None  # Settings as last saved or loaded.
        self._job_input_folder = ""
        self._preview_bakes_overlays = True
        self._preview_zoom = 1.0
        self._last_numbers: dict[Path, int] = {}  # Running numbers of the last run.
        self._preview_page_index = 0
        self._updating_properties = False
        self._thread: QThread | None = None
        self._worker: ExportWorker | None = None
        self._stop_requested = False
        self._idle_controls: list[Any] = []
        self.setWindowTitle("MTPDFLogo — PDF Overlay Studio")
        self.resize(1500, 900)
        self._build_ui()
        # Delete acts only on the list that has focus, never on a layer in another tab.
        for target, handler in (
            (self.overlay_list, self._delete_selected),
            (self.preview, self._delete_selected),
            (self.queue_table, self._remove_queue_rows),
        ):
            shortcut = QShortcut(QKeySequence("Delete"), target)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(handler)
        self._wheel_guard = WheelGuard(self)
        self.setAcceptDrops(True)
        for child in (*self.findChildren(QAbstractScrollArea), *self.findChildren(QLineEdit)):
            # Files dropped anywhere belong to the window, not to the field under the mouse.
            child.setAcceptDrops(False)
            if isinstance(child, QAbstractScrollArea):
                child.viewport().setAcceptDrops(False)
        self.batch_output_folder.textChanged.connect(self._update_settings_title)
        for control in (self.recursive_input, self.preserve_structure):
            control.toggled.connect(self._update_settings_title)
        self.max_depth.valueChanged.connect(self._update_settings_title)
        self._sync_rule_fields()
        self._refresh_preview()
        self._update_pipeline()

    def _build_ui(self) -> None:
        toolbar = QToolBar("Main toolbar", self)
        toolbar.setObjectName("mainToolbar")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        action = toolbar.addAction("เลือกไฟล์")
        self._idle_controls.append(action)
        action.setToolTip("เลือก PDF/รูปภาพ หนึ่งไฟล์หรือหลายไฟล์")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        action.triggered.connect(self._select_input_files)
        action = toolbar.addAction("เลือกโฟลเดอร์ต้นทาง")
        self._idle_controls.append(action)
        action.setToolTip("โหลด PDF/รูปภาพ จากโฟลเดอร์ต้นทาง")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        action.triggered.connect(self._choose_batch_input_folder)
        action = toolbar.addAction("เพิ่ม Text")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView))
        action.triggered.connect(lambda: self._add_overlay(OverlayType.TEXT))
        action = toolbar.addAction("เพิ่ม Logo")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon))
        action.triggered.connect(lambda: self._add_overlay(OverlayType.IMAGE))
        action = toolbar.addAction("เพิ่ม Text+Logo")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogContentsView))
        action.triggered.connect(self._add_text_and_logo)
        toolbar.addSeparator()
        action = toolbar.addAction("บันทึก Settings")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        action.setShortcut(QKeySequence.StandardKey.Save)
        action.setToolTip("บันทึกทับชุดที่เปิดอยู่ (Ctrl+S) ครั้งแรกจะถามชื่อไฟล์")
        action.triggered.connect(lambda: self._save_overlay_settings())
        action = toolbar.addAction("บันทึก Settings เป็น...")
        action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        action.triggered.connect(lambda: self._save_overlay_settings(save_as=True))
        action = toolbar.addAction("โหลด Settings")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        action.setShortcut(QKeySequence.StandardKey.Open)
        action.setToolTip("เปิดชุดที่บันทึกไว้ (Ctrl+O)")
        action.triggered.connect(self._load_overlay_settings)
        action = toolbar.addAction("บันทึก Default")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        action.triggered.connect(self._save_default_overlay_settings)
        action = toolbar.addAction("โหลด Default")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
        action.triggered.connect(self._load_default_overlay_settings)
        self.recent_settings = QComboBox()
        self.recent_settings.setMinimumWidth(180)
        self.recent_settings.setMaxVisibleItems(12)
        self.recent_settings.setToolTip("เปิดชุด Settings ที่เพิ่งใช้ล่าสุด")
        self.recent_settings.activated.connect(self._load_recent_overlay_settings)
        toolbar.addWidget(self.recent_settings)
        self._update_recent_settings_control()
        toolbar.addSeparator()
        action = toolbar.addAction("Export ไฟล์ปัจจุบัน")
        self._idle_controls.append(action)
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogApplyButton))
        action.triggered.connect(self._export_single)
        self.start_batch_action = toolbar.addAction("▶ เริ่ม Batch")
        self.start_batch_action.setEnabled(False)
        self.start_batch_action.setToolTip("เริ่มไม่ได้: ยังไม่มีไฟล์ใน queue")
        self.start_batch_action.setStatusTip("เริ่มไม่ได้: ยังไม่มีไฟล์ใน queue")
        self.start_batch_action.triggered.connect(self._start_pending_batch)
        self.cancel_action = toolbar.addAction("หยุด Batch")
        self.cancel_action.setToolTip("หยุดรับงานใหม่ และรอไฟล์ที่กำลังทำอยู่จบอย่างปลอดภัย")
        self.cancel_action.setEnabled(False)
        self.cancel_action.triggered.connect(self._cancel_export)
        toolbar.addSeparator()
        action = toolbar.addAction("About Dev")
        action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation))
        action.triggered.connect(self._show_about_dev)

        self.canvas_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.canvas_splitter.setObjectName("canvasSplitter")
        self.canvas_splitter.addWidget(self._build_overlay_panel())
        self.canvas_splitter.addWidget(self._build_preview_panel())
        self.canvas_splitter.addWidget(self._build_properties_panel())
        self.canvas_splitter.setStretchFactor(0, 0)
        self.canvas_splitter.setStretchFactor(1, 6)
        self.canvas_splitter.setStretchFactor(2, 0)
        self.canvas_splitter.setSizes([260, 1080, 320])
        self._make_splitter_discoverable(self.canvas_splitter)
        self.canvas_splitter.setCollapsible(0, True)
        self.canvas_splitter.setCollapsible(2, True)
        self.main_tabs = QTabWidget()
        self.main_tabs.setObjectName("mainWorkspaceTabs")
        self.main_tabs.addTab(self.canvas_splitter, "ออกแบบลายน้ำ")
        self.main_tabs.addTab(self._build_queue_panel(), "ไฟล์และการประมวลผล")
        self.main_tabs.addTab(self._build_results_panel(), "ผลลัพธ์")
        self.main_tabs.currentChanged.connect(lambda _index: self._apply_preview_zoom())
        view_menu = self.menuBar().addMenu("มุมมอง")
        view_menu.addAction("แสดง/ซ่อนรายการลายน้ำ", lambda: self._toggle_canvas_panel(0))
        view_menu.addAction("แสดง/ซ่อนคุณสมบัติ", lambda: self._toggle_canvas_panel(2))
        view_menu.addAction("คืนค่าเค้าโครง", self._reset_layout)
        settings_menu = self.menuBar().addMenu("การตั้งค่า")
        # Keep frequent actions readable; less frequent actions remain in the menu.
        for toolbar_action in list(toolbar.actions()):
            if toolbar_action.text() in {
                "เพิ่ม Text", "เพิ่ม Logo", "เพิ่ม Text+Logo", "บันทึก Default",
                "บันทึก Settings เป็น...",
                "โหลด Default", "Export ไฟล์ปัจจุบัน", "เลือกโฟลเดอร์ต้นทาง",
            }:
                settings_menu.addAction(toolbar_action)
                toolbar.removeAction(toolbar_action)
        settings_menu.addSeparator()
        startup_menu = settings_menu.addMenu("เมื่อเปิดโปรแกรม")
        startup_group = QActionGroup(self)
        self.startup_actions: dict[str, QAction] = {}
        for mode, label in (
            ("last", "เปิด Settings ล่าสุด"),
            ("default", "เปิด Default Settings"),
            ("none", "เริ่มจากหน้าว่าง"),
        ):
            choice = startup_menu.addAction(label)
            choice.setCheckable(True)
            choice.setChecked(self._preferences.startup_settings == mode)
            choice.triggered.connect(lambda _checked, mode=mode: self._set_startup_mode(mode))
            startup_group.addAction(choice)
            self.startup_actions[mode] = choice
        settings_menu.addAction("ตั้งค่า OpenRouter (AI)...", self._open_ai_settings)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._update_ai_controls()
        central = QWidget()
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(10, 8, 10, 10)
        central_layout.setSpacing(8)
        central_layout.addWidget(self._build_pipeline_panel())
        central_layout.addWidget(self.main_tabs, 1)
        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar(self))
        self.version_label = QLabel(_version_text())
        self.preferences_warning = QLabel("จำค่าตั้งไม่ได้: โฟลเดอร์โปรแกรมเขียนไม่ได้")
        self.preferences_warning.hide()
        self.statusBar().addPermanentWidget(self.preferences_warning)
        self.statusBar().addPermanentWidget(self.version_label)
        self.statusBar().showMessage(
            "พร้อมใช้งาน — เลือก PDF/Image File(s) เพื่อเริ่ม; ลากเส้นแบ่งเพื่อปรับขนาด panel"
        )
        for key, splitter in (("canvas", self.canvas_splitter), ("batch", self.batch_splitter)):
            state = self._preferences.layout.get(key)
            if state:
                splitter.restoreState(QByteArray.fromHex(state.encode("ascii", errors="ignore")))
        geometry = self._preferences.layout.get("geometry")
        if geometry:
            self.restoreGeometry(QByteArray.fromHex(geometry.encode("ascii", errors="ignore")))
        available = self.screen().availableGeometry()
        self.resize(min(self.width(), available.width()), min(self.height(), available.height()))
        if not available.contains(self.frameGeometry().center()):
            self.move(available.topLeft())

    def _toggle_canvas_panel(self, index: int) -> None:
        panel = self.canvas_splitter.widget(index)
        panel.setVisible(panel.isHidden())

    def _reset_layout(self) -> None:
        for index in (0, 2):
            self.canvas_splitter.widget(index).show()
        self.canvas_splitter.setSizes([240, 950, 320])
        self.batch_splitter.setSizes([420, 1000])
        self._fit_preview()

    def _build_pipeline_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("pipelinePanel")
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)
        self.pipeline_labels: list[QLabel] = []
        steps = [
            ("1", "เลือกไฟล์/โฟลเดอร์"),
            ("2", "ตั้ง Rules/Layers"),
            ("3", "ตั้ง Output"),
            ("4", "เริ่ม Batch"),
            ("5", "ตรวจ Output"),
        ]
        for number, text in steps:
            label = QLabel(f"{number}  {text}")
            label.setObjectName("pipelineStep")
            layout.addWidget(label)
            self.pipeline_labels.append(label)
        layout.addStretch()
        self.pipeline_summary = QLabel("รอเลือกไฟล์")
        self.pipeline_summary.setObjectName("pipelineSummary")
        layout.addWidget(self.pipeline_summary)
        return panel

    def _update_pipeline(self, summary: str | None = None) -> None:
        if not hasattr(self, "pipeline_labels"):
            return
        has_pdf = self.queue_table.rowCount() > 0 or self._source_path is not None
        has_overlay = self._has_effective_overlay()
        has_output = bool(self.batch_output_folder.text().strip())
        is_running = self._export_busy()
        has_output_preview = self._finished_summary is not None or (
            self._source_path is not None and not self._preview_bakes_overlays
        )
        done_states = [
            has_pdf,
            has_overlay,
            has_output,
            is_running or has_output_preview,
            has_output_preview,
        ]
        if is_running:
            active_index = 3
        elif has_output_preview:
            active_index = 4
        elif not has_pdf:
            active_index = 0
        elif not has_overlay:
            active_index = 1
        elif not has_output:
            active_index = 2
        else:
            active_index = 3
        for index, label in enumerate(self.pipeline_labels):
            is_active = index == active_index
            font = label.font()
            font.setBold(is_active)
            label.setFont(font)
            label.setEnabled(is_active or done_states[index])
            if done_states[index] and not is_active:
                label.setToolTip("ขั้นตอนนี้พร้อมแล้ว")
            elif is_active:
                label.setToolTip("ขั้นตอนปัจจุบัน")
            else:
                label.setToolTip("ยังรอข้อมูลก่อนหน้า")
        if summary is None:
            if is_running:
                summary = "กำลังหยุด Batch" if self._stop_requested else "กำลังประมวลผล"
            elif has_output_preview:
                summary = self._finished_summary or "เสร็จแล้ว พร้อมตรวจ Output"
            elif has_pdf and has_overlay and has_output:
                summary = self._batch_block_detail or blocked_start_message(
                    self._batch_readiness_reason
                )
            elif has_pdf and has_overlay:
                summary = "รอ Output Folder"
            elif has_pdf:
                summary = "รอตั้ง Text/Logo"
            else:
                summary = "รอเลือกไฟล์"
        self.pipeline_summary.setText(summary)

    def _update_preview_files(self) -> None:
        """Refill the file list only when the queue changed; progress never changes it."""
        if not hasattr(self, "preview_file"):
            return
        sources = [
            self.queue_table.item(row, 1).data(Qt.ItemDataRole.UserRole)
            for row in range(self.queue_table.rowCount())
        ]
        self.preview_file.blockSignals(True)
        if sources != self._listed_sources:
            self._listed_sources = sources
            self.preview_file.clear()
            for source in sources:
                self.preview_file.addItem(Path(source).name, source)
        # Name the file that is really on screen, or none if it left the queue.
        self._sync_preview_file()
        self.preview_file.blockSignals(False)

    def _update_queue_summary(self) -> None:
        if not hasattr(self, "queue_summary"):
            return
        total = self.queue_table.rowCount()
        if hasattr(self, "main_tabs") and self.main_tabs.count() > 1:
            self.main_tabs.setTabText(1, f"ไฟล์และการประมวลผล ({total})")
        skipped_note = (
            f" | ข้ามไฟล์ที่ประทับแล้ว {self._skipped_stamped_count} ไฟล์ "
            "(ถ้าต้องการใช้ ให้เพิ่มด้วยปุ่ม เลือกไฟล์)"
            if self._skipped_stamped_count
            else ""
        )
        if total == 0:
            self.queue_summary.setText("ยังไม่มีไฟล์ใน queue" + skipped_note)
            return
        statuses: dict[str, int] = {}
        for row in range(total):
            status_item = self.queue_table.item(row, 5)
            status = status_item.text() if status_item else "Pending"
            statuses[status] = statuses.get(status, 0) + 1
        workers = self.worker_count.value() if hasattr(self, "worker_count") else 1
        self.queue_summary.setText(
            queue_summary_text(
                total=total,
                statuses=statuses,
                output_ready=bool(self._pending_batch_jobs)
                and self.start_batch_action.isEnabled(),
                workers=workers,
                detail=self._batch_block_detail,
                readiness_reason=self._batch_readiness_reason,
            )
            + skipped_note
        )

    @staticmethod
    def _max_worker_limit() -> int:
        return max(1, min(os.cpu_count() or 2, 16))

    @staticmethod
    def _make_splitter_discoverable(splitter: QSplitter) -> None:
        """Make resizable panes discoverable without replacing the OS theme."""
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(8)
        splitter.setOpaqueResize(True)
        splitter.setStyleSheet(
            """
            QSplitter::handle {
                background-color: transparent;
                border: 1px solid palette(midlight);
            }
            QSplitter::handle:hover {
                background-color: palette(midlight);
                border-color: palette(highlight);
            }
            """
        )
        cursor = (
            Qt.CursorShape.SizeHorCursor
            if splitter.orientation() == Qt.Orientation.Horizontal
            else Qt.CursorShape.SizeVerCursor
        )
        tooltip = "ลากเพื่อปรับขนาด panel"
        for index in range(1, splitter.count()):
            handle = splitter.handle(index)
            handle.setCursor(cursor)
            handle.setToolTip(tooltip)

    def _build_queue_panel(self) -> QWidget:
        panel = QWidget()
        panel.setMinimumHeight(280)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        header = QHBoxLayout()
        title = QLabel("Batch Workspace — เลือกไฟล์ ตั้งค่า แล้วเริ่มประมวลผล")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        settings_panel = QWidget()
        settings_layout = QVBoxLayout(settings_panel)
        settings_layout.setContentsMargins(8, 8, 8, 8)
        settings_layout.setSpacing(6)
        settings_title = QLabel("ตั้งค่างาน")
        settings_title.setObjectName("sectionTitle")
        settings_layout.addWidget(settings_title)
        self.batch_tabs = QTabWidget()
        self.batch_tabs.setObjectName("batchWorkspaceTabs")
        self.batch_tabs.addTab(self._build_file_output_tab(), "ไฟล์และปลายทาง")
        self.batch_tabs.addTab(self._build_search_tab(), "Search / ช่วงหน้า")
        self.batch_tabs.addTab(self._build_processing_tab(), "Processing")
        settings_layout.addWidget(self.batch_tabs, 1)

        queue_panel = QWidget()
        queue_layout = QVBoxLayout(queue_panel)
        queue_layout.setContentsMargins(8, 8, 8, 8)
        queue_layout.setSpacing(6)
        queue_header = QHBoxLayout()
        queue_title = QLabel("Queue Monitor")
        queue_title.setObjectName("sectionTitle")
        queue_header.addWidget(queue_title)
        queue_header.addStretch()
        remove = QPushButton("ลบรายการที่เลือก")
        remove.clicked.connect(self._remove_queue_rows)
        clear = QPushButton("ล้าง Queue")
        self._idle_controls.extend([remove, clear, self.batch_tabs])
        clear.clicked.connect(self._clear_queue)
        show_error = QPushButton("ดู Error")
        show_error.setToolTip("เปิดรายละเอียด Error ของรายการที่เลือก")
        show_error.clicked.connect(self._show_selected_queue_error)
        queue_header.addWidget(show_error)
        queue_header.addWidget(remove)
        queue_header.addWidget(clear)
        queue_layout.addLayout(queue_header)

        self.queue_summary = QLabel("ยังไม่มีไฟล์ใน queue")
        queue_layout.addWidget(self.queue_summary)
        self.batch_progress = QProgressBar()
        self.batch_progress.setRange(0, 100)
        self.batch_progress.setValue(0)
        self.batch_progress.setFormat("ยังไม่ได้เริ่ม")
        self.batch_progress.setToolTip("Progress รวมของ Batch")
        queue_layout.addWidget(self.batch_progress)
        self.queue_table = QTableWidget(0, 7)
        self.queue_table.setItemDelegateForColumn(4, ProgressDelegate(self.queue_table))
        self.queue_table.setHorizontalHeaderLabels(
            ["#", "Input File", "หน้า", "Output File", "Progress", "Status", "Error"]
        )
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.queue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue_table.setAlternatingRowColors(True)
        # Wrapping breaks a path at its first separator and hides the file name.
        self.queue_table.setWordWrap(False)
        self.queue_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.queue_table.setMinimumHeight(200)
        self.queue_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.queue_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.queue_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.queue_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.queue_table.doubleClicked.connect(lambda _index: self._show_selected_queue_error())
        header_view = self.queue_table.horizontalHeader()
        header_view.setStretchLastSection(False)
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.queue_table.verticalHeader().hide()  # The "#" column already numbers the rows.
        self.queue_table.setItemDelegateForColumn(3, FileNameDelegate(self.queue_table))
        self.queue_table.setItemDelegateForColumn(5, StatusDelegate(self.queue_table))
        header_view.setMinimumSectionSize(40)
        # Names and errors share the free width so Status is visible on a laptop screen.
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.queue_table.setColumnWidth(0, 40)
        self.queue_table.setColumnWidth(2, 60)
        self.queue_table.setColumnWidth(4, 110)
        self.queue_table.setColumnWidth(5, 80)
        queue_layout.addWidget(self.queue_table, 1)

        self.batch_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.batch_splitter.setObjectName("batchSplitter")
        self.batch_splitter.addWidget(settings_panel)
        self.batch_splitter.addWidget(queue_panel)
        self.batch_splitter.setStretchFactor(0, 0)
        self.batch_splitter.setStretchFactor(1, 1)
        self.batch_splitter.setSizes([420, 1000])
        self._make_splitter_discoverable(self.batch_splitter)
        layout.addWidget(self.batch_splitter, 1)
        footer = QHBoxLayout()
        self.readiness_label = QLabel()
        self.readiness_label.setWordWrap(True)
        footer.addWidget(self.readiness_label, 1)
        for action in (self.start_batch_action, self.cancel_action):
            button = QToolButton()
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setDefaultAction(action)
            footer.addWidget(button)
        self.start_batch_action.changed.connect(
            lambda: self.readiness_label.setText(self.start_batch_action.toolTip())
        )
        self.readiness_label.setText(self.start_batch_action.toolTip())
        layout.addLayout(footer)
        return panel

    def _build_results_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.results_summary = QLabel("ยังไม่มีผลลัพธ์ — เริ่มประมวลผลจากแท็บไฟล์และการประมวลผล")
        self.results_summary.setWordWrap(True)
        layout.addWidget(self.results_summary)
        self.results_table = QTableWidget(0, 3)
        self.results_table.setHorizontalHeaderLabels(["ไฟล์ผลลัพธ์", "สถานะ", "รายละเอียด"])
        self.results_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results_table.setWordWrap(False)
        self.results_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.results_table.setItemDelegateForColumn(0, FileNameDelegate(self.results_table))
        self.results_table.setItemDelegateForColumn(1, StatusDelegate(self.results_table))
        results_header = self.results_table.horizontalHeader()
        results_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        results_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.results_table, 1)
        buttons = QHBoxLayout()
        for title, callback in (
            ("เปิดไฟล์", lambda: self._open_result(False)),
            ("เปิดโฟลเดอร์", lambda: self._open_result(True)),
            ("ดูข้อผิดพลาด", self._show_result_error),
            ("ลองใหม่เฉพาะรายการที่ล้มเหลว", self._retry_failed_results),
        ):
            button = QPushButton(title)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)
        return panel

    def _capture_results(self, message: str) -> None:
        elapsed = monotonic() - self._export_started_at if self._export_started_at else 0
        self.results_summary.setText(f"{message} • เวลา {elapsed:.1f} วินาที")
        self.results_table.setRowCount(len(self._last_export_jobs))
        for index, (source, destination) in enumerate(self._last_export_jobs):
            row = self._queue_row_for_source(str(source))
            status = self.queue_table.item(row, 5).text() if row is not None else "Unknown"
            detail = self.queue_table.item(row, 6).text() if row is not None else ""
            report = self._stamp_reports.get(str(source))
            if not detail and report is not None:
                detail = stamp_report_text(report)
            for column, value in enumerate((str(destination), status, detail)):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                item.setData(Qt.ItemDataRole.UserRole, str(source))
                self.results_table.setItem(index, column, item)

    def _open_result(self, folder: bool) -> None:
        row = self.results_table.currentRow()
        if row < 0:
            return
        path = Path(self.results_table.item(row, 0).text())
        if folder:
            path = path.parent
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.statusBar().showMessage("ไม่พบไฟล์ผลลัพธ์หรือโฟลเดอร์นี้")

    def _show_result_error(self) -> None:
        row = self.results_table.currentRow()
        if row >= 0:
            QMessageBox.information(
                self, "รายละเอียดผลลัพธ์",
                self.results_table.item(row, 2).text() or "ไม่มีข้อผิดพลาด",
            )

    def _retry_failed_results(self) -> None:
        if self._export_busy():
            return
        failed = {
            Path(self.results_table.item(row, 0).data(Qt.ItemDataRole.UserRole)): Path(
                self.results_table.item(row, 0).text()
            )
            for row in range(self.results_table.rowCount())
            if self.results_table.item(row, 1).text() == "Failed"
        }
        if not failed:
            self.statusBar().showMessage("ไม่มีรายการที่ล้มเหลวให้ลองใหม่")
            return
        output_text = self.batch_output_folder.text().strip()
        output = Path(output_text).resolve() if output_text else None
        if output is not None and not self._is_valid_output_folder(output):
            output = None
        for source, previous in failed.items():
            if self._queue_row_for_source(str(source)) is None:  # The queue was cleared.
                keep = output is None or previous.is_relative_to(output)  # Also its subfolder.
                self._insert_queue_row(
                    source, previous if keep else self._destination_for(source, output)[1]
                )
        self._refresh_batch_readiness()
        # The queue holds the destinations for the output folder now on screen.
        jobs = [job for job in self._queue_jobs_from_table() if job[0] in failed]
        if not jobs:
            self.statusBar().showMessage("ลองใหม่ไม่ได้: เลือก Output Folder ก่อน")
            return
        self._commit_rule_edits()
        self.main_tabs.setCurrentIndex(1)
        self._start_export(jobs, self._last_numbers)  # A retried file keeps its number.

    def _build_file_output_tab(self) -> QWidget:
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(8, 8, 8, 8)
        container_layout.setSpacing(8)
        input_group = QGroupBox("Input — ไฟล์ต้นทาง")
        input_row = QVBoxLayout(input_group)
        self.batch_input_folder = QLineEdit(
            str(self._preferences.pdf_folder) if self._preferences.pdf_folder else ""
        )
        self.batch_input_folder.setMinimumWidth(280)
        self.batch_input_folder.setPlaceholderText("เลือกหรือวาง Folder ต้นทาง")
        browse_input = QPushButton("เลือก Folder...")
        browse_input.clicked.connect(self._choose_batch_input_folder)
        load_folder = QPushButton("โหลดจาก Folder")
        load_folder.clicked.connect(self._load_input_folder_files)
        input_row.addWidget(self.batch_input_folder)
        input_buttons = QHBoxLayout()
        input_buttons.addWidget(browse_input)
        input_buttons.addWidget(load_folder)
        input_row.addLayout(input_buttons)
        container_layout.addWidget(input_group)
        output_group = QGroupBox("Output — โฟลเดอร์ปลายทาง")
        output_row = QVBoxLayout(output_group)
        self.batch_output_folder = QLineEdit(
            str(self._preferences.output_folder) if self._preferences.output_folder else ""
        )
        self.batch_output_folder.setMinimumWidth(280)
        self.batch_output_folder.setPlaceholderText("เลือกหรือวาง Folder ปลายทาง")
        self.batch_output_folder.editingFinished.connect(self._batch_output_text_changed)
        browse_output = QPushButton("เลือก Folder...")
        browse_output.clicked.connect(self._choose_batch_output)
        self.open_output_folder_button = QPushButton("เปิด Folder")
        self.open_output_folder_button.clicked.connect(self._open_output_folder_manual)
        output_row.addWidget(self.batch_output_folder)
        output_buttons = QHBoxLayout()
        output_buttons.addWidget(browse_output)
        output_buttons.addWidget(self.open_output_folder_button)
        output_row.addLayout(output_buttons)
        self._update_output_folder_button()
        container_layout.addWidget(output_group)

        folder_options = QGroupBox("Folder Options — เมื่อโหลดจากโฟลเดอร์")
        folder_row = QVBoxLayout(folder_options)
        self.recursive_input = QCheckBox("Recursive")
        self.recursive_input.setChecked(True)
        self.recursive_input.toggled.connect(self._recursive_toggled)
        self.max_depth = QSpinBox()
        self.max_depth.setRange(0, 50)
        self.max_depth.setValue(10)
        self.max_depth.setToolTip("0 = เฉพาะ folder นี้, 1 = ลงไป 1 ชั้น")
        self.max_depth.setEnabled(self.recursive_input.isChecked())
        self.max_depth_slider = QSlider(Qt.Orientation.Horizontal)
        self.max_depth_slider.setRange(0, 50)
        self.max_depth_slider.setValue(self.max_depth.value())
        self.max_depth_slider.setToolTip(self.max_depth.toolTip())
        self.max_depth_slider.setEnabled(self.recursive_input.isChecked())
        self.max_depth.valueChanged.connect(self.max_depth_slider.setValue)
        self.max_depth_slider.valueChanged.connect(self.max_depth.setValue)
        self.preserve_structure = QCheckBox("รักษาโครงสร้าง")
        self.preserve_structure.setChecked(self._config.preserve_subfolders)
        self.preserve_structure.toggled.connect(self._batch_output_text_changed)
        folder_row.addWidget(self.recursive_input)
        depth_row = QHBoxLayout()
        depth_row.addWidget(QLabel("ลึกไม่เกิน"))
        depth_row.addWidget(self.max_depth_slider, 1)
        self.max_depth.setMaximumWidth(70)
        depth_row.addWidget(self.max_depth)
        depth_row.addWidget(QLabel("ชั้น"))
        folder_row.addLayout(depth_row)
        folder_row.addWidget(self.preserve_structure)
        folder_row.addStretch()
        container_layout.addWidget(folder_options)
        return self._scrollable_tab(container, "fileOutputSettingsScroll")

    def _build_search_tab(self) -> QWidget:
        container = QWidget()
        options_layout = QVBoxLayout(container)
        options_layout.setContentsMargins(8, 8, 8, 8)
        options_layout.setSpacing(8)
        search_group = QGroupBox("Search / Page Filter — เลือกหน้าเป้าหมาย")
        search_layout = QVBoxLayout(search_group)
        page_row = QHBoxLayout()
        self.page_choice = PageRangeCombo()
        self.page_choice.setToolTip("ใช้ได้กับเอกสารทุกแบบ รวมถึงไฟล์สแกน โดยไม่ต้องใส่คำค้น")
        self.page_choice.chosen.connect(self._page_choice_selected)
        page_row.addWidget(QLabel("ช่วงหน้าที่ใช้"))
        page_row.addWidget(self.page_choice, 1)
        self.page_filter_ai_button = QPushButton("ตั้งเงื่อนไขด้วย AI...")
        self.page_filter_ai_button.clicked.connect(self._open_rule_assistant)
        search_layout.addLayout(page_row)
        search_layout.addWidget(self.page_filter_ai_button)
        first_row = QVBoxLayout()
        self.page_filter_enabled = QCheckBox("กรองหน้าด้วยคำค้นหรือช่วงหน้า")
        self.page_filter_enabled.setToolTip(
            "ใช้ text layer ของ PDF ไม่ใช่ OCR; ถ้า PDF เป็นสแกนล้วนอาจค้นไม่พบ"
        )
        self.page_filter_enabled.toggled.connect(self._page_filter_changed)
        self.page_filter_keyword = QLineEdit()
        self.page_filter_keyword.setPlaceholderText("เช่น จำนวนเงิน หรือ regex")
        self.page_filter_keyword.textChanged.connect(self._page_filter_keyword_changed)
        self.page_filter_regex = QCheckBox("Regex")
        self.page_filter_regex.toggled.connect(self._page_filter_changed)
        first_row.addWidget(self.page_filter_enabled)
        first_row.addWidget(self.page_filter_keyword, 1)
        first_row.addWidget(self.page_filter_regex)
        search_layout.addLayout(first_row)

        second_row = QHBoxLayout()
        self.page_filter_ranges = QLineEdit()
        self.page_filter_ranges.setPlaceholderText("ช่วงหน้า เช่น 1-3,5,10-")
        self.page_filter_ranges.setToolTip(PAGE_RANGE_HELP)
        self.page_filter_ranges.textChanged.connect(self._page_filter_changed)
        self.page_filter_min = QSpinBox()
        self.page_filter_min.setRange(0, 100)
        self.page_filter_min.setValue(0)
        self.page_filter_min.valueChanged.connect(self._page_filter_min_changed)
        self.page_filter_max = QSpinBox()
        self.page_filter_max.setRange(0, 100)
        self.page_filter_max.setSpecialValueText("ไม่จำกัด")
        self.page_filter_max.setToolTip("0 = ไม่จำกัดจำนวนครั้ง; ค่าบวกคือขอบบนจริง")
        self.page_filter_max.setValue(100)
        self.page_filter_max.valueChanged.connect(self._page_filter_max_changed)
        self.page_filter_range_slider = RangeSlider(
            0,
            100,
            self.page_filter_min.value(),
            self.page_filter_max.value(),
        )
        self.page_filter_range_slider.setToolTip(
            "ลากเพื่อกำหนดช่วง 0–100 ครั้ง; ช่องไม่เกิน 0 = ไม่จำกัด (แถบแสดงถึง 100)"
        )
        self.page_filter_range_slider.rangeChanged.connect(
            self._page_filter_range_slider_changed
        )
        second_row.addWidget(QLabel("กำหนดช่วงเอง"))
        second_row.addWidget(self.page_filter_ranges, 1)
        search_layout.addLayout(second_row)

        occurrence_row = QHBoxLayout()
        occurrence_row.addWidget(QLabel("อย่างน้อย"))
        occurrence_row.addWidget(self.page_filter_min)
        occurrence_row.addWidget(QLabel("ไม่เกิน"))
        occurrence_row.addWidget(self.page_filter_max)
        occurrence_row.addWidget(QLabel("ครั้ง"))
        occurrence_row.addStretch()
        search_layout.addLayout(occurrence_row)
        search_layout.addWidget(self.page_filter_range_slider)

        action_row = QHBoxLayout()
        self.test_page_filter_button = QPushButton("ทดสอบ Search")
        self.test_page_filter_button.setToolTip(
            "ทดสอบกับไฟล์ที่กำลัง preview อยู่ เพื่อดูว่าจะวาง overlay หน้าใด"
        )
        self.test_page_filter_button.clicked.connect(self._test_page_filter_on_current_file)
        self.test_queue_filter_button = QPushButton("ทดสอบทั้ง Queue")
        self.test_queue_filter_button.setToolTip(
            "ค้นหาใน PDF ทุกไฟล์ใน queue ก่อน export จริง; รูปภาพจะถูกข้าม"
        )
        self.test_queue_filter_button.clicked.connect(self._test_page_filter_on_queue)
        action_row.addWidget(self.test_page_filter_button)
        action_row.addWidget(self.test_queue_filter_button)
        action_row.addStretch()
        search_layout.addLayout(action_row)
        self.near_words_button = QPushButton("หาคำใกล้เคียง...")
        self.near_words_button.setToolTip(NEAR_WORDS_HELP)
        self.near_words_button.clicked.connect(self._find_page_filter_near_words)
        search_layout.addWidget(self.near_words_button)
        self.page_filter_words_label = QLabel()
        self.page_filter_words_label.setWordWrap(True)
        search_layout.addWidget(self.page_filter_words_label)

        self.page_filter_result = QLabel("Search ยังไม่ได้ทดสอบ")
        self.page_filter_result.setWordWrap(True)
        search_layout.addWidget(self.page_filter_result)
        options_layout.addWidget(search_group)
        self._page_filter_changed()
        return self._scrollable_tab(container, "searchSettingsScroll")

    def _build_processing_tab(self) -> QWidget:
        container = QWidget()
        setup_row = QHBoxLayout(container)
        setup_row.setContentsMargins(8, 8, 8, 8)
        setup_row.setSpacing(10)
        options_group = QGroupBox("Options — การประมวลผล")
        options_layout = QVBoxLayout(options_group)
        options_row = QVBoxLayout()
        self.worker_count = QSpinBox()
        self.worker_count.setRange(1, self._max_worker_limit())
        self.worker_count.setValue(min(self._config.max_workers, self._max_worker_limit()))
        self.worker_count.setToolTip("จำนวนไฟล์ที่ประมวลผลพร้อมกัน")
        self.worker_count.valueChanged.connect(lambda _value: self._update_queue_summary())
        self.worker_count_slider = QSlider(Qt.Orientation.Horizontal)
        self.worker_count_slider.setRange(1, self._max_worker_limit())
        self.worker_count_slider.setValue(self.worker_count.value())
        self.worker_count_slider.setToolTip("ปรับจำนวนไฟล์ที่ประมวลผลพร้อมกัน")
        self.worker_count.valueChanged.connect(self.worker_count_slider.setValue)
        self.worker_count_slider.valueChanged.connect(self.worker_count.setValue)
        options_row.addWidget(QLabel("Workers"))
        options_row.addWidget(self.worker_count_slider, 1)
        options_row.addWidget(self.worker_count)
        self.overwrite_outputs = QCheckBox("เขียนทับ output เดิม")
        self.overwrite_outputs.setChecked(self._config.overwrite)
        self.overwrite_outputs.toggled.connect(self._refresh_batch_readiness)
        options_row.addWidget(self.overwrite_outputs)
        self.open_output_folder_on_finish = QCheckBox("เปิด Output เมื่อเสร็จ")
        self.open_output_folder_on_finish.setChecked(
            self._preferences.open_output_folder_on_finish
        )
        self.open_output_folder_on_finish.setToolTip(
            "เปิดโฟลเดอร์ปลายทางอัตโนมัติเมื่อ Batch สำเร็จ"
        )
        self.open_output_folder_on_finish.toggled.connect(
            self._open_output_folder_preference_changed
        )
        options_row.addWidget(self.open_output_folder_on_finish)
        options_layout.addLayout(options_row)
        setup_row.addWidget(options_group, 1)
        setup_row.addStretch()
        return self._scrollable_tab(container, "processingSettingsScroll")

    @staticmethod
    def _scrollable_tab(content: QWidget, object_name: str) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setObjectName(object_name)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content.setMinimumHeight(content.sizeHint().height())
        content.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        scroll.setWidget(content)
        return scroll

    def _build_overlay_panel(self) -> QWidget:
        panel = QWidget()
        panel.setMinimumWidth(180)
        panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(panel)
        title = QLabel("RULES & LAYERS")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.rule_layer_tabs = QTabWidget()
        self.rule_layer_tabs.addTab(self._build_rule_editor(), "เงื่อนไข")
        layers = QWidget()
        layers_layout = QVBoxLayout(layers)
        layers_layout.setContentsMargins(0, 4, 0, 0)
        delete = QPushButton("ลบรายการที่เลือก  (Delete)")
        delete.clicked.connect(self._delete_selected)
        layers_layout.addWidget(delete)
        self.overlay_list = QListWidget()
        self.overlay_list.setToolTip("ยังไม่มี overlay — กด + Text หรือ + Logo เพื่อเริ่ม")
        self.overlay_list.currentRowChanged.connect(self._select_overlay)
        self.overlay_list.itemChanged.connect(self._layer_enabled_changed)
        layers_layout.addWidget(self.overlay_list, 1)
        buttons = QHBoxLayout()
        text_button = QPushButton("+ Text")
        text_button.clicked.connect(lambda: self._add_overlay(OverlayType.TEXT))
        logo_button = QPushButton("+ Logo")
        logo_button.clicked.connect(lambda: self._add_overlay(OverlayType.IMAGE))
        both_button = QPushButton("+ Text+Logo")
        both_button.clicked.connect(self._add_text_and_logo)
        buttons.addWidget(text_button)
        buttons.addWidget(logo_button)
        layers_layout.addLayout(buttons)
        layers_layout.addWidget(both_button)
        duplicate = QPushButton("ทำสำเนารายการที่เลือก")
        duplicate.clicked.connect(self._duplicate_overlay)
        layers_layout.addWidget(duplicate)
        layer_order = QHBoxLayout()
        forward = QPushButton("ขึ้นหน้า")
        forward.clicked.connect(lambda: self._move_layer(-1))
        backward = QPushButton("ลงหลัง")
        backward.clicked.connect(lambda: self._move_layer(1))
        lock = QPushButton("ล็อก/ปลดล็อก")
        lock.clicked.connect(self._toggle_layer_lock)
        layer_order.addWidget(forward)
        layer_order.addWidget(backward)
        layers_layout.addLayout(layer_order)
        layers_layout.addWidget(lock)
        self.rule_layer_tabs.addTab(layers, "Layers")
        # Rules are optional; the buttons every job needs are on the Layers tab.
        self.rule_layer_tabs.setCurrentIndex(1)
        layout.addWidget(self.rule_layer_tabs, 1)
        return panel

    def _build_rule_editor(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(8)
        self.rule_group_combo = QComboBox()
        # Its long placeholder must not push the buttons below past the panel's edge.
        self.rule_group_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.rule_group_combo.setPlaceholderText("ยังไม่มี Rule Group — ใช้โหมดเดิม")
        self.rule_group_combo.currentIndexChanged.connect(self._rule_group_selected)
        layout.addWidget(self.rule_group_combo)
        group_buttons = QHBoxLayout()
        add_group = QPushButton("+ Rule Group")
        add_group.clicked.connect(self._add_rule_group)
        remove_group = self.delete_group_button = QPushButton("ลบ Group")
        remove_group.clicked.connect(self._delete_rule_group)
        group_buttons.addWidget(add_group)
        group_buttons.addWidget(remove_group)
        layout.addLayout(group_buttons)
        self.rule_ai_button = QPushButton("ตั้งเงื่อนไขด้วย AI...")
        self.rule_ai_button.clicked.connect(self._open_rule_assistant)
        layout.addWidget(self.rule_ai_button)
        self.rule_group_enabled = QCheckBox("เปิดใช้งาน Rule Group")
        self.rule_group_enabled.toggled.connect(self._rule_controls_changed)
        layout.addWidget(self.rule_group_enabled)
        group_form = QFormLayout()
        group_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        group_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        self.rule_group_name = QLineEdit()
        self.rule_group_name.setPlaceholderText("เช่น ตรวจแบบฟอร์มและอนุมัติ")
        self.rule_group_name.editingFinished.connect(self._rule_controls_changed)
        self.rule_page_ranges = QLineEdit()
        self.rule_page_ranges.setPlaceholderText("ทุกหน้า หรือ 1-3,5")
        self.rule_page_ranges.setToolTip(PAGE_RANGE_HELP)
        self.rule_page_choice = PageRangeCombo()
        self.rule_page_choice.chosen.connect(self._rule_page_choice_selected)
        self.rule_page_ranges.editingFinished.connect(self._rule_controls_changed)
        group_form.addRow("ชื่อ", self.rule_group_name)
        group_form.addRow("ช่วงหน้าที่ใช้", self.rule_page_choice)
        group_form.addRow("กำหนดเอง", self.rule_page_ranges)
        layout.addLayout(group_form)
        branch_guide = QLabel(
            "IF / ELIF / ELSE — ตรวจจากบนลงล่าง และเลือก Branch แรกที่ตรง"
        )
        branch_guide.setWordWrap(True)
        layout.addWidget(branch_guide)
        self.rule_branch_list = QListWidget()
        self.rule_branch_list.setMinimumHeight(96)
        self.rule_branch_list.currentRowChanged.connect(self._rule_branch_selected)
        self.rule_branch_list.itemChanged.connect(self._branch_enabled_changed)
        layout.addWidget(self.rule_branch_list, 1)
        branch_buttons = QHBoxLayout()
        add_branch = QPushButton("+ Branch")
        add_branch.setToolTip("เพิ่ม ELIF ซึ่งมีชุดเงื่อนไขและ Layers เป็นของตัวเอง")
        add_branch.clicked.connect(self._add_rule_branch)
        add_else = QPushButton("+ Else")
        add_else.clicked.connect(self._add_else_branch)
        delete_branch = self.delete_branch_button = QPushButton("ลบ Branch")
        delete_branch.clicked.connect(self._delete_rule_branch)
        branch_buttons.addWidget(add_branch)
        branch_buttons.addWidget(add_else)
        layout.addLayout(branch_buttons)
        layout.addWidget(delete_branch)

        condition_box = QGroupBox("Conditions ใน Branch")
        condition_box.setObjectName("conditionStackBox")
        condition_box.setToolTip("ตั้งเงื่อนไขย่อยทั้งหมดของ Branch ที่กำลังเลือก")
        condition_box.setMinimumHeight(390)
        condition_box.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Fixed,
        )
        condition_layout = QVBoxLayout(condition_box)
        condition_layout.setSpacing(8)
        condition_layout.addWidget(QLabel("Branch จะตรงเมื่อ"))
        self.branch_condition_logic = QComboBox()
        self.branch_condition_logic.addItem("ตรงทุกข้อ (AND)", "all")
        self.branch_condition_logic.addItem("ตรงอย่างน้อยหนึ่งข้อ (OR)", "any")
        self.branch_condition_logic.currentIndexChanged.connect(
            self._rule_controls_changed
        )
        condition_layout.addWidget(self.branch_condition_logic)
        self.condition_list = QListWidget()
        self.condition_list.setMinimumHeight(90)
        self.condition_list.currentRowChanged.connect(self._condition_selected)
        self.condition_list.itemChanged.connect(self._condition_enabled_changed)
        condition_layout.addWidget(self.condition_list)
        condition_buttons = QHBoxLayout()
        add_condition = self.add_condition_button = QPushButton("+ Condition")
        add_condition.clicked.connect(self._add_rule_condition)
        delete_condition = self.delete_condition_button = QPushButton("ลบ Condition")
        delete_condition.clicked.connect(self._delete_rule_condition)
        condition_buttons.addWidget(add_condition)
        condition_buttons.addWidget(delete_condition)
        condition_layout.addLayout(condition_buttons)

        condition_form = QFormLayout()
        condition_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        condition_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        condition_form.setVerticalSpacing(7)
        self.rule_keyword = QLineEdit()
        self.rule_keyword.setPlaceholderText("คำหรือ Regex ที่ต้องการนับ")
        self.rule_keyword.editingFinished.connect(self._rule_controls_changed)
        self.rule_regex = QCheckBox("Regex")
        self.rule_regex.toggled.connect(self._rule_controls_changed)
        self.rule_negate = QCheckBox("NOT — ตรงเมื่อผลไม่อยู่ในช่วง")
        self.rule_negate.toggled.connect(self._rule_controls_changed)
        self.rule_scope = QComboBox()
        self.rule_scope.addItem("นับแยกแต่ละหน้า", "page")
        self.rule_scope.addItem("นับรวมทั้งเอกสาร", "document")
        self.rule_scope.currentIndexChanged.connect(self._rule_controls_changed)
        self.branch_min = QSpinBox()
        self.branch_min.setRange(0, 1_000_000)
        self.branch_min.valueChanged.connect(self._rule_controls_changed)
        self.branch_max = QSpinBox()
        self.branch_max.setRange(0, 1_000_000)
        self.branch_max.valueChanged.connect(self._rule_controls_changed)
        self.branch_range = RangeSlider(0, 100, 3, 3)
        self.branch_range.rangeChanged.connect(self._branch_range_changed)
        condition_form.addRow("ค้นหา", self.rule_keyword)
        condition_form.addRow("รูปแบบ", self.rule_regex)
        condition_form.addRow("กลับผล", self.rule_negate)
        condition_form.addRow("ขอบเขต", self.rule_scope)
        condition_form.addRow("อย่างน้อย", self.branch_min)
        condition_form.addRow("ไม่เกิน", self.branch_max)
        condition_form.addRow("ช่วง 0–100", self.branch_range)
        condition_layout.addLayout(condition_form)
        self.rule_near_words_button = QPushButton("หาคำใกล้เคียง...")
        self.rule_near_words_button.setToolTip(NEAR_WORDS_HELP)
        self.rule_near_words_button.clicked.connect(self._find_condition_near_words)
        condition_layout.addWidget(self.rule_near_words_button)
        self.rule_words_label = QLabel()
        self.rule_words_label.setWordWrap(True)
        condition_layout.addWidget(self.rule_words_label)
        layout.addWidget(condition_box)
        self.rule_diagnostic = QLabel(
            "โหมดเดิม: Page Filter หนึ่งเงื่อนไข ใช้ได้ตามปกติ"
        )
        self.rule_diagnostic.setWordWrap(True)
        layout.addWidget(self.rule_diagnostic)
        layout.addStretch()
        scroll = self._scrollable_tab(panel, "ruleEditorScroll")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return scroll

    @staticmethod
    def _new_rule_id(prefix: str, existing: list[str]) -> str:
        return new_overlay_id(existing).replace("overlay-", f"{prefix}-", 1)

    def _active_rule_group(self) -> dict[str, Any] | None:
        return next(
            (item for item in self._rule_groups if item["id"] == self._active_rule_group_id),
            None,
        )

    def _active_rule_branch(self) -> dict[str, Any] | None:
        group = self._active_rule_group()
        if group is None:
            return None
        return next(
            (item for item in group["branches"] if item["id"] == self._active_rule_branch_id),
            None,
        )

    def _active_rule_condition(self) -> dict[str, Any] | None:
        branch = self._active_rule_branch()
        if branch is None or branch.get("is_else"):
            return None
        return next(
            (
                item
                for item in branch.get("conditions", [])
                if item["id"] == self._active_condition_id
            ),
            None,
        )

    def _condition_ids(self) -> list[str]:
        return [
            condition["id"]
            for group in self._rule_groups
            for branch in group.get("branches", [])
            for condition in branch.get("conditions", [])
        ]

    def _new_condition(
        self,
        *,
        keyword: str = "",
        value: int = 1,
        use_regex: bool = False,
        scope: str = "page",
    ) -> dict[str, Any]:
        return {
            "id": self._new_rule_id("condition", self._condition_ids()),
            "name": f"พบ {value} ครั้ง",
            "enabled": True,
            "keyword": keyword,
            "use_regex": use_regex,
            "case_sensitive": False,
            "negate": False,
            "scope": scope,
            "min_occurrences": value,
            "max_occurrences": value,
        }

    def _add_rule_group(self) -> None:
        if not self._rule_groups:
            self._legacy_overlays = self._overlays
        # The first branch takes over the layers, or they would vanish from the job.
        layers = [] if self._rule_groups else deepcopy(self._overlays)
        group_id = self._new_rule_id("rule", [item["id"] for item in self._rule_groups])
        branch_id = self._new_rule_id("branch", [])
        condition = self._new_condition(
            keyword=self.page_filter_keyword.text().strip(),
            value=3,
            use_regex=self.page_filter_regex.isChecked(),
        )
        if self._page_filter_words and not self.page_filter_regex.isChecked():
            condition["accepted_words"] = list(self._page_filter_words)
        group = {
            "id": group_id,
            "name": f"Rule Group {len(self._rule_groups) + 1}",
            "enabled": True,
            "keyword": self.page_filter_keyword.text().strip(),
            "use_regex": self.page_filter_regex.isChecked(),
            "case_sensitive": False,
            "page_ranges": self.page_filter_ranges.text().strip(),
            "scope": "page",
            "branches": [
                {
                    "id": branch_id,
                    "name": "เท่ากับ 3",
                    "enabled": True,
                    "is_else": False,
                    "min_occurrences": 3,
                    "max_occurrences": 3,
                    "condition_logic": "all",
                    "conditions": [condition],
                    "overlays": layers,
                }
            ],
        }
        self._rule_groups.append(group)
        self._active_rule_group_id = group_id
        self._active_rule_branch_id = branch_id
        self._active_condition_id = condition["id"]
        self._rebuild_rule_controls()
        self.rule_layer_tabs.setCurrentIndex(0)
        self._activate_rule_branch()

    def _delete_rule_group(self) -> None:
        group = self._active_rule_group()
        if group is None:
            return
        answer = QMessageBox.question(
            self,
            "ลบ Rule Group?",
            f"ลบ {group['name']} พร้อมทุกเงื่อนไขและ Layers หรือไม่?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._rule_groups = [item for item in self._rule_groups if item["id"] != group["id"]]
        self._active_rule_group_id = self._rule_groups[0]["id"] if self._rule_groups else None
        next_group = self._active_rule_group()
        self._active_rule_branch_id = (
            next_group["branches"][0]["id"] if next_group and next_group["branches"] else None
        )
        next_branch = self._active_rule_branch()
        self._active_condition_id = (
            next_branch.get("conditions", [])[0]["id"]
            if next_branch and next_branch.get("conditions")
            else None
        )
        if not self._rule_groups:
            self._overlays = self._legacy_overlays
        self._rebuild_rule_controls()
        self._activate_rule_branch()

    def _add_rule_branch(self) -> None:
        group = self._active_rule_group()
        if group is None:
            self._add_rule_group()
            return
        regular = [branch for branch in group["branches"] if not branch.get("is_else")]
        maxima = [
            int(condition.get("max_occurrences") or 1)
            for item in regular
            for condition in item.get("conditions", [])
        ]
        value = max(maxima, default=1) + 2
        current = self._active_rule_condition()
        condition = self._new_condition(
            keyword=str(current.get("keyword", "")) if current else group.get("keyword", ""),
            value=value,
            use_regex=bool(current.get("use_regex", False)) if current else False,
            scope=str(current.get("scope", "page")) if current else "page",
        )
        if current and current.get("accepted_words"):
            condition["accepted_words"] = list(current["accepted_words"])
        branch = {
            "id": self._new_rule_id(
                "branch", [item["id"] for item in group["branches"]]
            ),
            "name": f"เท่ากับ {value}",
            "enabled": True,
            "is_else": False,
            "min_occurrences": value,
            "max_occurrences": value,
            "condition_logic": "all",
            "conditions": [condition],
            "overlays": [],
        }
        else_index = next(
            (index for index, item in enumerate(group["branches"]) if item.get("is_else")),
            len(group["branches"]),
        )
        group["branches"].insert(else_index, branch)
        self._active_rule_branch_id = branch["id"]
        self._active_condition_id = condition["id"]
        self._rebuild_rule_controls()
        self._activate_rule_branch()

    def _add_else_branch(self) -> None:
        group = self._active_rule_group()
        if group is None:
            self._add_rule_group()
            group = self._active_rule_group()
        if group is None:
            return
        existing = next((item for item in group["branches"] if item.get("is_else")), None)
        if existing is None:
            existing = {
                "id": self._new_rule_id(
                    "branch", [item["id"] for item in group["branches"]]
                ),
                "name": "ค่าอื่น (Else)",
                "enabled": True,
                "is_else": True,
                "min_occurrences": 0,
                "max_occurrences": 0,
                "condition_logic": "all",
                "conditions": [],
                "overlays": [],
            }
            group["branches"].append(existing)
        self._active_rule_branch_id = existing["id"]
        self._active_condition_id = None
        self._rebuild_rule_controls()
        self._activate_rule_branch()

    def _delete_rule_branch(self) -> None:
        group = self._active_rule_group()
        branch = self._active_rule_branch()
        if group is None or branch is None:
            return
        if branch["overlays"]:
            answer = QMessageBox.question(
                self,
                "ลบ Branch?",
                f"ลบ {branch['name']} พร้อม Text/Logo {len(branch['overlays'])} รายการหรือไม่?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        group["branches"] = [item for item in group["branches"] if item["id"] != branch["id"]]
        self._active_rule_branch_id = (
            group["branches"][0]["id"] if group["branches"] else None
        )
        next_branch = self._active_rule_branch()
        self._active_condition_id = (
            next_branch.get("conditions", [])[0]["id"]
            if next_branch and next_branch.get("conditions")
            else None
        )
        self._rebuild_rule_controls()
        self._activate_rule_branch()

    def _rule_group_selected(self, index: int) -> None:
        if self._updating_rules or index < 0:
            return
        self._active_rule_group_id = str(self.rule_group_combo.itemData(index))
        group = self._active_rule_group()
        self._active_rule_branch_id = (
            group["branches"][0]["id"] if group and group["branches"] else None
        )
        branch = self._active_rule_branch()
        self._active_condition_id = (
            branch.get("conditions", [])[0]["id"]
            if branch and branch.get("conditions")
            else None
        )
        self._rebuild_rule_controls()
        self._activate_rule_branch()

    def _rule_branch_selected(self, row: int) -> None:
        if self._updating_rules or row < 0:
            return
        self._active_rule_branch_id = str(
            self.rule_branch_list.item(row).data(Qt.ItemDataRole.UserRole)
        )
        branch = self._active_rule_branch()
        self._active_condition_id = (
            branch.get("conditions", [])[0]["id"]
            if branch and branch.get("conditions")
            else None
        )
        self._rebuild_condition_list()
        self._sync_rule_fields()
        self._activate_rule_branch()

    def _branch_enabled_changed(self, item: QListWidgetItem) -> None:
        if self._updating_rules:
            return
        group = self._active_rule_group()
        if group is None:
            return
        branch_id = item.data(Qt.ItemDataRole.UserRole)
        branch = next((entry for entry in group["branches"] if entry["id"] == branch_id), None)
        if branch is not None:
            branch["enabled"] = item.checkState() == Qt.CheckState.Checked
            self._update_rule_diagnostic()
            self._refresh_preview()
            self._refresh_batch_readiness()

    @staticmethod
    def _condition_summary(condition: dict[str, Any]) -> str:
        keyword = str(condition.get("keyword", "")).strip() or "<ยังไม่ระบุคำ>"
        minimum = int(condition.get("min_occurrences", 0))
        maximum = condition.get("max_occurrences")
        if maximum is None:
            interval = f"≥ {minimum}"
        elif minimum == int(maximum):
            interval = f"= {minimum}"
        else:
            interval = f"{minimum}–{int(maximum)}"
        prefix = "NOT " if condition.get("negate", False) else ""
        words = len(condition.get("accepted_words") or ())
        extra = f" (+{words} คำใกล้เคียง)" if words else ""
        regex = "Regex: " if condition.get("use_regex", False) else ""
        scope = "ทั้งเอกสาร" if condition.get("scope") == "document" else "หน้านี้"
        return f"{prefix}{regex}“{keyword}”{extra} {interval} ครั้ง · {scope}"

    def _rebuild_condition_list(self) -> None:
        branch = self._active_rule_branch()
        self._updating_rules = True
        self.condition_list.clear()
        if branch is not None and not branch.get("is_else"):
            for condition in branch.get("conditions", []):
                item = QListWidgetItem(self._condition_summary(condition))
                item.setData(Qt.ItemDataRole.UserRole, condition["id"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked
                    if condition.get("enabled", True)
                    else Qt.CheckState.Unchecked
                )
                self.condition_list.addItem(item)
            row = next(
                (
                    index
                    for index in range(self.condition_list.count())
                    if self.condition_list.item(index).data(Qt.ItemDataRole.UserRole)
                    == self._active_condition_id
                ),
                0 if self.condition_list.count() else -1,
            )
            self.condition_list.setCurrentRow(row)
        self._updating_rules = False

    def _condition_selected(self, row: int) -> None:
        if self._updating_rules or row < 0:
            return
        self._active_condition_id = str(
            self.condition_list.item(row).data(Qt.ItemDataRole.UserRole)
        )
        self._sync_rule_fields()

    def _condition_enabled_changed(self, item: QListWidgetItem) -> None:
        if self._updating_rules:
            return
        branch = self._active_rule_branch()
        if branch is None:
            return
        condition_id = item.data(Qt.ItemDataRole.UserRole)
        condition = next(
            (
                entry
                for entry in branch.get("conditions", [])
                if entry["id"] == condition_id
            ),
            None,
        )
        if condition is not None:
            condition["enabled"] = item.checkState() == Qt.CheckState.Checked
            self._update_rule_diagnostic()
            self._refresh_preview()
            self._refresh_batch_readiness()

    def _add_rule_condition(self) -> None:
        branch = self._active_rule_branch()
        if branch is None or branch.get("is_else"):
            return
        current = self._active_rule_condition()
        condition = self._new_condition(
            keyword=str(current.get("keyword", "")) if current else "",
            value=1,
            use_regex=bool(current.get("use_regex", False)) if current else False,
            scope=str(current.get("scope", "page")) if current else "page",
        )
        if current and current.get("accepted_words"):
            condition["accepted_words"] = list(current["accepted_words"])
        branch.setdefault("conditions", []).append(condition)
        self._active_condition_id = condition["id"]
        self._rebuild_rule_controls(preserve_selection=True)
        self._update_rule_diagnostic()
        self._refresh_preview()
        self._refresh_batch_readiness()

    def _delete_rule_condition(self) -> None:
        branch = self._active_rule_branch()
        condition = self._active_rule_condition()
        if branch is None or condition is None:
            return
        branch["conditions"] = [
            item for item in branch.get("conditions", []) if item["id"] != condition["id"]
        ]
        self._active_condition_id = (
            branch["conditions"][0]["id"] if branch["conditions"] else None
        )
        self._rebuild_rule_controls(preserve_selection=True)
        self._update_rule_diagnostic()
        self._refresh_preview()
        self._refresh_batch_readiness()

    def _commit_rule_edits(self) -> None:
        """Apply text still being typed; toolbar clicks do not take focus from a field."""
        group = self._active_rule_group()
        if group is None:
            return
        condition = self._active_rule_condition()
        if (
            self.rule_group_name.text().strip() != group.get("name")
            or self.rule_page_ranges.text().strip() != group.get("page_ranges", "")
            or (
                condition is not None
                and self.rule_keyword.text() != condition.get("keyword", "")
            )
        ):
            self._rule_controls_changed()

    def _rule_controls_changed(self, *_args: Any) -> None:
        if self._updating_rules:
            return
        self._finished_summary = None
        group = self._active_rule_group()
        branch = self._active_rule_branch()
        condition = self._active_rule_condition()
        if group is None:
            return
        group.update(
            {
                "name": self.rule_group_name.text().strip() or "Rule Group",
                "enabled": self.rule_group_enabled.isChecked(),
                "page_ranges": self.rule_page_ranges.text().strip(),
            }
        )
        if branch is not None and not branch.get("is_else"):
            branch["condition_logic"] = str(self.branch_condition_logic.currentData())
        if condition is not None:
            if self.rule_keyword.text() != condition.get("keyword") or self.rule_regex.isChecked():
                condition.pop("accepted_words", None)  # They were confirmed for another word.
            condition.update(
                {
                    "keyword": self.rule_keyword.text(),
                    "use_regex": self.rule_regex.isChecked(),
                    "negate": self.rule_negate.isChecked(),
                    "scope": str(self.rule_scope.currentData()),
                    "min_occurrences": self.branch_min.value(),
                    "max_occurrences": self.branch_max.value(),
                }
            )
            condition["name"] = self._condition_summary(condition)
            if branch is not None:
                branch["min_occurrences"] = condition["min_occurrences"]
                branch["max_occurrences"] = condition["max_occurrences"]
                count = len(branch.get("conditions", []))
                logic = str(branch.get("condition_logic", "all")).upper()
                branch["name"] = (
                    self._condition_summary(condition)
                    if count == 1
                    else f"{count} Conditions ({logic})"
                )
            if branch and branch.get("conditions", [None])[0] is condition:
                group["keyword"] = condition["keyword"]
                group["use_regex"] = condition["use_regex"]
                group["scope"] = condition["scope"]
        self._rebuild_rule_controls(preserve_selection=True)
        self._update_rule_diagnostic()
        self._refresh_preview()
        self._refresh_batch_readiness()

    def _branch_range_changed(self, minimum: int, maximum: int) -> None:
        if self._updating_rules:
            return
        self._updating_rules = True
        self.branch_min.setValue(minimum)
        if maximum < 100 or self.branch_max.value() < 100:  # Keep a limit beyond the slider.
            self.branch_max.setValue(maximum)
        self._updating_rules = False
        self._rule_controls_changed()

    def _rebuild_rule_controls(self, *, preserve_selection: bool = False) -> None:
        self._updating_rules = True
        self.rule_group_combo.clear()
        for group in self._rule_groups:
            self.rule_group_combo.addItem(group["name"], group["id"])
        group = self._active_rule_group()
        if group is not None:
            index = self.rule_group_combo.findData(group["id"])
            self.rule_group_combo.setCurrentIndex(index)
        self.rule_branch_list.clear()
        if group is not None:
            for index, branch in enumerate(group["branches"]):
                prefix = "Else" if branch.get("is_else") else ("If" if index == 0 else "Elif")
                condition_count = len(branch.get("conditions", []))
                # The layer count comes first: a branch without layers stamps nothing.
                label = (
                    f"{prefix} · {len(branch.get('overlays', []))} Layers · {branch['name']}"
                )
                item = QListWidgetItem(label)
                item.setToolTip(f"{label} · {condition_count} Conditions")
                item.setData(Qt.ItemDataRole.UserRole, branch["id"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked
                    if branch.get("enabled", True)
                    else Qt.CheckState.Unchecked
                )
                self.rule_branch_list.addItem(item)
            branch_row = next(
                (
                    row
                    for row in range(self.rule_branch_list.count())
                    if self.rule_branch_list.item(row).data(Qt.ItemDataRole.UserRole)
                    == self._active_rule_branch_id
                ),
                0 if self.rule_branch_list.count() else -1,
            )
            self.rule_branch_list.setCurrentRow(branch_row)
        self._updating_rules = False
        self._rebuild_condition_list()
        self._sync_rule_fields()
        # isEnabledTo: a running batch disables the whole tab, which is not this state.
        shown = self.page_filter_enabled.isEnabledTo(self.page_filter_enabled.parentWidget())
        if shown == bool(self._rule_groups):
            self._page_filter_changed()  # Rules were just turned on or off.
        if not preserve_selection:
            self._update_rule_diagnostic()

    def _sync_rule_fields(self) -> None:
        group = self._active_rule_group()
        branch = self._active_rule_branch()
        condition = self._active_rule_condition()
        self._updating_rules = True
        enabled = group is not None
        for control in (
            self.rule_group_enabled,
            self.rule_group_name,
            self.rule_page_choice,
            self.rule_page_ranges,
            self.delete_group_button,
        ):
            control.setEnabled(enabled)
        self.delete_branch_button.setEnabled(branch is not None)
        self.delete_condition_button.setEnabled(condition is not None)
        self.add_condition_button.setEnabled(branch is not None and not branch.get("is_else"))
        if group is not None:
            self.rule_group_enabled.setChecked(bool(group.get("enabled", True)))
            self.rule_group_name.setText(group["name"])
            self.rule_page_ranges.setText(group.get("page_ranges", ""))
        else:
            self.rule_group_enabled.setChecked(False)
            self.rule_group_name.clear()
            self.rule_page_ranges.clear()
        self.rule_page_choice.show_expression(self.rule_page_ranges.text())
        is_normal_branch = branch is not None and not branch.get("is_else")
        self.branch_condition_logic.setEnabled(is_normal_branch)
        self.condition_list.setEnabled(is_normal_branch)
        if is_normal_branch:
            logic_index = self.branch_condition_logic.findData(
                branch.get("condition_logic", "all")
            )
            self.branch_condition_logic.setCurrentIndex(max(0, logic_index))
        condition_enabled = condition is not None
        self.rule_near_words_button.setEnabled(
            condition is not None
            and not condition.get("use_regex")
            and bool(str(condition.get("keyword", "")).strip())
        )
        self.rule_words_label.setText(
            self._accepted_words_text((condition or {}).get("accepted_words") or ())
        )
        for control in (
            self.rule_keyword,
            self.rule_regex,
            self.rule_negate,
            self.rule_scope,
            self.branch_min,
            self.branch_max,
            self.branch_range,
        ):
            control.setEnabled(condition_enabled)
        if condition is not None:
            self.rule_keyword.setText(str(condition.get("keyword", "")))
            self.rule_regex.setChecked(bool(condition.get("use_regex", False)))
            self.rule_negate.setChecked(bool(condition.get("negate", False)))
            scope_index = self.rule_scope.findData(condition.get("scope", "page"))
            self.rule_scope.setCurrentIndex(max(0, scope_index))
            self.branch_min.setValue(int(condition.get("min_occurrences", 0)))
            maximum = condition.get("max_occurrences", 0)
            self.branch_max.setValue(1_000_000 if maximum is None else int(maximum))
            self.branch_range.setValues(
                min(100, self.branch_min.value()),
                min(100, max(self.branch_min.value(), self.branch_max.value())),
            )
        else:
            self.rule_keyword.clear()
            self.rule_regex.setChecked(False)
            self.rule_negate.setChecked(False)
            self.rule_scope.setCurrentIndex(0)
            self.branch_min.setValue(0)
            self.branch_max.setValue(0)
            self.branch_range.setValues(0, 0)
        self._updating_rules = False

    def _activate_rule_branch(self) -> None:
        branch = self._active_rule_branch()
        if branch is not None:
            self._overlays = branch["overlays"]
        elif self._rule_groups:
            self._overlays = []
        else:
            self._overlays = self._legacy_overlays
        self._rebuild_overlay_list()
        self._refresh_preview()
        self._update_rule_diagnostic()
        self._refresh_batch_readiness()

    def _update_rule_diagnostic(self) -> None:
        if not self._rule_groups:
            self.rule_diagnostic.setText(
                "โหมดเดิม: Page Filter หนึ่งเงื่อนไข ใช้ได้ตามปกติ"
            )
            return
        group = self._active_rule_group()
        if group is not None and not group.get("enabled", True):
            self.rule_diagnostic.setText("ปิดอยู่ — Group นี้จะถูกข้ามตอน Export")
            return
        if group is not None and not self._rule_group_is_executable(group):
            self.rule_diagnostic.setText(
                "Draft — Group นี้ยังไม่มี Layer ที่ใช้งาน และจะถูกข้ามตอน Export"
            )
            return
        try:
            groups = self._rule_models(export_only=True)
            issues = validate_rule_groups(groups)
        except (TypeError, ValueError) as error:
            issues = [str(error)]
        if issues:
            self.rule_diagnostic.setText("ตรวจสอบก่อนเริ่ม: " + " | ".join(issues[:3]))
            return
        branch = self._active_rule_branch()
        state = "เปิด" if group and group.get("enabled") else "ปิด"
        condition_count = len(branch.get("conditions", [])) if branch else 0
        self.rule_diagnostic.setText(
            f"{state} · {branch['name'] if branch else 'ยังไม่มี Branch'} · "
            f"{condition_count} Conditions · {len(self._overlays)} Layers"
        )

    def _layer_enabled_changed(self, item: QListWidgetItem) -> None:
        if self._updating_properties:
            return
        overlay_id = item.data(Qt.ItemDataRole.UserRole)
        overlay = next((entry for entry in self._overlays if entry["id"] == overlay_id), None)
        if overlay is not None:
            overlay["enabled"] = item.checkState() == Qt.CheckState.Checked
            self._refresh_preview()
            self._overlay_content_changed()

    def _duplicate_overlay(self) -> None:
        item = self._selected_model()
        if item is not None:
            copied = dict(
                item,
                id=new_overlay_id(overlay["id"] for overlay in self._overlays),
                name=f"{item['name']} (สำเนา)",
                z_index=self._next_depth(),
            )
            self._overlays.insert(self._overlays.index(item), copied)
            self._renumber_layers()
            self._rebuild_overlay_list()
            self._select_overlay_by_id(copied["id"])
            if self._rule_groups:
                self._rebuild_rule_controls(preserve_selection=True)
            self._overlay_content_changed()

    def _renumber_layers(self) -> None:
        """Match the numbers to the list, whose first row is drawn in front.

        The same numbers are dealt out again: they also order layers between rule groups.
        """
        depths = sorted((overlay["z_index"] for overlay in self._overlays), reverse=True)
        for overlay, depth in zip(self._overlays, depths, strict=True):
            overlay["z_index"] = depth

    def _next_depth(self) -> int:
        return max((overlay["z_index"] for overlay in self._overlays), default=-1) + 1

    def _move_layer(self, offset: int) -> None:
        row = self.overlay_list.currentRow()
        target = row + offset
        if row < 0 or not 0 <= target < len(self._overlays):
            return
        self._overlays[row], self._overlays[target] = self._overlays[target], self._overlays[row]
        self._renumber_layers()
        selected_id = self._overlays[target]["id"]
        self._rebuild_overlay_list()
        self._select_overlay_by_id(selected_id)
        self._refresh_preview()

    def _toggle_layer_lock(self) -> None:
        item = self._selected_model()
        if item is None:
            return
        item["locked"] = not bool(item.get("locked", False))
        selected_id = item["id"]
        self._rebuild_overlay_list()
        self._select_overlay_by_id(selected_id)
        self._refresh_preview()

    def _build_preview_panel(self) -> QWidget:
        panel = QWidget()
        panel.setMinimumSize(360, 300)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(panel)
        header = QHBoxLayout()
        self.preview_title = QLabel("PDF Preview")
        self.preview_title.setMinimumWidth(0)
        self.preview_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.page_label = QLabel("หน้า 0 / 0")
        title_row = QHBoxLayout()
        title_row.addWidget(self.preview_title, 1)
        title_row.addWidget(self.page_label)
        layout.addLayout(title_row)
        header.addStretch()
        self.previous_page_button = QPushButton("<")
        self.previous_page_button.setMaximumWidth(40)
        self.previous_page_button.setToolTip("Previous page")
        self.previous_page_button.clicked.connect(self._previous_preview_page)
        self.preview_page_number = QSpinBox()
        self.preview_page_number.setRange(1, 1)
        self.preview_page_number.setToolTip("Preview page")
        self.preview_page_number.valueChanged.connect(self._preview_page_number_changed)
        self.next_page_button = QPushButton(">")
        self.next_page_button.setMaximumWidth(40)
        self.next_page_button.setToolTip("Next page")
        self.next_page_button.clicked.connect(self._next_preview_page)
        header.addWidget(self.previous_page_button)
        header.addWidget(self.preview_page_number)
        header.addWidget(self.next_page_button)
        self.zoom_out_button = QPushButton("-")
        self.zoom_out_button.setToolTip("Zoom out")
        self.zoom_out_button.clicked.connect(self._zoom_preview_out)
        self.zoom_fit_button = QPushButton("Fit")
        self.zoom_fit_button.setToolTip("Fit page to preview")
        self.zoom_fit_button.clicked.connect(self._fit_preview)
        self.zoom_in_button = QPushButton("+")
        self.zoom_in_button.setToolTip("Zoom in")
        self.zoom_in_button.clicked.connect(self._zoom_preview_in)
        self.zoom_label = QLabel("Fit")
        for button in (self.zoom_out_button, self.zoom_fit_button, self.zoom_in_button):
            button.setMaximumWidth(50)
        header.addWidget(self.zoom_out_button)
        header.addWidget(self.zoom_fit_button)
        header.addWidget(self.zoom_in_button)
        header.addWidget(self.zoom_label)
        layout.addLayout(header)
        self.preview = PreviewGraphicsView(self._scene, self)
        self.preview.setMinimumSize(320, 240)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setBackgroundBrush(QColor("#252a33"))
        self.preview.setRenderHint(QPainter.RenderHint.Antialiasing)
        layout.addWidget(self.preview, 1)
        self.preview_file = QComboBox()
        self.preview_file.setMinimumContentsLength(15)
        self.preview_file.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.preview_file.setToolTip("เลือกไฟล์ในคิวเพื่อดูตัวอย่างลายน้ำ")
        self.preview_file.activated.connect(self._select_preview_file)
        layout.addWidget(self.preview_file)
        self.rule_preview_status = QLabel("ประทับทุกหน้า")
        self.rule_preview_status.setWordWrap(True)
        layout.addWidget(self.rule_preview_status)
        self._update_page_controls()
        return panel

    def _select_preview_file(self, index: int) -> None:
        source = self.preview_file.itemData(index)
        if source:
            try:
                self._load_source(Path(source), preview_overlays=True)
            except Exception as exc:
                QMessageBox.warning(self, "เปิดตัวอย่างไม่ได้", str(exc))

    def _build_properties_panel(self) -> QWidget:
        outer = QWidget()
        outer.setMinimumWidth(240)
        outer.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        outer_layout = QVBoxLayout(outer)
        title = QLabel("PROPERTIES — รายการที่เลือก")
        title.setObjectName("sectionTitle")
        outer_layout.addWidget(title)
        self.selected_item_label = QLabel("ยังไม่มีรายการที่เลือก — กด + Text หรือ + Logo")
        self.selected_item_label.setWordWrap(True)
        outer_layout.addWidget(self.selected_item_label)
        self.type_value = QLabel("—")
        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("พิมพ์ข้อความที่ต้องการวางบนไฟล์")
        self.token_button = QPushButton("แทรกค่าอัตโนมัติ")
        self.token_button.setToolTip(
            "วันที่ ชื่อไฟล์ เลขหน้า หรือเลขรัน โปรแกรมเติมค่าจริงให้แต่ละไฟล์\n"
            "เลขรันนับตามลำดับใน Queue; {เลขรัน:0051} เริ่มที่ 0051"
        )
        token_menu = QMenu(self.token_button)
        token_menu.aboutToShow.connect(self._fill_token_menu)
        self.token_button.setMenu(token_menu)
        self.logo_button = QPushButton("เลือกไฟล์ Logo...")
        self.logo_button.clicked.connect(self._choose_logo)
        self.logo_value = QLabel("ยังไม่ได้เลือกไฟล์")
        self.logo_value.setWordWrap(True)
        self.position = QComboBox()
        positions = [
            ("บนซ้าย", Position.TOP_LEFT), ("บนกลาง", Position.TOP_CENTER),
            ("บนขวา", Position.TOP_RIGHT), ("กลางซ้าย", Position.MIDDLE_LEFT),
            ("กลาง", Position.MIDDLE_CENTER), ("กลางขวา", Position.MIDDLE_RIGHT),
            ("ล่างซ้าย", Position.BOTTOM_LEFT), ("ล่างกลาง", Position.BOTTOM_CENTER),
            ("ล่างขวา", Position.BOTTOM_RIGHT),
        ]
        for label, value in positions:
            self.position.addItem(label, value)
        self.position_mode = QComboBox()
        self.position_mode.addItem("ตำแหน่งมาตรฐาน", PositionMode.PRESET)
        self.position_mode.addItem("วางอิสระ — สัดส่วน (%)", PositionMode.ABSOLUTE)
        self.position_mode.addItem("จากมุมซ้ายบนหน้า (มม.)", PositionMode.FIXED_MM)
        self.anchor_mode = QComboBox()
        self.anchor_mode.addItem("มุมซ้ายบนของรายการ", "top_left")
        self.anchor_mode.addItem("จุดกึ่งกลาง (Settings เดิม)", "center")
        self.x_mm = QDoubleSpinBox()
        self.y_mm = QDoubleSpinBox()
        for control in (self.x_mm, self.y_mm):
            control.setRange(0, 2000)
            control.setDecimals(3)
            control.setSuffix(" mm")
            control.setToolTip("วัดจากมุมซ้ายบน (0,0) ของหน้า PDF/รูปภาพ")
        self.logo_size_mode = QComboBox()
        self.logo_size_mode.addItem("ตามความกว้างหน้า (%)", "percent")
        self.logo_size_mode.addItem("ความกว้างคงที่ (มม.)", "mm")
        self.logo_width_mm = QDoubleSpinBox()
        self.logo_width_mm.setRange(0.1, 2000)
        self.logo_width_mm.setDecimals(3)
        self.logo_width_mm.setValue(25)
        self.logo_width_mm.setSuffix(" mm")
        self.fixed_position_hint = QLabel(
            "จุด (0,0) คือมุมซ้ายบนของหน้า\n"
            "X ไปทางขวา, Y ลงด้านล่าง; PDF ใช้ระยะจริง"
        )
        self.fixed_position_hint.setWordWrap(True)
        self.bounds_warning = QLabel()
        self.bounds_warning.setWordWrap(True)
        self.x_percent = QDoubleSpinBox()
        self.x_percent.setRange(0.0, 100.0)
        self.x_percent.setDecimals(2)
        self.x_percent.setSuffix("%")
        self.x_percent.setSingleStep(0.25)
        self.y_percent = QDoubleSpinBox()
        self.y_percent.setRange(0.0, 100.0)
        self.y_percent.setDecimals(2)
        self.y_percent.setSuffix("%")
        self.y_percent.setSingleStep(0.25)
        self.reset_to_preset = QPushButton("กลับไปใช้ตำแหน่งมาตรฐาน")
        self.reset_to_preset.clicked.connect(self._reset_selected_to_preset)
        self.font = QComboBox()
        self.font.addItems(self._discover_fonts())
        self.font_size = QSpinBox()
        self.font_size.setRange(6, 240)
        self.font_size.setValue(32)
        self.logo_size = QSpinBox()
        self.logo_size.setRange(1, 100)
        self.logo_size.setValue(12)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(100)
        self.opacity_label = QLabel("100%")
        opacity_row = QHBoxLayout()
        opacity_row.addWidget(self.opacity)
        opacity_row.addWidget(self.opacity_label)
        self.rotation = QSpinBox()
        self.rotation.setRange(-360, 360)
        self.rotation.setSuffix("°")
        self.color_button = QPushButton("เลือกสี")
        self.color_button.clicked.connect(self._choose_color)
        self.properties_tabs = QTabWidget()
        self.properties_tabs.setObjectName("propertiesTabs")
        self.properties_tabs.addTab(
            self._scrollable_form(
                [
                    ("ชนิด", self.type_value),
                    ("ข้อความ", self.text_input),
                    ("", self.token_button),
                    ("Logo", self.logo_button),
                    ("ไฟล์", self.logo_value),
                ]
            ),
            "Content",
        )
        self.properties_tabs.addTab(
            self._scrollable_form(
                [
                    ("ตำแหน่งของรายการนี้", self.position),
                    ("โหมดตำแหน่ง", self.position_mode),
                    ("จุดยึดของรายการ", self.anchor_mode),
                    ("X ของรายการนี้", self.x_percent),
                    ("Y ของรายการนี้", self.y_percent),
                    ("X คงที่", self.x_mm),
                    ("Y คงที่", self.y_mm),
                    ("", self.fixed_position_hint),
                    ("", self.reset_to_preset),
                    ("ขนาด Text ของรายการนี้", self.font_size),
                    ("ขนาด Logo ของรายการนี้ (%)", self.logo_size),
                    ("หน่วยขนาด Logo", self.logo_size_mode),
                    ("ความกว้าง Logo", self.logo_width_mm),
                    ("", self.bounds_warning),
                    ("หมุนรายการนี้", self.rotation),
                ]
            ),
            "Layout",
        )
        self.properties_tabs.addTab(
            self._scrollable_form(
                [
                    ("Font", self.font),
                    ("สีข้อความ", self.color_button),
                    ("ความโปร่งใสของรายการนี้", opacity_row),
                ]
            ),
            "Style",
        )
        outer_layout.addWidget(self.properties_tabs, 1)
        self.text_input.textChanged.connect(self._property_changed)
        self.position.currentIndexChanged.connect(self._preset_position_changed)
        self.position_mode.currentIndexChanged.connect(self._position_mode_changed)
        self.anchor_mode.currentIndexChanged.connect(self._anchor_mode_changed)
        self.x_percent.valueChanged.connect(self._absolute_position_changed)
        self.y_percent.valueChanged.connect(self._absolute_position_changed)
        self.x_mm.valueChanged.connect(self._fixed_position_changed)
        self.y_mm.valueChanged.connect(self._fixed_position_changed)
        self.logo_size_mode.currentIndexChanged.connect(self._logo_size_mode_changed)
        self.logo_width_mm.valueChanged.connect(self._property_changed)
        self.font.currentIndexChanged.connect(self._property_changed)
        self.font_size.valueChanged.connect(self._property_changed)
        self.logo_size.valueChanged.connect(self._property_changed)
        self.opacity.valueChanged.connect(self._property_changed)
        self.rotation.valueChanged.connect(self._property_changed)
        self._sync_property_controls(None)
        return outer

    def _scrollable_form(self, rows: list[tuple[str, QWidget | QHBoxLayout]]) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setObjectName("propertiesScroll")
        scroll.setWidgetResizable(True)
        content = QWidget()
        form = QFormLayout(content)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setContentsMargins(12, 12, 12, 12)
        form.setVerticalSpacing(10)
        for label, field in rows:
            form.addRow(label, field)
        scroll.setWidget(content)
        return scroll

    def _discover_fonts(self) -> list[str]:
        directory = font_directory()
        return sorted(path.stem for path in directory.rglob("*.ttf")) or ["Arial"]

    def _populate_queue(self, jobs: list[tuple[Path, Path]]) -> None:
        if self._export_busy():
            return
        self.queue_table.setRowCount(0)
        self._uncounted_sources.clear()
        for source, destination in jobs:
            self._insert_queue_row(source, destination)
        self._refresh_batch_readiness()
        self._reset_batch_progress()
        self._update_pipeline()

    def _insert_queue_row(self, source: Path, destination: Path) -> None:
        source = source.resolve()  # One spelling per file, as build_jobs uses.
        row = self.queue_table.rowCount()
        self.queue_table.insertRow(row)
        has_destination = str(destination) != "."
        # Opening a PDF is slow, so only the first rows are counted right away.
        units = self._source_units(source) if row < _COUNTED_AT_ONCE else (
            self._page_counts.get(file_version(source))
        )
        values = [
            str(row + 1),
            source.name,
            units or "…",
            str(destination) if has_destination else "—",
            "0%",
            "Pending",
            "",
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column in (1, 3):
                item.setToolTip(value)
            if column == 3 and has_destination:
                item.setData(Qt.ItemDataRole.UserRole, str(destination))
            self.queue_table.setItem(row, column, item)
        self.queue_table.item(row, 1).setData(Qt.ItemDataRole.UserRole, str(source))
        self.queue_table.item(row, 4).setData(Qt.ItemDataRole.UserRole, 0)
        if units is None:
            self._uncounted_sources.append(source)
            self._count_timer.start()

    def _count_queued_pages(self) -> None:
        """Fill in page counts a few files at a time so a long queue never freezes the window."""
        rows = self._queue_rows()
        deadline = monotonic() + 0.03
        while self._uncounted_sources and monotonic() < deadline:
            source = self._uncounted_sources.popleft()
            row = rows.get(str(source))
            if row is not None:
                self.queue_table.item(row, 2).setText(self._source_units(source))
        if not self._uncounted_sources:
            self._count_timer.stop()

    def _batch_output_text_changed(self) -> None:
        if self._export_busy():
            return
        output_text = self.batch_output_folder.text().strip()
        if not output_text:
            self._clear_queue_destinations()
            self._update_output_folder_button()
            self._update_pipeline("เลือก Output Folder ก่อนเริ่มงาน")
            return
        output = Path(output_text)
        if not self._is_valid_output_folder(output):
            self._clear_queue_destinations()
            self._update_output_folder_button()
            self.statusBar().showMessage(f"Output Folder ไม่ถูกต้อง: {output}")
            self._update_pipeline("Output Folder ไม่ถูกต้อง")
            return
        self._update_output_folder_button()
        sources = self._queue_sources()
        if not sources:
            self._preferences.output_folder = output
            self._save_preferences()
            self._update_pipeline("จำ Output Folder แล้ว")
            return
        self._apply_output_folder(output)

    def _choose_batch_output(self) -> None:
        if self._export_busy():
            return
        initial = self.batch_output_folder.text().strip() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "เลือก Output Folder", initial)
        if not folder:
            return
        self._apply_output_folder(Path(folder), "Output Folder พร้อมแล้ว")

    def _clear_queue_destinations(self) -> None:
        """Forget old destinations so files never go to a folder no longer on screen."""
        for row in range(self.queue_table.rowCount()):
            item = self.queue_table.item(row, 3)
            item.setText("—")
            item.setToolTip("")
            item.setData(Qt.ItemDataRole.UserRole, None)
        self._refresh_batch_readiness()

    def _apply_output_folder(self, output: Path, summary: str | None = None) -> None:
        if output_is_inside_input(self._input_root, output):
            if self.batch_output_folder.text().strip() == str(output):
                self._clear_queue_destinations()
            self._update_output_folder_button()
            self.statusBar().showMessage("Output Folder ต้องไม่อยู่ภายใน Input Folder")
            self._update_pipeline("Output Folder ซ้อนอยู่ใน Input Folder")
            return
        self.batch_output_folder.setText(str(output))
        self._update_output_folder_button()
        self._preferences.output_folder = output
        self._save_preferences()
        sources = self._queue_sources()
        if sources:
            self._pending_batch_jobs = [
                self._destination_for(source, output, self._input_root) for source in sources
            ]
            self._populate_queue(self._pending_batch_jobs)
            self._refresh_batch_readiness()
        self._update_pipeline(summary)

    def _recursive_toggled(self, checked: bool) -> None:
        self.max_depth.setEnabled(checked)
        self.max_depth_slider.setEnabled(checked)

    def _page_filter_min_changed(self, value: int) -> None:
        if getattr(self, "_syncing_occurrence_controls", False):
            return
        self._syncing_occurrence_controls = True
        if self.page_filter_max.value() > 0 and value > self.page_filter_max.value():
            self.page_filter_max.setValue(value)
        self.page_filter_range_slider.setValues(value, self.page_filter_max.value() or 100)
        self._syncing_occurrence_controls = False
        self._page_filter_changed()

    def _page_filter_max_changed(self, value: int) -> None:
        if getattr(self, "_syncing_occurrence_controls", False):
            return
        self._syncing_occurrence_controls = True
        if value > 0 and value < self.page_filter_min.value():
            self.page_filter_min.setValue(value)
        self.page_filter_range_slider.setValues(self.page_filter_min.value(), value or 100)
        self._syncing_occurrence_controls = False
        self._page_filter_changed()

    def _page_filter_range_slider_changed(self, lower: int, upper: int) -> None:
        if getattr(self, "_syncing_occurrence_controls", False):
            return
        self._syncing_occurrence_controls = True
        self.page_filter_min.setValue(lower)
        if upper < 100 or self.page_filter_max.value() != 0:  # 0 means no upper limit.
            self.page_filter_max.setValue(upper)
        self._syncing_occurrence_controls = False
        self._page_filter_changed()

    def _page_filter_changed(self, _value: Any = None) -> None:
        if not hasattr(self, "page_filter_keyword"):
            return
        uses_rules = bool(self._rule_groups)
        self.page_filter_enabled.setEnabled(not uses_rules)
        self.page_choice.setEnabled(not uses_rules)
        enabled = self.page_filter_enabled.isChecked() and not uses_rules
        self.page_choice.show_expression(
            self.page_filter_ranges.text() if self.page_filter_enabled.isChecked() else ""
        )
        self.page_filter_keyword.setEnabled(enabled)
        usable = enabled and not self.page_filter_regex.isChecked()
        self.near_words_button.setEnabled(
            usable and bool(self.page_filter_keyword.text().strip())
        )
        self.page_filter_words_label.setText(
            self._accepted_words_text(self._page_filter_words if usable else ())
        )
        self.page_filter_ranges.setEnabled(enabled)
        self.page_filter_regex.setEnabled(enabled)
        self.page_filter_min.setEnabled(enabled)
        self.page_filter_max.setEnabled(enabled)
        self.page_filter_range_slider.setEnabled(enabled)
        self.test_page_filter_button.setEnabled(enabled)
        self.test_queue_filter_button.setEnabled(enabled)
        if uses_rules:
            self.page_filter_result.setText(_RULES_REPLACE_FILTER)
        elif not enabled:
            self.page_filter_result.setText("Search ปิดอยู่ — จะวาง overlay ทุกหน้า")
        else:
            self.page_filter_result.setText("เงื่อนไขเปลี่ยนแล้ว — กดทดสอบ Search อีกครั้ง")
        self._finished_summary = None
        if hasattr(self, "queue_table"):
            self._refresh_batch_readiness()
            self._refresh_preview()
        error = None if self._rule_groups else self._page_filter_error()
        if error:
            self._update_pipeline(error)

    def _page_filter_keyword_changed(self) -> None:
        self._page_filter_words = ()  # They were confirmed for another word.
        self._page_filter_changed()

    @staticmethod
    def _accepted_words_text(words: tuple[str, ...] | list[str]) -> str:
        return f"นับรวมคำเหล่านี้ด้วย: {', '.join(words)}" if words else ""

    def _find_page_filter_near_words(self) -> None:
        error = self._page_filter_error()
        rule = self._page_text_rule() or page_text_rule_from_options(
            **self._page_filter_settings()
        )
        if error or rule is None:
            self.page_filter_result.setText(error or "ใส่คำค้นก่อน")
            return
        words = self._choose_near_words(
            rule.keyword, rule.page_ranges, rule.matches_count, self._page_filter_words
        )
        if words is not None and words != self._page_filter_words:
            self._page_filter_words = words
            self._page_filter_changed()

    def _find_condition_near_words(self) -> None:
        group = self._active_rule_group()
        condition = self._active_rule_condition()
        if group is None or condition is None:
            return
        try:
            model = next(
                item
                for rule_group in self._rule_models()
                for branch in rule_group.branches
                for item in branch.conditions
                if item.id == condition["id"]
            )
            parse_page_ranges(str(group.get("page_ranges", "")))
        except (StopIteration, ValueError) as error:
            self.rule_diagnostic.setText(f"ตรวจสอบก่อนเริ่ม: {error}")
            return
        words = self._choose_near_words(
            model.keyword,
            str(group.get("page_ranges", "")),
            model.matches_count,
            model.accepted_words,
            show_effect=model.scope is RuleScope.PAGE,
        )
        if words is None or words == model.accepted_words:
            return
        if words:
            condition["accepted_words"] = list(words)
        else:
            condition.pop("accepted_words", None)
        self._rule_controls_changed()

    def _choose_near_words(
        self,
        keyword: str,
        page_ranges: str,
        matches_count: Callable[[int], bool],
        accepted: tuple[str, ...],
        *,
        show_effect: bool = True,
    ) -> tuple[str, ...] | None:
        """Scan the queued PDFs; return the confirmed words, or None when cancelled."""
        title = "หาคำใกล้เคียง"
        if not allowed_errors(keyword):
            QMessageBox.information(
                self, title, "คำค้นสั้นเกินไป คำสั้นคล้ายกับคำอื่นได้ง่าย จึงหาได้ตั้งแต่ 4 ตัวอักษรขึ้นไป"
            )
            return None
        sources = [path for path in self._queue_sources() if path.suffix.lower() == ".pdf"]
        if not sources and self._pdf_path is not None:
            sources = [self._pdf_path]
        if not sources:
            QMessageBox.information(self, title, "เพิ่มหรือเปิด PDF ก่อน")
            return None
        scan = NearMatchScan(keyword, matches_count, accepted=accepted)
        ranges = parse_page_ranges(page_ranges)
        unreadable: list[str] = []
        has_text = False
        # PyMuPDF is not thread-safe and the preview uses it, so stay on the UI thread.
        progress = QProgressDialog("กำลังอ่าน PDF...", "ยกเลิก", 0, len(sources), self)
        progress.setWindowTitle(title)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        try:
            for index, source in enumerate(sources):
                progress.setLabelText(f"กำลังอ่าน {source.name}")
                progress.setValue(index)
                try:
                    with fitz.open(source) as document:
                        for number, page in enumerate(document, 1):
                            if number % 20 == 0:
                                QApplication.processEvents()
                            if progress.wasCanceled():
                                return None
                            if page_in_ranges(number, ranges, document.page_count):
                                text = page.get_text("text")
                                has_text = has_text or bool(text.strip())
                                scan.add_page(source.name, number, text)
                except (RuntimeError, ValueError, OSError):
                    unreadable.append(source.name)
        finally:
            progress.close()
            progress.deleteLater()
        note = f" ({len(sources)} ไฟล์)"
        if unreadable:
            note += f" อ่านไม่ได้ {len(unreadable)} ไฟล์: {', '.join(unreadable[:3])}"
        if not has_text:
            note += "\nไม่พบข้อความใน PDF อาจเป็นไฟล์สแกน จึงค้นคำไม่ได้"
        dialog = NearWordsDialog(
            scan,
            keyword=keyword,
            note=note,
            show_effect=show_effect,
            ai_model=None if self._preferences.ai_mode == "off" else self._preferences.ai_model,
            ai_allowed=self._preferences.ai_send_words,
            parent=self,
        )
        confirmed = dialog.exec() == NearWordsDialog.DialogCode.Accepted
        words = dialog.selected_words() if confirmed else None
        dialog.deleteLater()
        return words

    def _page_choice_selected(self, expression: str) -> None:
        if expression == CUSTOM_PAGES:
            self.page_filter_enabled.setChecked(True)
            # The box may still hold a listed choice, which would switch the combo back.
            self.page_choice.setCurrentIndex(self.page_choice.findData(CUSTOM_PAGES))
            self.page_filter_ranges.setFocus()
            self.page_filter_ranges.selectAll()
            return
        self.page_filter_ranges.setText(expression)
        self.page_filter_enabled.setChecked(
            bool(expression)
            or (
                self.page_filter_enabled.isChecked()
                and bool(self.page_filter_keyword.text().strip())
            )
        )

    def _rule_page_choice_selected(self, expression: str) -> None:
        if expression == CUSTOM_PAGES:
            self.rule_page_ranges.setFocus()
            self.rule_page_ranges.selectAll()
            return
        self.rule_page_ranges.setText(expression)
        self._rule_controls_changed()

    def _update_ai_controls(self) -> None:
        for button in (self.page_filter_ai_button, self.rule_ai_button):
            button.setVisible(self._preferences.ai_mode != "off")

    def _open_ai_settings(self) -> None:
        dialog = AiSettingsDialog(
            mode=self._preferences.ai_mode,
            model=self._preferences.ai_model,
            send_words=self._preferences.ai_send_words,
            parent=self,
        )
        if dialog.exec() != AiSettingsDialog.DialogCode.Accepted:
            return
        self._preferences.ai_mode = dialog.ai_mode
        self._preferences.ai_model = dialog.model_id
        self._preferences.ai_send_words = dialog.send_words.isChecked()
        self._update_ai_controls()
        try:
            save_preferences(self._preferences)
        except OSError as error:
            QMessageBox.warning(self, "บันทึกการตั้งค่า AI ไม่สำเร็จ", str(error))

    def _open_rule_assistant(self) -> None:
        if self._preferences.ai_mode == "off":
            return
        dialog = RuleAssistantDialog(
            mode=self._preferences.ai_mode,
            model=self._preferences.ai_model,
            page_texts=self._preview_page_texts,
            apply_note=self._proposal_note,
            parent=self,
        )
        if dialog.exec() == RuleAssistantDialog.DialogCode.Accepted and dialog.proposal:
            self._apply_rule_proposal(dialog.proposal)
        dialog.deleteLater()

    def _preview_page_texts(self) -> list[str]:
        if self._pdf_path is None:
            return []
        with fitz.open(self._pdf_path) as document:
            return [page.get_text("text") for page in document]

    def _proposal_note(self, proposal: RuleProposal) -> str:
        """Say what applying will replace and what is still left to set up."""
        if self._rule_groups:
            return (
                "จะเพิ่มเป็น Rule Group ใหม่ที่ยังไม่มี Text/Logo กฎเดิมยังอยู่ครบ "
                "หลังกดใช้ ให้เพิ่ม Text/Logo ในแท็บ Layers"
            )
        if proposal.fits_page_filter:
            return "จะแทนที่ตัวกรองหน้าเดิม และใช้กับ Text/Logo ที่มีอยู่"
        if len(proposal.branches) > 1:
            return (
                "Text/Logo ที่มีอยู่จะใช้กับข้อ 1 ส่วนข้ออื่นยังว่าง "
                "หลังกดใช้ ให้เลือกแต่ละข้อแล้วเพิ่ม Text/Logo ในแท็บ Layers"
            )
        return "จะสร้างเป็น Rule Group และใช้กับ Text/Logo ที่มีอยู่"

    def _apply_rule_proposal(self, proposal: RuleProposal) -> None:
        if not self._rule_groups and proposal.fits_page_filter:
            condition = proposal.branches[0].conditions[0] if proposal.branches else None
            maximum = condition.max_occurrences if condition else None
            self._apply_page_filter_settings(
                {
                    "enabled": condition is not None or bool(proposal.page_ranges),
                    "keyword": condition.keyword if condition else "",
                    "use_regex": bool(condition and condition.use_regex),
                    "min_occurrences": condition.min_occurrences if condition else 0,
                    "max_occurrences": 0 if maximum is None else maximum,
                    "page_ranges": proposal.page_ranges,
                }
            )
            self.main_tabs.setCurrentIndex(1)
            self.batch_tabs.setCurrentIndex(1)
            self.statusBar().showMessage("ตั้งตัวกรองหน้าตามที่เสนอแล้ว")
            return
        layers = [] if self._rule_groups else deepcopy(self._overlays)
        if not self._rule_groups:
            self._legacy_overlays = self._overlays
        branches: list[dict[str, Any]] = []
        for branch in proposal.branches:
            conditions = []
            for condition in branch.conditions:
                item = self._new_condition(
                    keyword=condition.keyword,
                    use_regex=condition.use_regex,
                    scope=condition.scope.value,
                )
                item.update(
                    negate=condition.negate,
                    min_occurrences=condition.min_occurrences,
                    max_occurrences=condition.max_occurrences,
                )
                item["name"] = self._condition_summary(item)
                conditions.append(item)
            branches.append(self._proposal_branch(branch.name, branches, conditions))
            branches[-1]["condition_logic"] = branch.condition_logic.value
        if not branches:
            branches.append(self._proposal_branch("หน้าที่เลือก", branches, []))
        branches[0]["overlays"] = layers
        group = {
            "id": self._new_rule_id("rule", [item["id"] for item in self._rule_groups]),
            "name": f"AI {len(self._rule_groups) + 1}",
            "enabled": True,
            "keyword": "",
            "use_regex": False,
            "case_sensitive": False,
            "page_ranges": proposal.page_ranges,
            "scope": "page",
            "branches": branches,
        }
        self._rule_groups.append(group)
        self._active_rule_group_id = group["id"]
        self._active_rule_branch_id = branches[0]["id"]
        conditions = branches[0]["conditions"]
        self._active_condition_id = conditions[0]["id"] if conditions else None
        self._rebuild_rule_controls()
        self._activate_rule_branch()
        self.main_tabs.setCurrentIndex(0)
        self.rule_layer_tabs.setCurrentIndex(0)
        self.statusBar().showMessage("เพิ่ม Rule Group ตามที่ AI เสนอแล้ว")

    def _proposal_branch(
        self,
        name: str,
        existing: list[dict[str, Any]],
        conditions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        first = conditions[0] if conditions else {"min_occurrences": 0, "max_occurrences": 0}
        return {
            "id": self._new_rule_id("branch", [item["id"] for item in existing]),
            "name": name,
            "enabled": True,
            "is_else": not conditions,
            "min_occurrences": first["min_occurrences"],
            "max_occurrences": first["max_occurrences"],
            "condition_logic": "all",
            "conditions": conditions,
            "overlays": [],
        }

    def _test_page_filter_on_current_file(self) -> None:
        if self._rule_groups:
            self.page_filter_result.setText(_RULES_REPLACE_FILTER)
            return
        if not self.page_filter_enabled.isChecked():
            self.page_filter_result.setText("Search ปิดอยู่ — จะวาง overlay ทุกหน้า")
            return
        error = self._page_filter_error()
        if error:
            self.page_filter_result.setText(error)
            self._update_pipeline(error)
            return
        if self._pdf_path is None:
            self.page_filter_result.setText("เปิด PDF ก่อนทดสอบ Search")
            return
        rule = self._page_text_rule()
        if rule is None:
            self.page_filter_result.setText("ใส่คำหรือ regex ก่อนทดสอบ Search")
            return
        try:
            result = search_pdf_pages(self._pdf_path, rule, max_hits=20)
        except Exception as error:
            self.page_filter_result.setText(f"Search ล้มเหลว: {error}")
            return
        pages = ", ".join(str(hit.page_number) for hit in result.hits)
        hidden = result.matched_pages - len(result.hits)
        suffix = f" และอีก {hidden} หน้า" if hidden > 0 else ""
        if result.matched_pages:
            self.page_filter_result.setText(
                f"{self._pdf_path.name}: พบ {result.matched_pages}/{result.page_count} หน้า "
                f"รวม {result.total_occurrences} ครั้ง: หน้า {pages}{suffix} "
                f"({result.elapsed_seconds:.2f}s)"
            )
        else:
            self.page_filter_result.setText(
                f"{self._pdf_path.name}: ไม่พบหน้าที่ตรงเงื่อนไขใน {result.page_count} หน้า "
                f"({result.elapsed_seconds:.2f}s) — จะไม่วางลายน้ำในไฟล์นี้"
            )

    def _test_page_filter_on_queue(self) -> None:
        if self._rule_groups:
            self.page_filter_result.setText(_RULES_REPLACE_FILTER)
            return
        if not self.page_filter_enabled.isChecked():
            self.page_filter_result.setText("Search ปิดอยู่ — จะวาง overlay ทุกหน้า")
            return
        error = self._page_filter_error()
        if error:
            self.page_filter_result.setText(error)
            self._update_pipeline(error)
            return
        sources = self._queue_sources()
        if not sources:
            self.page_filter_result.setText("เพิ่ม PDF เข้า Queue ก่อนทดสอบทั้ง Queue")
            return
        rule = self._page_text_rule()
        if rule is None:
            self.page_filter_result.setText("ใส่คำหรือ regex ก่อนทดสอบ Search")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = search_pdf_batch(sources, rule, max_hits_per_file=3)
        except Exception as error:
            self.page_filter_result.setText(f"Search ทั้ง Queue ล้มเหลว: {error}")
            return
        finally:
            QApplication.restoreOverrideCursor()

        skipped = (
            f" | ข้ามรูปภาพ/ไฟล์ที่ไม่ใช่ PDF {result.skipped_non_pdf} ไฟล์"
            if result.skipped_non_pdf
            else ""
        )
        if result.pdf_count == 0:
            self.page_filter_result.setText("Queue นี้ไม่มี PDF ให้ค้นหา")
            return
        if result.matched_pages:
            self.page_filter_result.setText(
                f"ทั้ง Queue พบ {result.matched_files}/{result.pdf_count} PDF, "
                f"{result.matched_pages}/{result.page_count} หน้า, "
                f"รวม {result.total_occurrences} ครั้ง "
                f"({result.elapsed_seconds:.2f}s){skipped}"
            )
        else:
            self.page_filter_result.setText(
                f"ทั้ง Queue ไม่พบหน้าที่ตรงเงื่อนไขใน {result.pdf_count} PDF "
                f"รวม {result.page_count} หน้า ({result.elapsed_seconds:.2f}s){skipped}"
            )

    def _page_filter_error(self) -> str | None:
        return page_filter_error(
            enabled=self.page_filter_enabled.isChecked(),
            keyword=self.page_filter_keyword.text(),
            use_regex=self.page_filter_regex.isChecked(),
            page_ranges=self.page_filter_ranges.text(),
        )

    def _rule_error(self) -> str | None:
        if not self._rule_groups:
            return None
        try:
            issues = blocking_rule_issues(self._rule_models(export_only=True))
        except (TypeError, ValueError) as error:
            return str(error)
        return issues[0] if issues else None

    def _page_text_rule(self) -> PageTextRule | None:
        if self._rule_groups:
            return None
        return page_text_rule_from_options(
            enabled=self.page_filter_enabled.isChecked(),
            keyword=self.page_filter_keyword.text(),
            min_occurrences=self.page_filter_min.value(),
            max_occurrences=self.page_filter_max.value(),
            use_regex=self.page_filter_regex.isChecked(),
            page_ranges=self.page_filter_ranges.text(),
            accepted_words=self._page_filter_words,
        )

    def _save_preferences(self) -> None:
        """Remember folders and options; a read-only program folder must not stop the work."""
        try:
            save_preferences(self._preferences)
        except OSError as error:
            self.preferences_warning.setToolTip(str(error))
            self.preferences_warning.show()
        else:
            self.preferences_warning.hide()

    def _open_output_folder_preference_changed(self, checked: bool) -> None:
        self._preferences.open_output_folder_on_finish = checked
        self._save_preferences()

    def _update_output_folder_button(self) -> None:
        if not hasattr(self, "open_output_folder_button"):
            return
        output_text = self.batch_output_folder.text().strip()
        self.open_output_folder_button.setEnabled(
            bool(output_text) and self._is_valid_output_folder(Path(output_text))
        )

    def _open_output_folder_manual(self) -> None:
        output_text = self.batch_output_folder.text().strip()
        if output_text and self._is_valid_output_folder(Path(output_text)):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(output_text))))
            return
        self.statusBar().showMessage("Output Folder ไม่ถูกต้องหรือยังไม่ได้เลือก")

    def _preview_page_count(self) -> int:
        if self._document is not None:
            return self._document.page_count
        if self._image_path is not None:
            return 1
        return 0

    def _update_page_controls(self) -> None:
        if not hasattr(self, "preview_page_number"):
            return
        page_count = self._preview_page_count()
        has_pages = page_count > 0
        if has_pages:
            self._preview_page_index = min(max(0, self._preview_page_index), page_count - 1)
            current_page = self._preview_page_index + 1
            self.preview_page_number.blockSignals(True)
            self.preview_page_number.setRange(1, page_count)
            self.preview_page_number.setValue(current_page)
            self.preview_page_number.blockSignals(False)
            prefix = "รูปภาพ" if self._image_path is not None else "หน้า"
            self.page_label.setText(f"{prefix} {current_page} / {page_count}")
        else:
            self._preview_page_index = 0
            self.preview_page_number.blockSignals(True)
            self.preview_page_number.setRange(1, 1)
            self.preview_page_number.setValue(1)
            self.preview_page_number.blockSignals(False)
            self.page_label.setText("หน้า 0 / 0")
        can_change_pages = self._document is not None and page_count > 1
        self.preview_page_number.setEnabled(can_change_pages)
        self.previous_page_button.setEnabled(can_change_pages and self._preview_page_index > 0)
        self.next_page_button.setEnabled(
            can_change_pages and self._preview_page_index < page_count - 1
        )

    def _preview_page_number_changed(self, page_number: int) -> None:
        page_count = self._preview_page_count()
        if page_count <= 0:
            return
        next_index = min(max(0, page_number - 1), page_count - 1)
        if next_index == self._preview_page_index:
            return
        self._preview_page_index = next_index
        self._update_page_controls()
        self._refresh_preview()

    def _previous_preview_page(self) -> None:
        self.preview_page_number.setValue(self._preview_page_index)

    def _next_preview_page(self) -> None:
        self.preview_page_number.setValue(self._preview_page_index + 2)

    def _choose_batch_input_folder(self) -> None:
        if self._export_busy():
            return
        initial = self.batch_input_folder.text().strip() or str(
            self._preferences.pdf_folder or Path.home()
        )
        folder = QFileDialog.getExistingDirectory(self, "เลือก Input Folder", initial)
        if not folder:
            return
        self.batch_input_folder.setText(folder)
        self._load_input_folder_files()

    def _load_input_folder_files(self) -> None:
        if self._export_busy():
            return
        input_text = self.batch_input_folder.text().strip()
        if not input_text:
            self.statusBar().showMessage("กรุณาเลือกหรือวาง Input Folder")
            return
        input_root = Path(input_text)
        if not input_root.exists() or not input_root.is_dir():
            self.statusBar().showMessage(f"Input Folder ไม่ถูกต้อง: {input_root}")
            self._update_pipeline("Input Folder ไม่ถูกต้อง")
            return
        max_depth = self.max_depth.value() if self.recursive_input.isChecked() else 0
        sources = discover_supported_files(
            input_root,
            recursive=self.recursive_input.isChecked(),
            max_depth=max_depth,
        )
        found = len(sources)
        sources = [
            source
            for source in sources
            if not is_stamped_output(source, self._config.output_suffix)
        ]
        self._skipped_stamped_count = found - len(sources)
        if not sources:
            self._input_root = None
            self._populate_queue([])
            self.start_batch_action.setEnabled(False)
            if found:
                self.statusBar().showMessage(f"ทั้ง {found} ไฟล์ใน Folder นี้ประทับแล้ว")
                self._update_pipeline("ไม่มีไฟล์ใหม่ให้ประทับ")
            else:
                self.statusBar().showMessage("ไม่พบ PDF/Image ใน Input Folder")
                self._update_pipeline("ไม่พบไฟล์ที่รองรับ")
            return
        self._input_root = input_root
        self._preferences.pdf_folder = input_root
        self._save_preferences()
        self._load_source(sources[0])
        output_text = self.batch_output_folder.text().strip()
        if not output_text or not self._is_valid_output_folder(Path(output_text)):
            self._pending_batch_jobs = []
            self._populate_queue([(source, Path()) for source in sources])
            self.start_batch_action.setEnabled(False)
            self._update_pipeline("โหลดไฟล์แล้ว — รอ Output Folder")
            return
        output = Path(output_text)
        self._pending_batch_jobs = [
            self._destination_for(source, output, input_root) for source in sources
        ]
        self._populate_queue(self._pending_batch_jobs)
        self._refresh_batch_readiness()
        self.statusBar().showMessage(f"โหลดจาก Folder แล้ว {len(sources)} ไฟล์")
        self._update_pipeline()

    def _queue_sources(self) -> list[Path]:
        return [
            Path(self.queue_table.item(row, 1).data(Qt.ItemDataRole.UserRole))
            for row in range(self.queue_table.rowCount())
        ]

    def _queue_jobs_from_table(self) -> list[tuple[Path, Path]]:
        jobs: list[tuple[Path, Path]] = []
        for row in range(self.queue_table.rowCount()):
            source_item = self.queue_table.item(row, 1)
            destination_item = self.queue_table.item(row, 3)
            if source_item is None or destination_item is None:
                continue
            source_data = source_item.data(Qt.ItemDataRole.UserRole)
            destination_data = destination_item.data(Qt.ItemDataRole.UserRole)
            if not source_data or not destination_data:
                continue
            jobs.append((Path(source_data), Path(destination_data)))
        return jobs

    def _export_busy(self) -> bool:
        """The run owns the queue until thread cleanup, even after its final signal."""
        return self._thread is not None or self._worker is not None

    def _refresh_batch_readiness(self) -> None:
        busy = self._export_busy()
        for control in self._idle_controls:
            control.setEnabled(not busy)
        self._pending_batch_jobs = self._queue_jobs_from_table()
        rule_error = self._rule_error()
        filter_error = None if self._rule_groups else self._page_filter_error()
        readiness = evaluate_batch_readiness(
            has_jobs=bool(self._pending_batch_jobs),
            is_running=busy,
            page_filter_error=filter_error,
            has_effective_overlay=self._has_effective_overlay(),
            rule_error=rule_error,
        )
        reason = readiness.reason
        if reason == "missing_jobs" and self.queue_table.rowCount():
            # Files are queued but none has a destination yet.
            reason = "missing_output"
        self._batch_readiness_reason = reason
        self.start_batch_action.setEnabled(readiness.can_start)
        self._batch_block_detail = {
            "missing_output": self._output_folder_problem(),
            "invalid_rules": rule_error,
            "invalid_page_filter": filter_error,
            "missing_overlay": (
                "เปิด Rule Group และ Branch ที่มี Text/Logo อย่างน้อยหนึ่งชุด"
                if has_effective_overlay(all_rule_overlays(self._rule_groups))
                else None
            ),
        }.get(reason)
        start_message = (
            f"เริ่มไม่ได้: {self._batch_block_detail}"
            if self._batch_block_detail
            else blocked_start_message(reason)
        )
        self.start_batch_action.setToolTip(start_message)
        self.start_batch_action.setStatusTip(start_message)
        self._update_preview_files()
        self._update_queue_summary()
        self._update_pipeline()
        self._update_settings_title()

    def _output_folder_problem(self) -> str | None:
        """Why the folder on screen cannot be used, or None when none was entered."""
        text = self.batch_output_folder.text().strip()
        if not text:
            return None
        if not self._is_valid_output_folder(Path(text)):
            return f"หา Output Folder ไม่พบ: {text}"
        if output_is_inside_input(self._input_root, Path(text)):
            return "Output Folder อยู่ข้างใน Input Folder — เลือกโฟลเดอร์อื่น"
        return None

    def _destination_for(
        self,
        source: Path,
        output_folder: Path,
        input_root: Path | None = None,
    ) -> tuple[Path, Path]:
        job = build_jobs(
            [source],
            output_folder,
            suffix=self._config.output_suffix,
            preserve_subfolders=self.preserve_structure.isChecked(),
            input_root=input_root,
        )[0]
        return job.source, job.destination

    @staticmethod
    def _is_valid_output_folder(output: Path) -> bool:
        return output.exists() and output.is_dir()

    def _source_units(self, source: Path) -> str:
        if source.suffix.lower() in SUPPORTED_IMAGE_SUFFIXES:
            return "1"
        version = file_version(source)
        if version not in self._page_counts:
            try:
                with fitz.open(source) as document:
                    self._page_counts[version] = str(document.page_count)
            except Exception:
                return "?"
        return self._page_counts[version]

    def _queue_row_for_source(self, source_key: str) -> int | None:
        row = self._row_by_source.get(source_key, -1)
        if not (
            0 <= row < self.queue_table.rowCount()
            and self.queue_table.item(row, 1).data(Qt.ItemDataRole.UserRole) == source_key
        ):
            # The queue changed since the last look; progress events alone never change it.
            self._row_by_source = self._queue_rows()
        return self._row_by_source.get(source_key)

    def _queue_rows(self) -> dict[str, int]:
        return {
            self.queue_table.item(row, 1).data(Qt.ItemDataRole.UserRole): row
            for row in range(self.queue_table.rowCount())
        }

    def _update_queue_summary_soon(self) -> None:
        """Workers report many times a second; recounting a long queue each time is too slow."""
        if self._summary_timer.isActive():
            self._summary_outdated = True
            return
        self._update_queue_summary()
        self._summary_timer.start(250)

    def _update_outdated_summary(self) -> None:
        if self._summary_outdated:
            self._summary_outdated = False
            self._update_queue_summary()

    def _update_queue_file(self, source_key: str, status: str, progress: int) -> None:
        row = self._queue_row_for_source(source_key)
        if row is not None:
            progress = max(0, min(100, progress))
            self.queue_table.item(row, 4).setText(f"{progress}%")
            self.queue_table.item(row, 4).setData(Qt.ItemDataRole.UserRole, progress)
            if self._stop_requested and status in {"Pending", "Processing"}:
                status = "Stopping"
            self.queue_table.item(row, 5).setText(status)
            self._update_queue_summary_soon()

    def _update_queue_progress(self, source_key: str, current: int, total: int) -> None:
        row = self._queue_row_for_source(source_key)
        if row is None or self.queue_table.item(row, 5).text() in _FINAL_STATUSES:
            return  # Page progress can arrive after the file's final status.
        percent = int(current * 100 / total) if total else 0
        percent = max(0, min(100, percent))
        self.queue_table.item(row, 4).setData(Qt.ItemDataRole.UserRole, percent)
        self.queue_table.item(row, 4).setText(f"{percent}% ({current}/{total})")
        if percent < 100:
            self.queue_table.item(row, 5).setText(
                "Stopping" if self._stop_requested else "Processing"
            )
        self._update_queue_summary_soon()

    def _reset_batch_progress(self) -> None:
        if not hasattr(self, "batch_progress"):
            return
        self._finished_summary = None
        self.batch_progress.setValue(0)
        self.batch_progress.setFormat("ยังไม่ได้เริ่ม")

    def _update_batch_progress(self, percent: int, name: str) -> None:
        bounded = max(0, min(100, percent))
        self.batch_progress.setValue(bounded)
        self.batch_progress.setFormat(f"{bounded}%")  # A long name would squeeze out the bar.
        self.statusBar().showMessage(f"กำลังประมวลผล {bounded}% — {name}")

    def _running_rows(self) -> list[int]:
        """Rows of the current run; a retry may cover only part of the queue."""
        sources = {str(source) for source, _ in self._last_export_jobs}
        return [
            row for row in range(self.queue_table.rowCount())
            if self.queue_table.item(row, 1).data(Qt.ItemDataRole.UserRole) in sources
        ]

    def _mark_active_rows_stopping(self) -> None:
        for row in self._running_rows():
            status_item = self.queue_table.item(row, 5)
            if status_item is None or status_item.text() in {"Completed", "Failed"}:
                continue
            status_item.setText("Stopping")
        self._update_queue_summary()

    def _mark_unfinished_rows_cancelled(self) -> None:
        for row in self._running_rows():
            status_item = self.queue_table.item(row, 5)
            if status_item is None or status_item.text() in {"Completed", "Failed"}:
                continue
            status_item.setText("Cancelled")
        self._update_queue_summary()

    def _remove_queue_rows(self) -> None:
        if self._export_busy():
            QMessageBox.information(self, "กำลังประมวลผล", "หยุด Batch ก่อนลบรายการ")
            return
        rows = sorted({index.row() for index in self.queue_table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        removed_sources = {
            Path(self.queue_table.item(row, 1).data(Qt.ItemDataRole.UserRole)) for row in rows
        }
        for row in rows:
            self.queue_table.removeRow(row)
        for row in range(self.queue_table.rowCount()):
            self.queue_table.item(row, 0).setText(str(row + 1))
        self._finished_summary = None
        self._pending_batch_jobs = [
            job for job in self._pending_batch_jobs if job[0] not in removed_sources
        ]
        self._refresh_batch_readiness()
        self._update_pipeline()

    def _clear_queue(self) -> None:
        if self._export_busy():
            QMessageBox.information(self, "กำลังประมวลผล", "หยุด Batch ก่อนล้าง Queue")
            return
        self.queue_table.setRowCount(0)
        self._reset_batch_progress()
        self._pending_batch_jobs.clear()
        self._input_root = None
        self._skipped_stamped_count = 0
        self._refresh_batch_readiness()
        self._update_queue_summary()
        self._update_pipeline("ล้าง Queue แล้ว")

    def _font_path(self, name: str) -> Path | None:
        directory = font_directory()
        return next(directory.rglob(f"{name}.ttf"), None)

    def _select_input_files(self) -> None:
        if self._export_busy():
            return
        initial_folder = str(self._preferences.pdf_folder or Path.home())
        dialog = QFileDialog(self, "เลือก PDF/Image File(s)", initial_folder)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
        dialog.setNameFilter("Supported files (*.pdf *.png *.jpg *.jpeg)")
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        if dialog.exec() != QFileDialog.DialogCode.Accepted:
            return
        self._use_input_files(
            [
                Path(path)
                for path in dialog.selectedFiles()
                if Path(path).suffix.lower() in SUPPORTED_INPUT_SUFFIXES
            ]
        )

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if any(url.isLocalFile() for url in event.mimeData().urls()) and not self._export_busy():
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        # Finish the drop first: a question box here would freeze the source application.
        QTimer.singleShot(0, lambda: self._open_dropped(paths))

    def _open_dropped(self, paths: list[Path]) -> None:
        """Open a settings file, or replace the queue with the dropped files and folders."""
        if self._export_busy() or not paths:
            return
        if len(paths) == 1 and paths[0].suffix.lower() == ".toml":
            self._open_settings_file(paths[0])
            return
        if len(paths) == 1 and paths[0].is_dir():
            self.batch_input_folder.setText(str(paths[0]))
            self._load_input_folder_files()
            self.main_tabs.setCurrentIndex(1)
            return
        depth = self.max_depth.value() if self.recursive_input.isChecked() else 0
        sources: list[Path] = []
        for path in paths:
            if path.is_dir():
                sources.extend(discover_supported_files(
                    path, recursive=self.recursive_input.isChecked(), max_depth=depth
                ))
            elif path.suffix.lower() in SUPPORTED_INPUT_SUFFIXES:
                sources.append(path)
        sources = list(dict.fromkeys(sources))
        if not sources:
            self.statusBar().showMessage("ไฟล์ที่ลากมาไม่ใช่ PDF, รูปภาพ หรือ Settings")
            return
        self._use_input_files(sources)

    def _use_input_files(self, sources: list[Path]) -> None:
        """Replace the queue with these files."""
        sources = self._confirm_stamped_sources(sources)
        if not sources:
            return
        self._skipped_stamped_count = 0
        self._input_root = None
        self._preferences.pdf_folder = sources[0].parent
        self._save_preferences()
        if len(sources) == 1:
            self._load_source(sources[0])
            output_text = self.batch_output_folder.text().strip()
            destination = (
                self._destination_for(sources[0], Path(output_text))[1]
                if output_text and self._is_valid_output_folder(Path(output_text))
                else Path()
            )
            self._populate_queue([(sources[0], destination)])
            self._refresh_batch_readiness()
            self.statusBar().showMessage("เลือกแล้ว 1 ไฟล์")
            self._update_pipeline()
            return
        self._load_source(sources[0])
        output_text = self.batch_output_folder.text().strip()
        if not output_text or not self._is_valid_output_folder(Path(output_text)):
            self._pending_batch_jobs = []
            self._populate_queue([(source, Path()) for source in sources])
            self.start_batch_action.setEnabled(False)
            self.statusBar().showMessage(
                f"เลือกแล้ว {len(sources)} ไฟล์ — กรุณาตั้ง Output Folder ที่ถูกต้อง"
            )
            self._update_pipeline("เลือกไฟล์แล้ว — รอ Output Folder")
            return
        output_path = Path(output_text)
        self._pending_batch_jobs = [
            self._destination_for(source, output_path) for source in sources
        ]
        self._populate_queue(self._pending_batch_jobs)
        self._refresh_batch_readiness()
        self.statusBar().showMessage(f"เลือกแล้ว {len(sources)} ไฟล์ → {output_path}")
        self._update_pipeline()

    def _confirm_stamped_sources(self, sources: list[Path]) -> list[Path]:
        """Ask before stamping files that are already outputs of this app."""
        suffix = self._config.output_suffix
        stamped = [source for source in sources if is_stamped_output(source, suffix)]
        if not stamped:
            return sources
        names = "\n".join(source.name for source in stamped[:8])
        if len(stamped) > 8:
            names += f"\n… และอีก {len(stamped) - 8} ไฟล์"
        answer = QMessageBox.question(
            self,
            "มีไฟล์ที่ประทับแล้ว",
            f"ไฟล์ต่อไปนี้ประทับแล้ว ถ้าทำอีกครั้ง Text/Logo จะซ้อนกัน:\n{names}\n\n"
            "ต้องการข้ามไฟล์เหล่านี้หรือไม่? (กด No เพื่อประทับซ้ำ)",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.No:
            return sources
        if answer != QMessageBox.StandardButton.Yes:
            return []
        return [source for source in sources if source not in stamped]

    def _sync_preview_file(self) -> None:
        self.preview_file.setCurrentIndex(self.preview_file.findData(str(self._source_path)))

    def _load_source(self, source_path: Path, preview_overlays: bool = True) -> None:
        if source_path.suffix.lower() in SUPPORTED_IMAGE_SUFFIXES:
            self._load_image(source_path, preview_overlays)
        else:
            self._load_pdf(source_path, preview_overlays)

    def _load_pdf(self, pdf_path: Path, preview_overlays: bool = True) -> None:
        document = None
        pdf_path = pdf_path.resolve()
        try:
            # Keep the current file until the new one is known to be readable.
            document = fitz.open(pdf_path)
            if document.needs_pass:
                raise ValueError("ไฟล์นี้ตั้งรหัสผ่านไว้ ต้องปลดรหัสก่อนใช้งาน")
        except Exception as error:
            if document is not None:
                document.close()
            QMessageBox.critical(
                self, "เปิด PDF ไม่สำเร็จ", f"{pdf_path.name}\n{error}"
            )
            self._sync_preview_file()
            return
        try:
            if self._document is not None:
                self._document.close()
            self._document = document
            self._document_text = None
            self._page_cache.clear()
            self._source_path = pdf_path
            self._pdf_path = pdf_path
            self._image_path = None
            self._preview_bakes_overlays = preview_overlays
            self._preview_page_index = 0
            self.preview_title.setText(self._pdf_path.name)
            self._sync_preview_file()
            self._update_page_controls()
            self.statusBar().showMessage(f"เปิดไฟล์แล้ว: {self._pdf_path}")
            self._refresh_preview()
        except Exception as error:
            QMessageBox.critical(self, "เปิด PDF ไม่สำเร็จ", str(error))

    def _load_image(self, image_path: Path, preview_overlays: bool = True) -> None:
        if self._document is not None:
            self._document.close()
            self._document = None
        image_path = image_path.resolve()
        self._source_path = image_path
        self._pdf_path = None
        self._image_path = image_path
        self._preview_bakes_overlays = preview_overlays
        self._preview_page_index = 0
        self.preview_title.setText(image_path.name)
        self._sync_preview_file()
        self._update_page_controls()
        self.statusBar().showMessage(f"เปิดไฟล์แล้ว: {image_path}")
        self._refresh_preview()

    def _add_overlay(self, overlay_type: OverlayType) -> None:
        asset_path = ""
        if overlay_type is OverlayType.IMAGE:
            asset_path, _ = QFileDialog.getOpenFileName(
                self, "เลือก Logo", "", "Images (*.png *.jpg *.jpeg)"
            )
            if not asset_path:
                return
        self._append_overlay(overlay_type, asset_path)

    def _add_text_and_logo(self) -> None:
        asset_path, _ = QFileDialog.getOpenFileName(
            self, "เลือก Logo", "", "Images (*.png *.jpg *.jpeg)"
        )
        if not asset_path:
            return
        self._append_overlay(OverlayType.TEXT)
        self._append_overlay(OverlayType.IMAGE, asset_path)

    def _append_overlay(self, overlay_type: OverlayType, asset_path: str = "") -> None:
        if self._rule_groups and self._active_rule_branch() is None:
            self._add_rule_branch()  # Without a branch the new layer would belong to nothing.
        number = len(self._overlays) + 1
        item = {
            "id": new_overlay_id(overlay["id"] for overlay in self._overlays),
            "name": f"{'Text' if overlay_type is OverlayType.TEXT else 'Logo'} {number}",
            "enabled": True,
            "locked": False,
            "type": overlay_type,
            "position_mode": PositionMode.PRESET,
            "position": (
                Position.TOP_RIGHT
                if overlay_type is OverlayType.IMAGE
                else Position.MIDDLE_CENTER
            ),
            "x_percent": 50.0, "y_percent": 50.0,
            "x_mm": 0.0, "y_mm": 0.0, "anchor_mode": "top_left",
            "size_mode": "percent", "logo_width_mm": 25.0,
            "opacity": 100, "rotation": 0, "font_size": 32,
            "font": self.font.currentText(), "logo_size": 12,
            "text": "ข้อความตัวอย่าง" if overlay_type is OverlayType.TEXT else "",
            "asset_path": asset_path, "color": "#000000",
            "z_index": self._next_depth(),
        }
        self._overlays.insert(0, item)
        self._rebuild_overlay_list()
        self._select_overlay_by_id(item["id"])
        if self._rule_groups:
            self._rebuild_rule_controls(preserve_selection=True)
        self._overlay_content_changed()
        self._update_pipeline()

    def _overlay_content_changed(self) -> None:
        """Re-evaluate the start button after layers gain or lose exportable content."""
        self._finished_summary = None
        self._update_rule_diagnostic()
        self._refresh_batch_readiness()

    def _save_overlay_settings(self, *, save_as: bool = False) -> bool:
        self._commit_rule_edits()
        if not self._has_any_settings():
            QMessageBox.information(
                self,
                "ยังไม่มี Settings",
                "กรุณาเพิ่ม Text, Logo หรือเงื่อนไข ก่อนบันทึก Settings",
            )
            return False
        if self._settings_file is not None and not save_as:
            return self._save_overlay_settings_to_file(self._settings_file)
        initial = str(
            self._settings_file or self._settings_initial_folder() / "mtpdflogo-settings.toml"
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            "บันทึก Overlay Settings",
            initial,
            "MTPDFLogo settings (*.toml)",
        )
        if not path:
            return False
        target = Path(path)
        if target.suffix.lower() != ".toml":
            target = target.with_suffix(".toml")
        return self._save_overlay_settings_to_file(target)

    def _save_default_overlay_settings(self) -> None:
        self._commit_rule_edits()
        if not self._has_any_settings():
            QMessageBox.information(
                self,
                "ยังไม่มี Settings",
                "กรุณาเพิ่ม Text, Logo หรือเงื่อนไข ก่อนบันทึก Default",
            )
            return
        target = self._preferences.default_settings_file
        if target is None:
            initial_folder = self._settings_initial_folder()
            path, _ = QFileDialog.getSaveFileName(
                self,
                "บันทึก Default Overlay Settings",
                str(initial_folder / "default-mtpdflogo-settings.toml"),
                "MTPDFLogo settings (*.toml)",
            )
            if not path:
                return
            target = Path(path)
            if target.suffix.lower() != ".toml":
                target = target.with_suffix(".toml")
        elif target.exists():
            answer = QMessageBox.question(
                self,
                "บันทึกทับ Default Settings?",
                f"ต้องการบันทึกทับ Default Settings เดิมหรือไม่?\n{target}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        # Default is a copy: Ctrl+S keeps writing the file the user is working on.
        is_current = self._settings_file is None or self._settings_file == target
        if self._save_overlay_settings_to_file(target, as_current=is_current):
            self._preferences.default_settings_file = target
            self._save_preferences()
            self.statusBar().showMessage(f"บันทึก Default Settings แล้ว: {target}")

    def _save_overlay_settings_to_file(self, target: Path, *, as_current: bool = True) -> bool:
        groups, overlays = deepcopy((self._rule_groups, self._overlays))
        layers = all_rule_overlays(groups) if groups else overlays
        try:
            for layer in layers:
                stored = store_logo(target, layer["asset_path"])
                if stored != layer["asset_path"]:
                    layer["asset_source"] = layer.get("asset_source") or layer["asset_path"]
                    layer["asset_path"] = stored
            if groups:
                save_rule_preset(target, groups, self._job_options())
            else:
                save_overlay_preset(
                    target, overlays, self._page_filter_settings(), self._job_options()
                )
        except OSError as error:
            self.statusBar().showMessage(f"บันทึก Settings ไม่สำเร็จ: {target}")
            QMessageBox.critical(
                self, "บันทึก Settings ไม่สำเร็จ", f"ยังไม่ได้บันทึก\n{target}\n\n{error}"
            )
            return False
        if as_current:
            # From here on use the stored pictures, like a reopened file does.
            current = all_rule_overlays(self._rule_groups) if groups else self._overlays
            for layer, saved in zip(current, layers, strict=True):
                layer.update(saved)
            selected = self._selected_model()
            if selected is not None:
                self._show_logo_file(selected["asset_path"])
            self._mark_settings_saved(target)
        self._preferences.remember_settings_file(target)
        self._save_preferences()
        self._update_recent_settings_control()
        self.statusBar().showMessage(f"บันทึก Settings แล้ว: {target}")
        return True

    def _job_options(self) -> dict[str, Any]:
        """Folders and folder options that make a settings file a complete job."""
        return {
            # Hand-picked files are for one run, so they leave the saved folder as it is.
            "input_folder": str(self._input_root or self._job_input_folder),
            "output_folder": self.batch_output_folder.text().strip(),
            "recursive": self.recursive_input.isChecked(),
            "max_depth": self.max_depth.value(),
            "preserve_structure": self.preserve_structure.isChecked(),
        }

    def _apply_job_options(self, job: dict[str, Any] | None) -> str:
        """Restore a saved job; return a note when one of its folders is gone."""
        if job is None:
            return ""  # An older file: keep the folders on screen.
        controls = (
            self.recursive_input, self.max_depth, self.max_depth_slider, self.preserve_structure
        )
        for control in controls:
            control.blockSignals(True)
        self.recursive_input.setChecked(job["recursive"])
        self.max_depth.setValue(job["max_depth"])
        self.max_depth_slider.setValue(job["max_depth"])
        self.preserve_structure.setChecked(job["preserve_structure"])
        for control in controls:
            control.blockSignals(False)
        self._recursive_toggled(job["recursive"])
        self._job_input_folder = job["input_folder"]
        notes = []
        if job["output_folder"]:
            self.batch_output_folder.setText(job["output_folder"])
            if not self._is_valid_output_folder(Path(job["output_folder"])):
                notes.append("Output Folder หาไม่พบ")
        # Files picked by hand stay; files from the previous job's folder must not.
        if self._input_root is not None or self.queue_table.rowCount() == 0:
            if self._input_root is not None:
                self._clear_queue()
            if job["input_folder"]:
                self.batch_input_folder.setText(job["input_folder"])
                if Path(job["input_folder"]).is_dir():
                    self._load_input_folder_files()
                else:
                    notes.append("Input Folder หาไม่พบ")
        if self.batch_output_folder.text().strip():
            self._batch_output_text_changed()
        self._update_pipeline()
        return " | " + ", ".join(notes) if notes else ""

    def _settings_state(self) -> Any:
        """Everything worth a save prompt; the input folder changes with every job run."""
        options = {key: value for key, value in self._job_options().items()
                   if key != "input_folder"}
        if self._rule_groups:
            return "rules", self._rule_groups, options
        return "plain", self._overlays, self._page_filter_settings(), options

    def _settings_modified(self) -> bool:
        if self._settings_file is None:
            return self._has_any_settings()
        return self._settings_state() != self._saved_state

    def _mark_settings_saved(self, path: Path) -> None:
        self._settings_file = path
        self._saved_state = deepcopy(self._settings_state())
        self._update_settings_title()

    def _update_settings_title(self, *_args: Any) -> None:
        modified = self._settings_modified()
        if self._settings_file is None and not modified:
            self.setWindowTitle("MTPDFLogo — PDF Overlay Studio")
        else:
            name = self._settings_file.stem if self._settings_file else "ยังไม่ได้ตั้งชื่อ"
            self.setWindowTitle(f"{name}[*] — MTPDFLogo")
        self.setWindowModified(modified)
        if self._finished_summary is not None and self._settings_state() != self._finished_state:
            self._finished_summary = None  # The last result no longer describes the screen.
            self._update_pipeline()

    def _may_discard_settings(self) -> bool:
        """Offer to save before the current settings are replaced or the window closes."""
        self._commit_rule_edits()
        if not self._settings_modified():
            return True
        answer = self._ask_unsaved()
        if answer == "save":
            return self._save_overlay_settings()
        return answer == "discard"

    def _ask_unsaved(self) -> str:
        name = f"“{self._settings_file.stem}”" if self._settings_file else "ชุดนี้"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("ยังไม่ได้บันทึก Settings")
        box.setText(f"บันทึกการแก้ไขใน {name} ก่อนหรือไม่?")
        save = box.addButton("บันทึก", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("ไม่บันทึก", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("ยกเลิก", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        return "save" if clicked is save else "discard" if clicked is discard else "cancel"

    def _open_settings_file(self, source: Path) -> bool:
        if self._export_busy():
            QMessageBox.information(self, "กำลังประมวลผล", "รอให้ Batch เสร็จก่อนเปิดชุดอื่น")
            return False
        return self._may_discard_settings() and self._load_overlay_settings_file(source)

    def _set_startup_mode(self, mode: str) -> None:
        self._preferences.startup_settings = mode
        self._save_preferences()
        self.statusBar().showMessage(
            f"เมื่อเปิดโปรแกรม: {self.startup_actions[mode].text()}"
        )

    def open_startup_settings(self) -> None:
        """Continue with the file the user chose to start from, if there is one."""
        mode = self._preferences.startup_settings
        recent = self._preferences.recent_settings_files
        source = {
            "last": recent[0] if recent else None,
            "default": self._preferences.default_settings_file,
        }.get(mode)
        if source is None:
            return
        if not source.exists():
            self.statusBar().showMessage(f"เปิด Settings เดิมไม่ได้ หาไฟล์ไม่พบ: {source}")
            return
        self._load_overlay_settings_file(source)

    def _load_overlay_settings(self) -> None:
        initial_folder = self._settings_initial_folder()
        path, _ = QFileDialog.getOpenFileName(
            self,
            "โหลด Overlay Settings",
            str(initial_folder),
            "MTPDFLogo settings (*.toml)",
        )
        if not path:
            return
        self._open_settings_file(Path(path))

    def _load_default_overlay_settings(self) -> None:
        target = self._preferences.default_settings_file
        if target is None:
            QMessageBox.information(
                self,
                "ยังไม่มี Default Settings",
                "กรุณากด บันทึก Default ก่อน",
            )
            return
        if not target.exists():
            self.statusBar().showMessage(f"Default Settings หาไม่พบ: {target}")
            QMessageBox.warning(self, "Default Settings หาไม่พบ", str(target))
            return
        self._open_settings_file(target)

    def _load_recent_overlay_settings(self, index: int) -> None:
        path = self.recent_settings.itemData(index)
        if not path:
            return
        source = Path(path)
        if not source.exists():
            self._preferences.recent_settings_files = [
                item for item in self._preferences.recent_settings_files if item != source
            ]
            self._save_preferences()
            self._update_recent_settings_control()
            self.statusBar().showMessage(f"Recent Settings หาไม่พบ: {source.name}")
            QMessageBox.warning(self, "Recent Settings หาไม่พบ", str(source))
            return
        self._open_settings_file(source)
        self.recent_settings.setCurrentIndex(0)

    def _load_overlay_settings_file(self, source: Path) -> bool:
        try:
            if is_rule_preset(source):
                return self._load_rule_settings_file(source)
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "โหลด Settings ไม่สำเร็จ", str(error))
            return False
        try:
            loaded = ensure_unique_overlay_ids(load_overlay_preset(source))
            front_first(loaded)
            page_filter = load_page_filter_options(source)
            job = load_job(source)
        except Exception as error:
            QMessageBox.critical(self, "โหลด Settings ไม่สำเร็จ", str(error))
            return False
        missing_logos = self._missing_logo_paths(loaded)
        self._preferences.remember_settings_file(source)
        self._save_preferences()
        self._update_recent_settings_control()
        self._rule_groups = []
        self._active_rule_group_id = None
        self._active_rule_branch_id = None
        self._active_condition_id = None
        self._legacy_overlays = loaded
        self._overlays = self._legacy_overlays
        self._rebuild_rule_controls()
        self._rebuild_overlay_list()
        self._apply_page_filter_settings(page_filter)
        self._refresh_preview()
        note = self._apply_job_options(job)
        self._mark_settings_saved(source)
        self.statusBar().showMessage(
            f"โหลด Settings: {source.name} ({len(loaded)} รายการ){note}"
        )
        if missing_logos:
            QMessageBox.warning(
                self,
                "Logo ใน Settings หาไม่พบ",
                "ไฟล์ Logo ต่อไปนี้ไม่มีอยู่แล้ว:\n" + "\n".join(missing_logos[:8]),
            )
        return True

    def _load_rule_settings_file(self, source: Path) -> bool:
        try:
            groups = load_rule_preset(source)
            job = load_job(source)
            branches = [branch for group in groups for branch in group.get("branches", [])]
            for branch in branches:
                branch["overlays"] = ensure_unique_overlay_ids(branch.get("overlays", []))
            front_first(*(branch["overlays"] for branch in branches))
        except Exception as error:
            QMessageBox.critical(self, "โหลด Rule Settings ไม่สำเร็จ", str(error))
            return False
        self._rule_groups = groups
        self._active_rule_group_id = groups[0]["id"] if groups else None
        first_group = self._active_rule_group()
        self._active_rule_branch_id = (
            first_group["branches"][0]["id"]
            if first_group and first_group["branches"]
            else None
        )
        first_branch = self._active_rule_branch()
        self._active_condition_id = (
            first_branch.get("conditions", [])[0]["id"]
            if first_branch and first_branch.get("conditions")
            else None
        )
        self._preferences.remember_settings_file(source)
        self._save_preferences()
        self._update_recent_settings_control()
        self._rebuild_rule_controls()
        self._activate_rule_branch()
        note = self._apply_job_options(job)
        self._mark_settings_saved(source)
        missing = self._missing_logo_paths(all_rule_overlays(groups))
        self.statusBar().showMessage(
            f"โหลด Multi-Rule Settings: {source.name} ({len(groups)} Groups){note}"
        )
        if missing:
            QMessageBox.warning(
                self,
                "Logo ใน Settings หาไม่พบ",
                "ไฟล์ Logo ต่อไปนี้ไม่มีอยู่แล้ว:\n" + "\n".join(missing[:8]),
            )
        return True

    def _has_any_settings(self) -> bool:
        return bool(
            self._rule_groups or self._overlays or self.page_filter_enabled.isChecked()
        )

    def _page_filter_settings(self) -> dict[str, Any]:
        return {
            "enabled": self.page_filter_enabled.isChecked(),
            "keyword": self.page_filter_keyword.text(),
            "use_regex": self.page_filter_regex.isChecked(),
            "min_occurrences": self.page_filter_min.value(),
            "max_occurrences": self.page_filter_max.value(),
            "page_ranges": self.page_filter_ranges.text(),
            **({"accepted_words": self._page_filter_words} if self._page_filter_words else {}),
        }

    def _apply_page_filter_settings(self, settings: dict[str, Any]) -> None:
        controls = [
            self.page_filter_enabled,
            self.page_filter_keyword,
            self.page_filter_regex,
            self.page_filter_min,
            self.page_filter_max,
            self.page_filter_range_slider,
            self.page_filter_ranges,
        ]
        for control in controls:
            control.blockSignals(True)
        self.page_filter_enabled.setChecked(bool(settings.get("enabled", False)))
        self.page_filter_keyword.setText(str(settings.get("keyword", "")))
        self.page_filter_regex.setChecked(bool(settings.get("use_regex", False)))
        self.page_filter_min.setValue(int(settings.get("min_occurrences", 0)))
        self.page_filter_max.setValue(int(settings.get("max_occurrences", 100)))
        self.page_filter_range_slider.setValues(
            self.page_filter_min.value(),
            self.page_filter_max.value() or 100,
        )
        self.page_filter_ranges.setText(str(settings.get("page_ranges", "")))
        self._page_filter_words = tuple(settings.get("accepted_words") or ())
        for control in controls:
            control.blockSignals(False)
        self._page_filter_changed()

    def _settings_initial_folder(self) -> Path:
        folder = self._preferences.settings_folder
        if folder and folder.exists() and folder.is_dir():
            return folder
        folder = preferences_path().parent
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            return Path.home()
        return folder

    def _update_recent_settings_control(self) -> None:
        if not hasattr(self, "recent_settings"):
            return
        self.recent_settings.blockSignals(True)
        self.recent_settings.clear()
        recent = self._preferences.recent_settings_files
        names = [path.name for path in recent]
        self.recent_settings.addItem(f"Settings ล่าสุด ({len(recent)})", "")
        for path in recent:
            # The folder tells apart files with the same name.
            label = path.name if names.count(path.name) == 1 else f"{path.name} — {path.parent}"
            self.recent_settings.addItem(label, str(path))
            self.recent_settings.setItemData(
                self.recent_settings.count() - 1,
                str(path),
                Qt.ItemDataRole.ToolTipRole,
            )
        self.recent_settings.setEnabled(bool(recent))
        # The open list is as wide as its longest entry, not as the narrow toolbar box.
        popup = self.recent_settings.view()
        popup.setMinimumWidth(min(700, popup.sizeHintForColumn(0) + 40))
        self.recent_settings.blockSignals(False)

    @staticmethod
    def _missing_logo_paths(overlays: list[dict[str, Any]]) -> list[str]:
        return missing_logo_paths(overlays)

    def _has_effective_overlay(self) -> bool:
        return has_effective_overlay(self._enabled_rule_overlays())

    def _enabled_rule_overlays(self) -> list[dict[str, Any]]:
        if not self._rule_groups:
            return self._overlays
        return [
            overlay
            for group in self._rule_groups
            if group.get("enabled", True)
            for branch in group.get("branches", [])
            if branch.get("enabled", True)
            for overlay in branch.get("overlays", [])
        ]

    @staticmethod
    def _rule_group_is_executable(group: dict[str, Any]) -> bool:
        return bool(group.get("enabled", True)) and any(
            branch.get("enabled", True)
            and has_effective_overlay(branch.get("overlays", []))
            for branch in group.get("branches", [])
        )

    def _rule_models(self, *, export_only: bool = False) -> list[Any]:
        groups = (
            [group for group in self._rule_groups if self._rule_group_is_executable(group)]
            if export_only
            else self._rule_groups
        )
        return rule_groups_to_models(groups, self._font_path)

    def _show_about_dev(self) -> None:
        QMessageBox.about(self, "About Dev", self._about_dev_text())

    @staticmethod
    def _about_dev_text() -> str:
        return (
            "MTPDFLogo — PDF/Image Overlay Studio\n"
            f"{_version_text()}\n\n"
            "Developer: Masteriii (MT)\n"
            "Role: Senior software/process engineering driven development\n"
            "Focus: Batch watermark workflow, reliable presets, and cross-platform usability\n\n"
            "Privacy note: This About page intentionally avoids personal contact details "
            "or identity-sensitive information."
        )

    def _rebuild_overlay_list(self) -> None:
        repaired = ensure_unique_overlay_ids(self._overlays)
        if [item["id"] for item in repaired] != [item.get("id") for item in self._overlays]:
            self._overlays = repaired
            branch = self._active_rule_branch()
            if branch is not None:
                branch["overlays"] = self._overlays
            elif not self._rule_groups:
                self._legacy_overlays = self._overlays
        self._updating_properties = True
        self.overlay_list.clear()
        for index, item in enumerate(self._overlays, 1):
            label = "Text" if item["type"] is OverlayType.TEXT else "Logo"
            item.setdefault("name", f"{label} {index}")
            item.setdefault("enabled", True)
            item.setdefault("locked", False)
            item.setdefault("z_index", index - 1)
            lock_prefix = "🔒 " if item["locked"] else ""
            list_item = QListWidgetItem(lock_prefix + str(item["name"]))
            list_item.setData(Qt.ItemDataRole.UserRole, item["id"])
            list_item.setFlags(list_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            list_item.setCheckState(
                Qt.CheckState.Checked if item["enabled"] else Qt.CheckState.Unchecked
            )
            self.overlay_list.addItem(list_item)
        if self.overlay_list.count():
            self.overlay_list.setCurrentRow(0)
        self._updating_properties = False

    def _selected_model(self) -> dict[str, Any] | None:
        current = self.overlay_list.currentItem()
        if current is None:
            return None
        item_id = current.data(Qt.ItemDataRole.UserRole)
        return next((item for item in self._overlays if item["id"] == item_id), None)

    def _select_overlay_by_id(self, overlay_id: str) -> None:
        for row in range(self.overlay_list.count()):
            list_item = self.overlay_list.item(row)
            if list_item.data(Qt.ItemDataRole.UserRole) == overlay_id:
                if self.overlay_list.currentRow() != row:
                    self.overlay_list.setCurrentRow(row)
                return

    def _select_overlay_from_preview(self, overlay_id: str) -> None:
        # Selecting must not delete the graphics item handling the mouse event.
        self._selecting_preview = True
        try:
            self._select_overlay_by_id(overlay_id)
        finally:
            self._selecting_preview = False
        model = next((item for item in self._overlays if item["id"] == overlay_id), None)
        locked = bool(model and model.get("locked", False))
        for graphic in self._scene.items():
            if isinstance(graphic, DraggablePixmapItem):
                selected = graphic.overlay_id == overlay_id
                graphic.setSelected(selected)
                for child in graphic.childItems():
                    if isinstance(child, OverlayResizeHandle):
                        child.setVisible(selected and not locked)

    def _bounded_resize_factor(self, overlay_id: str, factor: float) -> float:
        item = next((item for item in self._overlays if item["id"] == overlay_id), None)
        if item is None:
            return 1.0
        is_text = item["type"] is OverlayType.TEXT
        physical = not is_text and item.get("size_mode") == "mm"
        control = self.font_size if is_text else (
            self.logo_width_mm if physical else self.logo_size
        )
        value = item["font_size" if is_text else "logo_width_mm" if physical else "logo_size"]
        size = max(control.minimum(), min(
            control.maximum(), round(value * factor, 3 if physical else 0)
        ))
        return size / value

    def _resize_anchor_scene(self, overlay_id: str, graphic: Any) -> Any:
        """Return the visual point that must stay fixed during mouse resize."""
        item = next((item for item in self._overlays if item["id"] == overlay_id), None)
        if (item is not None
                and item.get("position_mode") is PositionMode.FIXED_MM
                and item.get("anchor_mode", "top_left") == "top_left"):
            return graphic.sceneBoundingRect().topLeft()
        return graphic.mapToScene(graphic.boundingRect().center())

    def _commit_overlay_resize(self, overlay_id: str, factor: float) -> None:
        item = next((item for item in self._overlays if item["id"] == overlay_id), None)
        if item is None:
            return
        factor = self._bounded_resize_factor(overlay_id, factor)
        field = "font_size" if item["type"] is OverlayType.TEXT else (
            "logo_width_mm" if item.get("size_mode") == "mm" else "logo_size"
        )
        item[field] = (
            round(item[field] * factor, 3) if field == "logo_width_mm"
            else round(item[field] * factor)
        )
        self._select_overlay_by_id(overlay_id)
        self._select_overlay(self.overlay_list.currentRow())
        self._refresh_batch_readiness()
        self.statusBar().showMessage("ปรับขนาดแล้ว — ค่านี้ใช้กับ Preview, Settings และ Export")

    def _select_overlay(self, _row: int) -> None:
        item = self._selected_model()
        self._updating_properties = True
        if item is None:
            self.selected_item_label.setText("ยังไม่มีรายการที่เลือก — กด + Text หรือ + Logo")
            self.type_value.setText("—")
            self.text_input.clear()
            self._show_logo_file("")
            self.opacity_label.setText("—")
            self.color_button.setText("เลือกสี")
            self.color_button.setStyleSheet("")
        else:
            is_text = item["type"] is OverlayType.TEXT
            selected = self.overlay_list.currentItem()
            self.selected_item_label.setText(
                f"กำลังแก้: {selected.text() if selected else item['id']}"
            )
            self.type_value.setText("Text" if is_text else "Logo")
            self.text_input.setText(item["text"])
            self._show_logo_file(item["asset_path"])
            self.position.setCurrentIndex(self.position.findData(item["position"]))
            self.position_mode.setCurrentIndex(
                self.position_mode.findData(item.get("position_mode", PositionMode.PRESET))
            )
            self.x_percent.setValue(float(item.get("x_percent", 50.0)))
            self.y_percent.setValue(float(item.get("y_percent", 50.0)))
            self.x_mm.setValue(float(item.get("x_mm", 0)))
            self.y_mm.setValue(float(item.get("y_mm", 0)))
            self.anchor_mode.setCurrentIndex(
                self.anchor_mode.findData(item.get("anchor_mode", "top_left"))
            )
            self.logo_size_mode.setCurrentIndex(
                self.logo_size_mode.findData(item.get("size_mode", "percent"))
            )
            self.logo_width_mm.setValue(float(item.get("logo_width_mm", 25)))
            if item["font"] and self.font.findText(item["font"]) < 0:
                self.font.addItem(item["font"])
            self.font.setCurrentText(item["font"])
            self.font_size.setValue(item["font_size"])
            self.logo_size.setValue(item["logo_size"])
            self.opacity.setValue(item["opacity"])
            self.opacity_label.setText(f"{item['opacity']}%")
            self.rotation.setValue(item["rotation"])
            self._set_color_button(item["color"])
        self._sync_property_controls(item)
        self._updating_properties = False
        if not getattr(self, "_selecting_preview", False):
            self._refresh_preview()

    def _sync_property_controls(self, item: dict[str, Any] | None) -> None:
        has_item = item is not None
        is_text = has_item and item["type"] is OverlayType.TEXT
        is_logo = has_item and item["type"] is OverlayType.IMAGE
        for control in (self.position, self.opacity, self.rotation):
            control.setEnabled(has_item)
        position_mode = (
            item.get("position_mode", PositionMode.PRESET) if item else PositionMode.PRESET
        )
        is_absolute = has_item and position_mode is PositionMode.ABSOLUTE
        is_fixed = has_item and position_mode is PositionMode.FIXED_MM
        if is_absolute:
            self.fixed_position_hint.setText(
                "โหมดนี้อิงเปอร์เซ็นต์ของทั้งหน้า: A4 และ Legal จะห่างจากขอบไม่เท่ากัน"
            )
        elif is_fixed and item.get("anchor_mode", "top_left") == "top_left":
            self.fixed_position_hint.setText(
                "จุด (0,0) คือมุมซ้ายบนของหน้าและของรายการ; X ไปขวา, Y ลงล่าง"
            )
        elif is_fixed:
            self.fixed_position_hint.setText(
                "Settings เดิม: X/Y วัดถึงจุดกึ่งกลางรายการจากมุมซ้ายบนของหน้า"
            )
        elif is_logo and item.get("size_mode") == "mm":
            self.fixed_position_hint.setText(
                "ขนาด Logo คงที่แล้ว แต่ตำแหน่งยังใช้โหมดที่เลือกด้านบน"
            )
        self.position_mode.setEnabled(has_item)
        self.x_percent.setEnabled(is_absolute)
        self.y_percent.setEnabled(is_absolute)
        self.reset_to_preset.setEnabled(is_absolute or is_fixed)
        self.x_mm.setEnabled(is_fixed)
        self.y_mm.setEnabled(is_fixed)
        self.anchor_mode.setEnabled(is_fixed)
        self.logo_size_mode.setEnabled(is_logo)
        self.logo_width_mm.setEnabled(is_logo)
        self.text_input.setEnabled(is_text)
        self.token_button.setEnabled(is_text)
        self.font.setEnabled(is_text)
        self.font_size.setEnabled(is_text)
        self.color_button.setEnabled(is_text)
        self.logo_button.setEnabled(is_logo)
        self.logo_value.setEnabled(is_logo)
        self.logo_size.setEnabled(is_logo)
        for control, visible in (
            (self.text_input, is_text), (self.token_button, is_text), (self.font, is_text),
            (self.font_size, is_text), (self.color_button, is_text),
            (self.logo_button, is_logo), (self.logo_value, is_logo),
            (self.logo_size, is_logo and item.get("size_mode", "percent") == "percent"),
            (self.logo_size_mode, is_logo),
            (self.logo_width_mm, is_logo and item.get("size_mode") == "mm"),
            (self.x_percent, is_absolute), (self.y_percent, is_absolute),
            (self.x_mm, is_fixed), (self.y_mm, is_fixed),
            (self.anchor_mode, is_fixed),
            (self.fixed_position_hint, is_absolute or is_fixed
             or (is_logo and item.get("size_mode") == "mm")),
        ):
            for form in self.properties_tabs.findChildren(QFormLayout):
                if form.indexOf(control) >= 0:
                    form.setRowVisible(control, bool(visible))

    def _show_logo_file(self, path: str) -> None:
        """A long path cannot wrap and would push the buttons out of the panel."""
        self.logo_value.setText(Path(path).name if path else "ยังไม่ได้เลือกไฟล์")
        self.logo_value.setToolTip(path)

    def _set_color_button(self, color_name: str) -> None:
        color = QColor(color_name)
        red, green, blue = color.red(), color.green(), color.blue()
        contrast = "#ffffff" if (red * 299 + green * 587 + blue * 114) < 128000 else "#000000"
        self.color_button.setText(color_name)
        self.color_button.setStyleSheet(
            f"background-color: {color_name}; color: {contrast};"
        )

    def _property_changed(self, _value: Any = None) -> None:
        if self._updating_properties:
            return
        item = self._selected_model()
        if item is None:
            return
        position = self.position.currentData()
        had_content = has_effective_overlay([item])
        item.update(
            text=self.text_input.text(), position=Position(str(position)),
            font=self.font.currentText(), font_size=self.font_size.value(),
            logo_size=self.logo_size.value(), opacity=self.opacity.value(),
            rotation=self.rotation.value(),
            logo_width_mm=self.logo_width_mm.value(),
        )
        self.opacity_label.setText(f"{self.opacity.value()}%")
        self._refresh_preview()
        if self._finished_summary is not None:
            self._finished_summary = None
            self._update_pipeline()
        if has_effective_overlay([item]) != had_content:
            self._overlay_content_changed()

    def _preset_position_changed(self, _value: Any = None) -> None:
        if self._updating_properties:
            return
        item = self._selected_model()
        if item is None:
            return
        position = self.position.currentData()
        item["position"] = Position(str(position))
        item["position_mode"] = PositionMode.PRESET
        self._updating_properties = True
        self.position_mode.setCurrentIndex(self.position_mode.findData(PositionMode.PRESET))
        self._updating_properties = False
        self._sync_property_controls(item)
        self._refresh_preview()

    def _position_mode_changed(self, _value: Any = None) -> None:
        if self._updating_properties:
            return
        item = self._selected_model()
        if item is None:
            return
        mode = self.position_mode.currentData()
        if mode == PositionMode.FIXED_MM or (
            mode == PositionMode.ABSOLUTE
            and item.get("position_mode") != PositionMode.ABSOLUTE
        ):
            graphic = next((g for g in self._scene.items()
                            if getattr(g, "overlay_id", None) == item["id"]
                            and isinstance(g, DraggablePixmapItem)), None)
            if graphic is not None:
                anchor_mode = item.get("anchor_mode", "top_left")
                reference = (
                    graphic.sceneBoundingRect().topLeft()
                    if anchor_mode == "top_left"
                    else graphic.mapToScene(graphic.boundingRect().center())
                )
                units = self._preview_units_per_mm(self._scene.sceneRect().width())
                item["x_mm"] = round(max(0, reference.x() / units), 3)
                item["y_mm"] = round(max(0, reference.y() / units), 3)
                center = graphic.mapToScene(graphic.boundingRect().center())
                item["x_percent"], item["y_percent"] = point_to_percent(
                    x=center.x(), y=center.y(),
                    page_width=self._scene.sceneRect().width(),
                    page_height=self._scene.sceneRect().height(),
                )
        item["position_mode"] = PositionMode(str(mode))
        item.setdefault("x_percent", self.x_percent.value())
        item.setdefault("y_percent", self.y_percent.value())
        self._select_overlay(self.overlay_list.currentRow())

    def _anchor_mode_changed(self, _value: Any = None) -> None:
        if self._updating_properties:
            return
        item = self._selected_model()
        if item is None or item.get("position_mode") is not PositionMode.FIXED_MM:
            return
        graphic = next((
            candidate for candidate in self._scene.items()
            if getattr(candidate, "overlay_id", None) == item["id"]
            and isinstance(candidate, DraggablePixmapItem)
        ), None)
        anchor_mode = str(self.anchor_mode.currentData())
        if graphic is not None:
            reference = (
                graphic.sceneBoundingRect().topLeft()
                if anchor_mode == "top_left"
                else graphic.mapToScene(graphic.boundingRect().center())
            )
            units = self._preview_units_per_mm(self._scene.sceneRect().width())
            item["x_mm"] = round(max(0, reference.x() / units), 3)
            item["y_mm"] = round(max(0, reference.y() / units), 3)
        item["anchor_mode"] = anchor_mode
        self._select_overlay(self.overlay_list.currentRow())

    def _preview_units_per_mm(self, preview_width: float) -> float:
        if self._image_path is not None:
            return 96 / 25.4
        if self._document is not None and self._document.page_count:
            return preview_width / self._document[self._preview_page_index].rect.width * 72 / 25.4
        return 72 / 25.4

    def _fixed_position_changed(self, _value: Any = None) -> None:
        if self._updating_properties:
            return
        item = self._selected_model()
        if item is None:
            return
        item["x_mm"], item["y_mm"] = self.x_mm.value(), self.y_mm.value()
        self._refresh_preview()

    def _logo_size_mode_changed(self, _value: Any = None) -> None:
        if self._updating_properties:
            return
        item = self._selected_model()
        if item is None or item["type"] is not OverlayType.IMAGE:
            return
        mode = self.logo_size_mode.currentData()
        width = self._scene.sceneRect().width()
        if width > 0 and (self._document is not None or self._image_path is not None):
            units = self._preview_units_per_mm(width)
            if mode == "mm":
                item["logo_width_mm"] = round(width * item["logo_size"] / 100 / units, 3)
            else:
                item["logo_size"] = max(1, min(100, round(
                    item.get("logo_width_mm", 25) * units / width * 100
                )))
        item["size_mode"] = mode
        self._select_overlay(self.overlay_list.currentRow())

    def _absolute_position_changed(self, _value: Any = None) -> None:
        if self._updating_properties:
            return
        item = self._selected_model()
        if item is None:
            return
        item["position_mode"] = PositionMode.ABSOLUTE
        item["x_percent"] = self.x_percent.value()
        item["y_percent"] = self.y_percent.value()
        self._updating_properties = True
        self.position_mode.setCurrentIndex(self.position_mode.findData(PositionMode.ABSOLUTE))
        self._updating_properties = False
        self._sync_property_controls(item)
        self._refresh_preview()

    def _reset_selected_to_preset(self) -> None:
        item = self._selected_model()
        if item is None:
            return
        item["position_mode"] = PositionMode.PRESET
        self._updating_properties = True
        self.position_mode.setCurrentIndex(self.position_mode.findData(PositionMode.PRESET))
        self._updating_properties = False
        self._sync_property_controls(item)
        self._refresh_preview()

    def _choose_logo(self) -> None:
        item = self._selected_model()
        if item is None or item["type"] is not OverlayType.IMAGE:
            return
        path, _ = QFileDialog.getOpenFileName(self, "เลือก Logo", "", "Images (*.png *.jpg *.jpeg)")
        if path:
            item["asset_path"] = path
            item.pop("asset_source", None)
            self._show_logo_file(path)
            self._refresh_preview()
            self._overlay_content_changed()

    def _choose_color(self) -> None:
        item = self._selected_model()
        if item is None or item["type"] is not OverlayType.TEXT:
            return
        color = QColorDialog.getColor(QColor(item["color"]), self, "เลือกสีข้อความ")
        if color.isValid():
            item["color"] = color.name()
            self._set_color_button(color.name())
            self._refresh_preview()

    def _to_specs(self) -> list[PdfOverlaySpec]:
        if self._rule_groups:
            return []
        return overlays_to_specs(self._overlays, self._font_path)

    def _export_single(self) -> None:
        if self._export_busy():
            return
        if self._source_path is None:
            QMessageBox.information(self, "ยังไม่ได้เปิดไฟล์", "กรุณาเลือกไฟล์ก่อน Export")
            return
        initial_folder = str(self._preferences.output_folder or self._source_path.parent)
        output = QFileDialog.getExistingDirectory(self, "เลือก Output Folder", initial_folder)
        if not output:
            return
        output_folder = Path(output)
        if output_is_inside_input(self._input_root, output_folder):
            QMessageBox.warning(
                self, "Output Folder ไม่ถูกต้อง", "Output Folder ต้องไม่อยู่ภายใน Input Folder"
            )
            return
        self._commit_rule_edits()
        self._apply_output_folder(output_folder)
        # Export one file but keep the rest of the queue as it is.
        if self._queue_row_for_source(str(self._source_path)) is None:
            self._insert_queue_row(*self._destination_for(self._source_path, output_folder))
            self._refresh_batch_readiness()
        jobs = [job for job in self._queue_jobs_from_table() if job[0] == self._source_path]
        self._start_export(jobs)

    def _start_pending_batch(self) -> None:
        if self.batch_output_folder.isModified():
            # A toolbar click does not take focus, so a typed path may not be applied yet.
            self._batch_output_text_changed()
        self._commit_rule_edits()
        self._refresh_batch_readiness()
        if not self._pending_batch_jobs or not self.start_batch_action.isEnabled():
            return
        jobs = list(self._pending_batch_jobs)
        if self._start_export(jobs):
            self.start_batch_action.setEnabled(False)
            self._update_queue_summary()

    def _fill_token_menu(self) -> None:
        """List every automatic value with what it gives for the file on screen."""
        menu = self.token_button.menu()
        menu.clear()
        for token in TOKENS:
            menu.addAction(
                f"{token}  →  {self._fill_preview_text(token)}",
                lambda token=token: self._insert_token(token),
            )

    def _insert_token(self, token: str) -> None:
        self.text_input.insert(token)
        self.text_input.setFocus()

    def _fill_preview_text(self, text: str) -> str:
        """Automatic values as the file and page on screen would get them."""
        source = self._source_path
        row = self._queue_row_for_source(str(source)) if source is not None else None
        tokens = TextTokens(
            source.stem if source is not None else "ชื่อไฟล์",
            row + 1 if row is not None else 1,
            datetime.now(),
        )
        pages = self._document.page_count if self._document is not None else 1
        return tokens.fill(text, self._preview_page_index + 1, pages)

    def _preview_spec(self, item: dict[str, Any]) -> PdfOverlaySpec:
        spec = overlays_to_specs([item], self._font_path)[0]
        return replace(spec, text=self._fill_preview_text(spec.text))

    def _ask_output_conflict(self, conflicts: tuple[Path, ...], *, can_skip: bool) -> str:
        """Return "overwrite", "skip" or "cancel" for outputs that already exist."""
        names = "\n".join(path.name for path in conflicts[:8])
        if len(conflicts) > 8:
            names += f"\n… และอีก {len(conflicts) - 8} ไฟล์"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Output มีอยู่แล้ว")
        box.setText(f"มีไฟล์ผลลัพธ์เดิมอยู่แล้ว {len(conflicts)} ไฟล์ ต้องการทำอย่างไร?")
        box.setInformativeText(f"{names}\n\nโฟลเดอร์: {conflicts[0].parent}")
        overwrite = box.addButton("เขียนทับไฟล์เดิม", QMessageBox.ButtonRole.DestructiveRole)
        skip = (
            box.addButton("ทำเฉพาะไฟล์ที่ยังไม่มี", QMessageBox.ButtonRole.AcceptRole)
            if can_skip else None
        )
        cancel = box.addButton("ยกเลิก", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(skip or cancel)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is overwrite:
            return "overwrite"
        return "skip" if skip is not None and clicked is skip else "cancel"

    def _start_export(
        self,
        jobs: list[tuple[Path, Path]],
        numbers: dict[Path, int] | None = None,
        *,
        overwrite: bool = False,
    ) -> bool:
        if self._export_busy() or not jobs:
            self._refresh_batch_readiness()
            return False
        output_text = self.batch_output_folder.text().strip()
        output_root = Path(output_text) if output_text else jobs[0][1].parent
        specs = self._to_specs()
        page_text_rule = self._page_text_rule()
        rule_groups = self._rule_models(export_only=True) if self._rule_groups else None
        if numbers is None:  # The running number is the "#" column, also for a single file.
            numbers = {
                source: row for row, source in enumerate(self._queue_sources(), 1)
            }
        tokens = tokens_for_jobs(jobs, numbers)
        preflight = preflight_batch_export(
            jobs=jobs,
            input_root=self._input_root,
            output_root=output_root,
            has_effective_overlay=self._has_effective_overlay(),
            page_filter_error=(None if self._rule_groups else self._page_filter_error()),
            missing_logo_paths=self._missing_logo_paths(self._enabled_rule_overlays()),
            specs=specs,
            page_text_rule=page_text_rule,
            overwrite=overwrite or self.overwrite_outputs.isChecked(),
            resume_enabled=self._config.resume_enabled,
            rule_groups=rule_groups,
            tokens=tokens,
            queued_sources=self._queue_sources(),
        )
        if preflight.conflicts:
            taken = set(preflight.conflicts)
            free = [job for job in jobs if job[1] not in taken]
            answer = self._ask_output_conflict(preflight.conflicts, can_skip=bool(free))
            if answer == "cancel":
                self._refresh_batch_readiness()
                return False
            return self._start_export(
                free if answer == "skip" else jobs, numbers, overwrite=answer == "overwrite"
            )
        if not preflight.ok:
            QMessageBox.warning(
                self,
                preflight.title or "Batch Preflight ไม่ผ่าน",
                preflight.message or "ไม่สามารถเริ่ม Batch ได้",
            )
            self._refresh_batch_readiness()
            return False
        if preflight.manifest_path is None:
            self._refresh_batch_readiness()
            return False
        self._last_export_jobs = jobs
        self._last_numbers = {source: value.number for source, value in tokens.items()}
        self._stamp_reports = {}
        self._stop_requested = False
        self._finished_summary = None
        for row in self._running_rows():
            self.queue_table.item(row, 4).setText("0%")
            self.queue_table.item(row, 4).setData(Qt.ItemDataRole.UserRole, 0)
            self.queue_table.item(row, 5).setText("Pending")
            self.queue_table.item(row, 6).setText("")
            self.queue_table.item(row, 6).setToolTip("")
        self._export_started_at = monotonic()
        self._thread = QThread(self)
        self._worker = ExportWorker(
            jobs,
            specs,
            page_text_rule,
            preflight.manifest_path,
            self.worker_count.value(),
            self._config.resume_enabled,
            rule_groups,
            tokens,
        )
        self.cancel_action.setEnabled(True)
        self.start_batch_action.setEnabled(False)
        self.main_tabs.setCurrentIndex(1)
        self.results_summary.setText("กำลังประมวลผล — ใช้การตั้งค่า ณ เวลากดเริ่ม")
        self._refresh_batch_readiness()
        self._update_pipeline("กำลังประมวลผล")
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self.batch_progress.setValue(0)
        self.batch_progress.setFormat("0% — เริ่มประมวลผล")
        self._worker.progress.connect(self._update_batch_progress)
        self._worker.file_failed.connect(
            lambda name, error: self._show_file_error(name, error)
        )
        self._worker.file_stamped.connect(self._record_stamp_report)
        self._worker.file_updated.connect(self._update_queue_file)
        self._worker.file_progress.connect(self._update_queue_progress)
        self._worker.finished.connect(self._export_finished)
        self._worker.failed.connect(self._export_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._export_thread_finished)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.start()
        return True

    def _export_finished(self, message: str) -> None:
        self.cancel_action.setEnabled(False)
        cancelled = message.startswith("ยกเลิกแล้ว")
        if cancelled:
            self._mark_unfinished_rows_cancelled()
        self._refresh_batch_readiness()
        self.statusBar().showMessage(message)
        if self._last_export_jobs and self._source_path == self._last_export_jobs[0][1]:
            self._load_source(self._last_export_jobs[0][0], preview_overlays=True)
            self.statusBar().showMessage(
                f"เสร็จสิ้น — Settings ยังแก้ต่อได้: {self._last_export_jobs[0][1]}"
            )
        succeeded = not cancelled and not any(
            self.queue_table.item(row, 5).text() == "Failed" for row in self._running_rows()
        )
        outcome = (
            "หยุดแล้ว" if cancelled
            else "เสร็จสิ้น" if succeeded
            else "เสร็จแล้ว แต่มีไฟล์ล้มเหลว"
        )
        if succeeded:
            self.batch_progress.setValue(100)
            self.batch_progress.setFormat("100% — เสร็จสิ้น")
            self._open_finished_output_folder()
        else:
            self.batch_progress.setFormat(outcome)
        self._finished_summary = f"{outcome} — ดูแท็บผลลัพธ์"
        self._finished_state = deepcopy(self._settings_state())
        self._update_pipeline()
        self._capture_results(message)
        details = "\n".join([message, *self._unstamped_notes()])
        if cancelled or not succeeded:
            QMessageBox.warning(self, outcome, details)
        elif any(not report.stamped_pages for report in self._stamp_reports.values()):
            QMessageBox.warning(self, "มีไฟล์ที่ไม่ได้ประทับเลย", details)
        else:
            # Skipped pages are often intended by the page filter, so only list them.
            QMessageBox.information(self, "เสร็จสิ้น", details)

    def _record_stamp_report(self, source_key: str, report: StampReport) -> None:
        self._stamp_reports[source_key] = report

    def _unstamped_notes(self) -> list[str]:
        notes = [
            f"{Path(source).name}: {stamp_report_text(report)}"
            for source, report in self._stamp_reports.items()
            if report.needs_attention
        ]
        if len(notes) > 8:
            notes = [*notes[:8], f"… และอีก {len(notes) - 8} ไฟล์ (ดูในแท็บผลลัพธ์)"]
        return notes

    def _open_finished_output_folder(self) -> None:
        if not self.open_output_folder_on_finish.isChecked() or not self._last_export_jobs:
            return
        output_folder = self._last_export_jobs[0][1].parent
        if output_folder.exists() and output_folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_folder)))

    def _export_failed(self, message: str) -> None:
        self.cancel_action.setEnabled(False)
        for row in self._running_rows():
            if self.queue_table.item(row, 5).text() not in _FINAL_STATUSES:
                self.queue_table.item(row, 5).setText("Failed")
                self.queue_table.item(row, 6).setText(message)
                self.queue_table.item(row, 6).setToolTip(message)
        self._refresh_batch_readiness()
        self.batch_progress.setFormat("Export ไม่สำเร็จ")
        self.statusBar().showMessage("Export ไม่สำเร็จ")
        self._finished_summary = "Export ไม่สำเร็จ — ดูแท็บผลลัพธ์"
        self._finished_state = deepcopy(self._settings_state())
        self._update_pipeline()
        self._capture_results(message)
        QMessageBox.critical(self, "Export ไม่สำเร็จ", message)

    def _cancel_export(self) -> None:
        if self._worker is not None and not self._stop_requested:
            self._stop_requested = True
            self.cancel_action.setEnabled(False)
            self._worker.cancel()
            self._mark_active_rows_stopping()
            self.statusBar().showMessage("กำลังหยุดหลังจากงานที่กำลังทำเสร็จ...")
            self._update_pipeline("กำลังหยุด Batch")

    def _export_thread_finished(self) -> None:
        self._worker = None
        self._thread = None
        self._stop_requested = False
        self.cancel_action.setEnabled(False)
        self._refresh_batch_readiness()
        self._update_pipeline()

    def _show_file_error(self, source_key: str, error: str) -> None:
        self._update_queue_file(source_key, "Failed", 0)
        row = self._queue_row_for_source(source_key)
        if row is not None:
            self.queue_table.item(row, 6).setText(error)
            self.queue_table.item(row, 6).setToolTip(error)
        self.statusBar().showMessage(f"ข้าม {Path(source_key).name}: {error}")

    def _show_selected_queue_error(self) -> None:
        row = self.queue_table.currentRow()
        if row < 0:
            return
        source_item = self.queue_table.item(row, 1)
        error_item = self.queue_table.item(row, 6)
        error = error_item.text() if error_item else ""
        if not error:
            QMessageBox.information(self, "ไม่มี Error", "รายการนี้ไม่มีรายละเอียด Error")
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("รายละเอียด Error")
        dialog.setIcon(QMessageBox.Icon.Critical)
        source_name = source_item.text() if source_item else f"แถว {row + 1}"
        dialog.setText(f"ไฟล์: {source_name}")
        dialog.setInformativeText("คัดลอกข้อความด้านล่างเพื่อส่งให้ผู้พัฒนาหรือใช้ตรวจสอบต่อได้")
        dialog.setDetailedText(error)
        dialog.exec()

    def _delete_selected(self) -> None:
        row = self.overlay_list.currentRow()
        if row < 0:
            return
        item_id = self.overlay_list.item(row).data(Qt.ItemDataRole.UserRole)
        item = next((entry for entry in self._overlays if entry["id"] == item_id), None)
        if item is None:
            return
        if item.get("locked", False):
            self.statusBar().showMessage(f"{item['name']} ล็อกอยู่ — ปลดล็อกก่อนลบ")
            return
        # Remove in place: the branch or the no-rule layer set shares this list.
        self._overlays.remove(item)
        self._rebuild_overlay_list()
        if self._rule_groups:
            self._rebuild_rule_controls(preserve_selection=True)
        self._refresh_preview()
        self._overlay_content_changed()
        self._update_pipeline()

    def _zoom_preview_in(self) -> None:
        self._set_preview_zoom(self._preview_zoom * 1.25)

    def _zoom_preview_out(self) -> None:
        self._set_preview_zoom(self._preview_zoom / 1.25)

    def _fit_preview(self) -> None:
        self._set_preview_zoom(1.0)

    def _set_preview_zoom(self, zoom: float) -> None:
        self._preview_zoom = min(4.0, max(0.25, zoom))
        self._apply_preview_zoom()

    def _apply_preview_zoom(self) -> None:
        if not hasattr(self, "preview") or self._scene.sceneRect().isEmpty():
            return
        center = self.preview.mapToScene(self.preview.viewport().rect().center())
        bars = (self.preview.horizontalScrollBar(), self.preview.verticalScrollBar())
        before = self.preview.transform(), [bar.value() for bar in bars]
        self.preview.resetTransform()
        self.preview.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        if self._preview_zoom != 1.0:
            self.preview.scale(self._preview_zoom, self._preview_zoom)
            if self.preview.transform() == before[0]:
                for bar, value in zip(bars, before[1], strict=True):
                    bar.setValue(value)  # centerOn rounds, which would creep on every refresh.
            else:
                self.preview.centerOn(center)  # Stay on the spot the user is working on.
        if hasattr(self, "zoom_label"):
            label = "Fit" if self._preview_zoom == 1.0 else f"{round(self._preview_zoom * 100)}%"
            self.zoom_label.setText(label)

    def _refresh_preview(self) -> None:
        self._update_settings_title()
        self._scene.clear()
        self._update_rule_preview_status()
        if self._image_path is not None:
            self._update_page_controls()
            pixmap = self._page_cache.get(
                file_version(self._image_path), self._render_preview_image
            )
            if pixmap.isNull():
                return
            self._scene.addPixmap(pixmap)
            if self._preview_bakes_overlays:
                self._draw_preview_overlays(pixmap.width(), pixmap.height())
            self._scene.setSceneRect(0, 0, pixmap.width(), pixmap.height())
            self._apply_preview_zoom()
            return
        if self._document is None or self._document.page_count == 0:
            self._update_page_controls()
            self._show_empty_preview_state()
            return
        self._update_page_controls()
        pixmap = self._page_cache.get(self._preview_page_index, self._render_preview_page)
        self._scene.addPixmap(pixmap)
        if not self._preview_bakes_overlays:
            self._scene.setSceneRect(0, 0, pixmap.width(), pixmap.height())
            self._apply_preview_zoom()
            return
        self._draw_preview_overlays(pixmap.width(), pixmap.height())
        if not self._preview_page_is_stamped():
            for graphic in self._scene.items():
                if isinstance(graphic, DraggablePixmapItem):
                    graphic.setOpacity(graphic.opacity() * 0.25)
        self._scene.setSceneRect(0, 0, pixmap.width(), pixmap.height())
        self._apply_preview_zoom()

    def _render_preview_image(self) -> QPixmap:
        reader = QImageReader(str(self._image_path))
        reader.setAutoTransform(True)  # Export honours the camera's orientation tag.
        return QPixmap.fromImage(reader.read())

    def _render_preview_page(self) -> QPixmap:
        pixmap = self._document[self._preview_page_index].get_pixmap(
            matrix=fitz.Matrix(_PDF_PREVIEW_SCALE, _PDF_PREVIEW_SCALE), alpha=False
        )
        image = QImage(
            pixmap.samples,
            pixmap.width,
            pixmap.height,
            pixmap.stride,
            QImage.Format.Format_RGB888,
        ).copy()
        return QPixmap.fromImage(image)

    def _preview_physical_layer(
        self, spec: PdfOverlaySpec, page_width: float, units_per_mm: float
    ) -> tuple[Any, float, float]:
        """Moving a layer does not change its picture, so leave the position out of the key."""
        look = replace(
            spec, position=Position.TOP_LEFT, x_percent=0, y_percent=0, x_mm=0, y_mm=0,
            anchor_mode="top_left", z_index=0,
        )
        key = look, file_version(spec.asset_path or ""), page_width, units_per_mm
        return self._layer_cache.get(
            key, lambda: render_physical_layer(spec, page_width, units_per_mm)
        )

    def _update_rule_preview_status(self) -> None:
        if not hasattr(self, "rule_preview_status"):
            return
        group = self._active_rule_group()
        if group is None:
            self.rule_preview_status.setText(
                "ประทับทุกหน้า"
                if self._image_path is not None or not self.page_filter_enabled.isChecked()
                else "หน้านี้จะประทับ"
                if self._preview_page_is_stamped()
                else "หน้านี้จะไม่ประทับ เพราะไม่ตรงตัวกรองหน้า — แสดง Text/Logo แบบจาง"
            )
            return
        try:
            model = next(
                item for item in self._rule_models() if item.id == group["id"]
            )
            if self._document is not None and self._document.page_count:
                page_text = self._document[self._preview_page_index].get_text("text")
                if self._document_text is None:
                    self._document_text = "\n".join(
                        page.get_text("text") for page in self._document
                    )
                document_text = self._document_text
            else:
                page_text = ""
                document_text = ""
            match = evaluate_rule_group(
                model,
                page_text=page_text,
                page_number=self._preview_page_index + 1,
                document_text=document_text,
                page_count=self._document.page_count if self._document is not None else 1,
            )
            matched = next(
                (branch.name for branch in model.branches if branch.id == match.branch_id),
                "ไม่ตรงเงื่อนไขใด",
            )
            selected = self._active_rule_branch()
            selected_text = f" · กำลังแก้ {selected['name']}" if selected else ""
            condition_by_id = {
                condition.id: condition
                for branch in model.branches
                for condition in branch.conditions
            }
            details = []
            for result in match.condition_results:
                condition = condition_by_id.get(result.condition_id)
                label = condition.keyword if condition is not None else result.condition_id
                marker = "✓" if result.matched else "✗"
                details.append(f"{label}: {result.occurrence_count} {marker}")
            evidence = " | ".join(details) or f"พบ {match.occurrence_count} ครั้ง"
            self.rule_preview_status.setText(
                f"{evidence} → {matched}{selected_text}"
            )
        except (StopIteration, TypeError, ValueError) as error:
            self.rule_preview_status.setText(f"Rule ยังไม่พร้อม: {error}")

    def _preview_page_is_stamped(self) -> bool:
        """Apply the page filter to the page on screen, as export will."""
        if self._document is None or self._page_filter_error():
            return True  # Nothing to judge yet; an unfinished filter shows its own message.
        rule = self._page_text_rule()
        if rule is None:
            return True
        page = self._document[self._preview_page_index]
        return rule.matches_page(
            self._preview_page_index + 1, self._document.page_count
        ) and rule.matches(page.get_text("text"))

    def _show_empty_preview_state(self) -> None:
        self._scene.setSceneRect(0, 0, 640, 420)
        message = self._scene.addText(
            "ลาก PDF/รูปภาพ หรือโฟลเดอร์มาวางที่นี่ หรือกด เลือกไฟล์\n"
            "จากนั้นเพิ่ม Text หรือ Logo แล้วลากบน preview เพื่อวางอิสระ"
        )
        message.setDefaultTextColor(QColor("#f3f4f6"))
        message.setTextWidth(460)
        font = QFont()
        font.setPointSize(14)
        message.setFont(font)
        rect = message.boundingRect()
        message.setPos((640 - rect.width()) / 2, (420 - rect.height()) / 2)
        self._apply_preview_zoom()

    def _draw_preview_overlays(self, preview_width: int, preview_height: int) -> None:
        selected = self._selected_model()
        selected_id = selected["id"] if selected else None
        self.bounds_warning.clear()
        for item in self._overlays:
            if not item.get("enabled", True):
                continue
            if (item.get("position_mode") == PositionMode.FIXED_MM
                    or item.get("size_mode") == "mm"):
                try:
                    spec = self._preview_spec(item)
                    units = self._preview_units_per_mm(preview_width)
                    native_units = 96 / 25.4 if self._image_path is not None else 72 / 25.4
                    scale = units / native_units
                    layer, width, height = self._preview_physical_layer(
                        spec, preview_width / scale, native_units
                    )
                    image = QImage(
                        layer.tobytes(), layer.width, layer.height, layer.width * 4,
                        QImage.Format.Format_RGBA8888,
                    ).copy()
                    pixmap = QPixmap.fromImage(image).scaled(
                        max(1, round(width * scale)), max(1, round(height * scale)),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    graphic = DraggablePixmapItem(pixmap, item["id"], self)
                    if item["type"] is OverlayType.TEXT:
                        graphic.grab_anywhere()
                    x, y = self._preview_position(
                        item, pixmap.width(), pixmap.height(), preview_width, preview_height
                    )
                    graphic.setPos(x, y)
                    self._scene.addItem(graphic)
                    graphic.setSelected(item["id"] == selected_id)
                    graphic.setZValue(float(item.get("z_index", 0)))
                    graphic.setFlag(
                        QGraphicsItem.GraphicsItemFlag.ItemIsMovable,
                        not item.get("locked", False),
                    )
                    handle = OverlayResizeHandle(graphic, item["id"], self)
                    handle.setVisible(
                        item["id"] == selected_id and not item.get("locked", False)
                    )
                    if (x < 0 or y < 0 or x + pixmap.width() > preview_width
                            or y + pixmap.height() > preview_height):
                        self.bounds_warning.setText("ลายน้ำเกินขอบหน้า — ปรับ X/Y หรือขนาดก่อนเริ่มงาน")
                except (ValueError, OSError) as error:
                    self.bounds_warning.setText(str(error))
            elif item["type"] is OverlayType.TEXT:
                try:
                    pixmap = self._preview_text(item)
                except (ValueError, OSError) as error:
                    self.bounds_warning.setText(str(error))
                    continue
                graphic = DraggablePixmapItem(pixmap, item["id"], self)
                graphic.grab_anywhere()
                graphic.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
                graphic.setOpacity(item["opacity"] / 100)
                self._place_preview_graphic(graphic, item, preview_width, preview_height)
                graphic.setSelected(item["id"] == selected_id)
                self._scene.addItem(graphic)
                graphic.setZValue(float(item.get("z_index", 0)))
                graphic.setFlag(
                    QGraphicsItem.GraphicsItemFlag.ItemIsMovable,
                    not item.get("locked", False),
                )
                handle = OverlayResizeHandle(graphic, item["id"], self)
                handle.setVisible(
                    item["id"] == selected_id and not item.get("locked", False)
                )
            elif item["asset_path"]:
                logo = self._logo_cache.get(
                    file_version(item["asset_path"]),
                    lambda path=item["asset_path"]: QPixmap(path),
                )
                if not logo.isNull():
                    width = int(preview_width * item["logo_size"] / 100)
                    scaled_logo = logo.scaledToWidth(
                        width,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    graphic = DraggablePixmapItem(scaled_logo, item["id"], self)
                    graphic.setOpacity(item["opacity"] / 100)
                    self._place_preview_graphic(graphic, item, preview_width, preview_height)
                    graphic.setSelected(item["id"] == selected_id)
                    self._scene.addItem(graphic)
                    graphic.setZValue(float(item.get("z_index", 0)))
                    graphic.setFlag(
                        QGraphicsItem.GraphicsItemFlag.ItemIsMovable,
                        not item.get("locked", False),
                    )
                    handle = OverlayResizeHandle(graphic, item["id"], self)
                    handle.setVisible(
                        item["id"] == selected_id and not item.get("locked", False)
                    )

    def _preview_text(self, item: dict[str, Any]) -> QPixmap:
        """Text drawn by the exporter itself, so letters and Thai marks sit where they will."""
        spec = replace(self._preview_spec(item), rotation=0, opacity=1.0)
        if self._image_path is not None:
            layer, pixel_ratio = render_image_text(spec), TEXT_RASTER_SCALE
        else:
            layer, width, _height = render_text_layer(spec)
            pixel_ratio = layer.width / (width * _PDF_PREVIEW_SCALE)
        data = layer.tobytes()  # QImage does not copy; keep the bytes until fromImage does.
        pixmap = QPixmap.fromImage(
            QImage(
                data, layer.width, layer.height, layer.width * 4, QImage.Format.Format_RGBA8888
            )
        )
        pixmap.setDevicePixelRatio(pixel_ratio)
        return pixmap

    def _place_preview_graphic(
        self, graphic: Any, item: dict[str, Any], page_width: float, page_height: float
    ) -> None:
        """Rotate around the centre and place the rotated box, as the exporters do."""
        center = graphic.boundingRect().center()
        graphic.setTransformOriginPoint(center)
        graphic.setRotation(item["rotation"])
        box = graphic.sceneBoundingRect()
        margin = 24.0 if self._image_path is not None else 18.0 * _PDF_PREVIEW_SCALE
        x, y = self._preview_position(
            item, box.width(), box.height(), page_width, page_height, margin
        )
        graphic.setPos(graphic.pos() + QPointF(x, y) - box.topLeft())

    def _preview_position(
        self,
        item: dict[str, Any],
        width: float,
        height: float,
        page_width: float,
        page_height: float,
        margin: float = 20.0,
    ) -> tuple[float, float]:
        return resolve_overlay_top_left(
            page_width=page_width,
            page_height=page_height,
            overlay_width=width,
            overlay_height=height,
            position=item["position"],
            position_mode=item.get("position_mode", PositionMode.PRESET),
            x_percent=float(item.get("x_percent", 50.0)),
            y_percent=float(item.get("y_percent", 50.0)),
            x_mm=float(item.get("x_mm", 0.0)),
            y_mm=float(item.get("y_mm", 0.0)),
            units_per_mm=self._preview_units_per_mm(page_width),
            check_bounds=False,
            anchor_mode=item.get("anchor_mode", "top_left"),
            margin=margin,
        )

    def _preview_item_dropped(
        self,
        overlay_id: str,
        graphic: QGraphicsTextItem | QGraphicsPixmapItem,
    ) -> None:
        scene_rect = self._scene.sceneRect()
        if scene_rect.width() <= 0 or scene_rect.height() <= 0:
            return
        item = next((overlay for overlay in self._overlays if overlay["id"] == overlay_id), None)
        if item is None:
            return
        if item.get("position_mode") == PositionMode.FIXED_MM:
            reference = (
                graphic.sceneBoundingRect().topLeft()
                if item.get("anchor_mode", "top_left") == "top_left"
                else graphic.mapToScene(graphic.boundingRect().center())
            )
            units = self._preview_units_per_mm(scene_rect.width())
            item["x_mm"] = round(max(0, min(2000, reference.x() / units)), 3)
            item["y_mm"] = round(max(0, min(2000, reference.y() / units)), 3)
            QTimer.singleShot(0, lambda: self._select_overlay(self.overlay_list.currentRow()))
            return
        # Keep the whole layer on the page, exactly as export will.
        box = graphic.sceneBoundingRect()
        left = max(0.0, min(scene_rect.width() - box.width(), box.left() - scene_rect.x()))
        top = max(0.0, min(scene_rect.height() - box.height(), box.top() - scene_rect.y()))
        if (left, top) != (box.left() - scene_rect.x(), box.top() - scene_rect.y()):
            QTimer.singleShot(0, self._refresh_preview)
        x_percent, y_percent = point_to_percent(
            x=left + box.width() / 2,
            y=top + box.height() / 2,
            page_width=scene_rect.width(),
            page_height=scene_rect.height(),
        )
        item["position_mode"] = PositionMode.ABSOLUTE
        item["x_percent"] = round(x_percent, 2)
        item["y_percent"] = round(y_percent, 2)
        self._select_overlay_by_id(overlay_id)
        self._updating_properties = True
        self.position_mode.setCurrentIndex(self.position_mode.findData(PositionMode.ABSOLUTE))
        self.x_percent.setValue(item["x_percent"])
        self.y_percent.setValue(item["y_percent"])
        self._updating_properties = False
        self._sync_property_controls(item)
        self._update_settings_title()
        self.statusBar().showMessage(
            f"วางอิสระแล้ว: X {item['x_percent']:.2f}%, Y {item['y_percent']:.2f}%"
        )

    def closeEvent(self, event: Any) -> None:
        if self._export_busy():
            answer = QMessageBox.question(
                self,
                "Batch กำลังทำงาน",
                "ต้องการหยุด Batch ก่อนปิดโปรแกรมหรือไม่?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._cancel_export()
            event.ignore()
            return
        if not self._may_discard_settings():
            event.ignore()
            return
        if self._document is not None:
            self._document.close()
            self._document = None
        self._preferences.layout = {
            "geometry": bytes(self.saveGeometry().toHex()).decode("ascii"),
            "canvas": bytes(self.canvas_splitter.saveState().toHex()).decode("ascii"),
            "batch": bytes(self.batch_splitter.saveState().toHex()).decode("ascii"),
        }
        try:
            save_preferences(self._preferences)
        except OSError:
            pass  # A read-only preferences folder must not prevent closing the app.
        event.accept()
