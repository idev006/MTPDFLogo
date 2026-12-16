"""Action sequences that once left the window showing, or exporting, something wrong."""

from pathlib import Path

import fitz
import pytest
from mtpdflogo.application.export_policy import settings_fingerprint
from mtpdflogo.domain.models import OverlayType, Position, PositionMode
from mtpdflogo.infrastructure.image_overlay_service import apply_image_overlays
from mtpdflogo.infrastructure.pdf.overlay_service import apply_overlays
from mtpdflogo.presentation.main_window import DraggablePixmapItem, MainWindow
from PIL import Image, ImageChops
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QWheelEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch) -> MainWindow:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *args, **kwargs: None)
    created = MainWindow()
    qtbot.addWidget(created)
    return created


def _pdf(path: Path, pages: int = 1) -> Path:
    with fitz.open() as document:
        for number in range(pages):
            document.new_page().insert_text((40, 72), f"page {number + 1}")
        document.save(path)
    return path


def _blank_pdf(path: Path) -> Path:
    with fitz.open() as document:
        document.new_page()
        document.save(path)
    return path


def _queue(window: MainWindow, tmp_path: Path, count: int = 2) -> list[Path]:
    (tmp_path / "out").mkdir(exist_ok=True)
    sources = [_pdf(tmp_path / f"doc{index}.pdf") for index in range(count)]
    window.batch_output_folder.setText(str(tmp_path / "out"))
    window._populate_queue([(item, tmp_path / "out" / item.name) for item in sources])
    return sources


def _ink_center(image: Image.Image) -> tuple[float, float]:
    """Centre of everything that is not white, as a percentage of the page."""
    rgb = image.convert("RGB")
    box = ImageChops.difference(rgb, Image.new("RGB", rgb.size, "white")).getbbox()
    assert box is not None
    return (
        (box[0] + box[2]) / 2 / rgb.width * 100,
        (box[1] + box[3]) / 2 / rgb.height * 100,
    )


def _preview_image(window: MainWindow) -> Image.Image:
    window._scene.clearSelection()
    window.overlay_list.setCurrentRow(-1)
    window._refresh_preview()
    size = window._scene.sceneRect().size().toSize()
    target = QImage(size, QImage.Format.Format_RGB888)
    target.fill(Qt.GlobalColor.white)
    painter = QPainter(target)
    window._scene.render(painter)
    painter.end()
    return Image.frombytes(
        "RGB", (target.width(), target.height()), bytes(target.constBits()), "raw", "RGB",
        target.bytesPerLine(),
    )


@pytest.mark.parametrize("rotation", [0, 45, 90, 180])
@pytest.mark.parametrize("position", [None, Position.TOP_RIGHT])
@pytest.mark.parametrize("kind", ["text", "logo"])
def test_preview_puts_rotated_layers_where_export_does(
    window: MainWindow, tmp_path: Path, rotation: int, position, kind: str
) -> None:
    source = _blank_pdf(tmp_path / "blank.pdf")
    window._load_pdf(source)
    if kind == "text":
        window._append_overlay(OverlayType.TEXT)
    else:
        Image.new("RGB", (160, 40), "red").save(tmp_path / "logo.png")
        window._append_overlay(OverlayType.IMAGE, str(tmp_path / "logo.png"))
    item = window._overlays[0]
    item.update(rotation=rotation, text="SAMPLE" if kind == "text" else "")
    if position is None:
        item.update(position_mode=PositionMode.ABSOLUTE, x_percent=40.0, y_percent=60.0)
    else:
        item["position"] = position
    apply_overlays(source, tmp_path / "stamped.pdf", window._to_specs())
    with fitz.open(tmp_path / "stamped.pdf") as document:
        pixmap = document[0].get_pixmap(matrix=fitz.Matrix(2, 2))
        exported = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    for shown, real in zip(
        _ink_center(_preview_image(window)), _ink_center(exported), strict=True
    ):
        assert shown == pytest.approx(real, abs=1.5)


def test_image_preview_text_is_the_exported_size(window: MainWindow, tmp_path: Path) -> None:
    source = tmp_path / "photo.png"
    Image.new("RGB", (1200, 900), "white").save(source)
    window._load_source(source)
    window._append_overlay(OverlayType.TEXT)
    window._overlays[0].update(text="SAMPLE TEXT", font_size=60)
    apply_image_overlays(source, tmp_path / "stamped.png", window._to_specs())

    def ink_width(image: Image.Image) -> int:
        rgb = image.convert("RGB")
        box = ImageChops.difference(rgb, Image.new("RGB", rgb.size, "white")).getbbox()
        return box[2] - box[0]

    with Image.open(tmp_path / "stamped.png") as exported:
        assert ink_width(_preview_image(window)) == pytest.approx(ink_width(exported), rel=0.04)


def test_dragging_past_the_edge_stores_the_place_export_uses(
    window: MainWindow, tmp_path: Path
) -> None:
    window._load_pdf(_blank_pdf(tmp_path / "blank.pdf"))
    window._append_overlay(OverlayType.TEXT)
    graphic = next(g for g in window._scene.items() if isinstance(g, DraggablePixmapItem))
    page = window._scene.sceneRect()
    graphic.setPos(page.width() - 30, 100)
    window._preview_item_dropped(graphic.overlay_id, graphic)
    half = graphic.boundingRect().width() / 2
    assert window._overlays[0]["x_percent"] == pytest.approx(
        (page.width() - half) / page.width() * 100, abs=0.02
    )


def test_free_placement_starts_from_the_current_spot(window: MainWindow, tmp_path: Path) -> None:
    window._load_pdf(_blank_pdf(tmp_path / "blank.pdf"))
    window._append_overlay(OverlayType.TEXT)
    window.position.setCurrentIndex(window.position.findData(Position.BOTTOM_RIGHT))
    window.position_mode.setCurrentIndex(window.position_mode.findData(PositionMode.ABSOLUTE))
    assert window._overlays[0]["x_percent"] > 60
    assert window._overlays[0]["y_percent"] > 80


def test_zoomed_preview_stays_where_the_user_is_working(
    window: MainWindow, tmp_path: Path, qtbot
) -> None:
    window._load_pdf(_blank_pdf(tmp_path / "blank.pdf"))
    window._append_overlay(OverlayType.TEXT)
    window.resize(1400, 900)
    window.show()
    qtbot.waitExposed(window)
    window._set_preview_zoom(4.0)
    bar = window.preview.verticalScrollBar()
    bar.setValue(bar.maximum())
    window.text_input.setText("typed while zoomed")
    assert bar.value() > bar.maximum() * 0.9
    side = window.preview.horizontalScrollBar()
    side.setValue(side.maximum() // 3)
    place = side.value(), bar.value()
    for _ in range(20):
        window._refresh_preview()
    assert (side.value(), bar.value()) == place  # Refreshing must not creep.


def _wheel(widget) -> None:
    center = QPointF(widget.rect().center())
    QApplication.sendEvent(
        widget,
        QWheelEvent(
            center, QPointF(widget.mapToGlobal(center.toPoint())), QPoint(), QPoint(0, -120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False,
        ),
    )


def test_wheel_over_a_control_changes_nothing(window: MainWindow) -> None:
    window._append_overlay(OverlayType.TEXT)
    window._add_rule_group()
    before = (
        window.branch_condition_logic.currentIndex(),
        window.rule_scope.currentIndex(),
        window.branch_min.value(),
        window.worker_count.value(),
        window.max_depth_slider.value(),
        window.position.currentIndex(),
    )
    for control in (
        window.branch_condition_logic, window.rule_scope, window.branch_min,
        window.worker_count, window.max_depth_slider, window.position, window.recent_settings,
    ):
        _wheel(control)
    assert before == (
        window.branch_condition_logic.currentIndex(),
        window.rule_scope.currentIndex(),
        window.branch_min.value(),
        window.worker_count.value(),
        window.max_depth_slider.value(),
        window.position.currentIndex(),
    )


def test_delete_key_acts_only_on_the_focused_list(
    window: MainWindow, tmp_path: Path, qtbot
) -> None:
    _queue(window, tmp_path)
    window._append_overlay(OverlayType.TEXT)
    window.show()
    window.activateWindow()
    qtbot.waitActive(window)
    window.main_tabs.setCurrentIndex(1)
    window.queue_table.selectRow(0)
    window.queue_table.setFocus()
    qtbot.waitUntil(window.queue_table.hasFocus)
    qtbot.keyClick(window.queue_table, Qt.Key.Key_Delete)
    assert len(window._overlays) == 1
    assert window.queue_table.rowCount() == 1
    assert window.queue_table.item(0, 0).text() == "1"
    window.main_tabs.setCurrentIndex(0)
    window._toggle_layer_lock()
    window._delete_selected()
    assert len(window._overlays) == 1  # Locked layers stay.
    window._toggle_layer_lock()
    window.overlay_list.setFocus()
    qtbot.waitUntil(window.overlay_list.hasFocus)
    qtbot.keyClick(window.overlay_list, Qt.Key.Key_Delete)
    assert not window._overlays


def test_start_and_save_use_the_keyword_still_being_typed(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    _queue(window, tmp_path)
    window._add_rule_group()
    window._append_overlay(OverlayType.TEXT)
    window.rule_keyword.setText("old")
    window._rule_controls_changed()
    window.rule_keyword.setText("NEWWORD")  # No editingFinished: focus never left the field.
    started = []
    monkeypatch.setattr(
        window, "_start_export",
        lambda jobs: started.append(window._active_rule_condition()["keyword"]),
    )
    window.start_batch_action.trigger()
    assert started == ["NEWWORD"]
    window.rule_page_ranges.setText("9-2")
    window.start_batch_action.trigger()
    assert started == ["NEWWORD"]  # An invalid range blocks the start.


def test_unreadable_pdf_keeps_the_current_preview(window: MainWindow, tmp_path: Path) -> None:
    good = _pdf(tmp_path / "good.pdf", 2)
    window._load_pdf(good)
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    locked = tmp_path / "locked.pdf"
    with fitz.open(good) as document:
        document.save(locked, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="test", owner_pw="test")
    for path in (broken, locked):
        window._load_source(path)
        assert window._source_path == good
        assert window._preview_page_count() == 2
        window._append_overlay(OverlayType.TEXT)
    window._load_pdf(_pdf(tmp_path / "next.pdf"))
    assert window._preview_page_count() == 1


def test_deleted_layer_does_not_return_after_rules_are_removed(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    window._add_rule_group()
    window._append_overlay(OverlayType.TEXT)
    rules = tmp_path / "rules.toml"
    assert window._save_overlay_settings_to_file(rules)
    window._delete_rule_group()
    window._append_overlay(OverlayType.TEXT)
    window._append_overlay(OverlayType.TEXT)
    window.text_input.setText("SECRET")
    window._delete_selected()
    assert window._load_overlay_settings_file(rules)
    window._delete_rule_group()
    assert [item["text"] for item in window._overlays] == ["ข้อความตัวอย่าง"]


def test_layer_added_without_a_branch_belongs_to_a_new_one(window: MainWindow) -> None:
    window._add_rule_group()
    window._delete_rule_branch()
    window._append_overlay(OverlayType.TEXT)
    assert len(window._active_rule_branch()["overlays"]) == 1


def test_newest_layer_is_listed_first_and_drawn_in_front(window: MainWindow) -> None:
    window._append_overlay(OverlayType.TEXT)
    window._append_overlay(OverlayType.TEXT)
    window._duplicate_overlay()
    assert [item["z_index"] for item in window._overlays] == [2, 1, 0]
    back = window._overlays[2]
    window._select_overlay_by_id(back["id"])
    window._move_layer(-1)
    assert back["z_index"] == 1


def test_failed_save_is_reported_and_does_not_become_the_default(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: shown.append(args[1]))
    window._append_overlay(OverlayType.TEXT)
    target = tmp_path / "folder.toml"
    target.mkdir()
    assert not window._save_overlay_settings_to_file(target)
    assert shown == ["บันทึก Settings ไม่สำเร็จ"]
    assert window._preferences.default_settings_file is None


def test_retry_uses_the_output_folder_on_screen_and_keeps_the_queue(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    sources = _queue(window, tmp_path, 3)
    window._last_export_jobs = list(window._pending_batch_jobs)
    for source in sources:
        window._update_queue_file(str(source), "Completed", 100)
    window._show_file_error(str(sources[1]), "locked")
    window._capture_results("สำเร็จ 2 ไฟล์, ล้มเหลว 1 ไฟล์")
    other = tmp_path / "out2"
    other.mkdir()
    window._apply_output_folder(other)
    started = []
    monkeypatch.setattr(window, "_start_export", lambda jobs, *_: started.extend(jobs))
    window._retry_failed_results()
    assert [job[0] for job in started] == [sources[1]]
    assert started[0][1].parent == other
    assert window.queue_table.rowCount() == 3


def test_every_readiness_text_agrees_with_the_start_button(
    window: MainWindow, tmp_path: Path
) -> None:
    def agree(ready: bool) -> None:
        assert window.start_batch_action.isEnabled() is ready
        for text in (
            window.pipeline_summary.text(), window.readiness_label.text(),
            window.queue_summary.text().rsplit("|", 1)[-1],
        ):
            assert text.strip().startswith("พร้อมเริ่ม") is ready, text

    _queue(window, tmp_path)
    agree(False)
    window._append_overlay(OverlayType.TEXT)
    agree(True)
    window.overlay_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    agree(False)
    window.overlay_list.item(0).setCheckState(Qt.CheckState.Checked)
    agree(True)
    window.text_input.setText("")
    agree(False)
    window.text_input.setText("Approved")
    window.page_filter_enabled.setChecked(True)
    window.page_filter_keyword.setText("(")
    window.page_filter_regex.setChecked(True)
    agree(False)
    window.page_filter_regex.setChecked(False)
    agree(True)
    window._add_rule_group()
    agree(False)
    window._append_overlay(OverlayType.TEXT)
    agree(True)
    window._add_rule_branch()  # Another, empty branch is selected; the first still works.
    agree(True)
    window.rule_group_enabled.setChecked(False)
    agree(False)
    assert "ปิดอยู่" in window.rule_diagnostic.text()


def test_search_tab_says_when_rules_replace_it(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    window._load_pdf(_pdf(tmp_path / "doc.pdf"))
    window.page_filter_enabled.setChecked(True)
    window.page_filter_keyword.setText("page")
    window._add_rule_group()
    assert "ไม่มีผล" in window.page_filter_result.text()
    assert not window.page_filter_keyword.isEnabled()
    assert not window.test_page_filter_button.isEnabled()
    window._delete_rule_group()
    assert window.page_filter_keyword.isEnabled()
    assert window.page_filter_enabled.isChecked()
    window._test_page_filter_on_current_file()
    assert window.page_filter_result.text().startswith("doc.pdf: พบ 1/1 หน้า")


def test_missing_output_folder_is_never_ready(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QFileDialog

    source = _pdf(tmp_path / "doc.pdf")
    window._append_overlay(OverlayType.TEXT)
    window.batch_output_folder.setText(str(tmp_path / "missing"))
    monkeypatch.setattr(QFileDialog, "exec", lambda _self: QFileDialog.DialogCode.Accepted)
    monkeypatch.setattr(QFileDialog, "selectedFiles", lambda _self: [str(source)])
    window._select_input_files()
    assert window.queue_table.rowCount() == 1
    assert not window.start_batch_action.isEnabled()


def test_dragging_the_lower_handle_keeps_no_upper_limit(window: MainWindow) -> None:
    window.page_filter_max.setValue(0)
    window._page_filter_range_slider_changed(5, 100)
    assert (window.page_filter_min.value(), window.page_filter_max.value()) == (5, 0)


def test_real_run_ends_with_final_statuses_and_points_to_results(
    window: MainWindow, tmp_path: Path, qtbot
) -> None:
    _queue(window, tmp_path, 4)
    window._append_overlay(OverlayType.TEXT)
    window.start_batch_action.trigger()
    qtbot.waitUntil(lambda: not window._export_busy(), timeout=60_000)
    statuses = {window.queue_table.item(row, 5).text() for row in range(4)}
    assert statuses == {"Completed"}
    assert window.pipeline_summary.text() == "เสร็จสิ้น — ดูแท็บผลลัพธ์"
    assert window.start_batch_action.isEnabled()
    window.text_input.setText("changed")
    assert window.pipeline_summary.text() == "พร้อมเริ่ม Batch"
    # Nothing left to do is also a success, not "finished with failures".
    window.text_input.setText("ข้อความตัวอย่าง")
    window.start_batch_action.trigger()
    qtbot.waitUntil(lambda: not window._export_busy(), timeout=60_000)
    assert window.pipeline_summary.text() == "เสร็จสิ้น — ดูแท็บผลลัพธ์"
    # Changes that only move or recolour a layer also end the "finished" state.
    window.position.setCurrentIndex(window.position.findData(Position.BOTTOM_RIGHT))
    assert window.pipeline_summary.text() == "พร้อมเริ่ม Batch"


def _drawn(window: MainWindow) -> list[str]:
    """Layer names of all rule groups, back to front, as export draws them."""
    layers = [
        layer for group in window._rule_groups for branch in group["branches"]
        for layer in branch["overlays"]
    ]
    return [layer["name"] for layer in sorted(layers, key=lambda layer: layer["z_index"])]


def test_rule_groups_keep_their_drawing_order_when_reopened(
    window: MainWindow, tmp_path: Path
) -> None:
    for name, depths in (("A", (1,)), ("B", (0,))):
        window._add_rule_group()
        for depth in depths:
            window._append_overlay(OverlayType.TEXT)
            window._overlays[0].update(name=name, z_index=depth)
    target = tmp_path / "rules.toml"
    assert window._save_overlay_settings_to_file(target)
    assert window._load_overlay_settings_file(target)
    assert _drawn(window) == ["B", "A"]
    # Layers that share a number are separated without changing the order between groups.
    window._active_rule_group_id = window._rule_groups[1]["id"]
    window._rule_groups[1]["branches"][0]["overlays"].append(
        dict(window._rule_groups[1]["branches"][0]["overlays"][0], id="same", name="B2")
    )
    assert window._save_overlay_settings_to_file(target)
    assert window._load_overlay_settings_file(target)
    assert _drawn(window) == ["B", "B2", "A"]


def test_layer_list_order_does_not_force_finished_files_to_run_again(
    window: MainWindow,
) -> None:
    window._append_overlay(OverlayType.TEXT)
    window._append_overlay(OverlayType.TEXT)
    window._overlays[0]["text"] = "front"
    specs = window._to_specs()
    # Earlier versions listed the same layers from back to front.
    assert settings_fingerprint(specs, None) == settings_fingerprint(specs[::-1], None)


def test_file_opened_through_another_path_is_one_queue_row(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    source = _queue(window, tmp_path, 1)[0]
    window._load_pdf(tmp_path / "out" / ".." / source.name)
    window._append_overlay(OverlayType.TEXT)
    started = []
    monkeypatch.setattr(window, "_start_export", lambda jobs, *_: started.extend(jobs))
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path / "out")
    )
    window._export_single()
    assert [job[0] for job in started] == [source]
    assert window.queue_table.rowCount() == 1


def test_retry_after_clearing_the_queue_keeps_the_subfolder(
    window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    source = _queue(window, tmp_path, 1)[0]
    destination = tmp_path / "out" / "sub" / "doc0-watermask.pdf"
    window._populate_queue([(source, destination)])
    window._last_export_jobs = [(source, destination)]
    window._show_file_error(str(source), "locked")
    window._capture_results("")
    window._clear_queue()
    started = []
    monkeypatch.setattr(window, "_start_export", lambda jobs, *_: started.extend(jobs))
    window._retry_failed_results()
    assert started == [(source, destination)]


def test_rules_added_during_a_batch_still_close_the_search_tab(window: MainWindow) -> None:
    window.batch_tabs.setEnabled(False)
    window._add_rule_group()
    window.batch_tabs.setEnabled(True)
    assert not window.page_filter_enabled.isEnabled()


def test_thai_text_sits_where_export_puts_it(window: MainWindow, tmp_path: Path) -> None:
    source = _blank_pdf(tmp_path / "blank.pdf")
    window._load_pdf(source)
    window._append_overlay(OverlayType.TEXT)
    window._overlays[0].update(
        text="ที่กู้ยืม ปฐมฤกษ์", font_size=40, position=Position.TOP_LEFT, font="Mali-Bold"
    )
    apply_overlays(source, tmp_path / "stamped.pdf", window._to_specs())
    with fitz.open(tmp_path / "stamped.pdf") as document:
        pixmap = document[0].get_pixmap()
        exported = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    for shown, real in zip(
        _ink_center(_preview_image(window)), _ink_center(exported), strict=True
    ):
        assert shown == pytest.approx(real, abs=0.3)


@pytest.mark.parametrize("mode", [PositionMode.PRESET, PositionMode.FIXED_MM])
def test_text_is_dragged_by_the_gap_between_letters(
    window: MainWindow, tmp_path: Path, qtbot, mode: PositionMode
) -> None:
    window._load_source(_blank_pdf(tmp_path / "a.pdf"))
    window._append_overlay(OverlayType.TEXT)
    item = window._overlays[0]
    item.update(text="ก          ก", position_mode=mode, x_mm=50.0, y_mm=50.0)
    window._refresh_preview()
    window.show()
    graphic = next(g for g in window._scene.items() if isinstance(g, DraggablePixmapItem))
    view = window.preview
    start = view.mapFromScene(graphic.sceneBoundingRect().center())
    before = graphic.pos()

    viewport = view.viewport()
    qtbot.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(viewport, start + QPoint(0, 20))
    qtbot.mouseMove(viewport, start + QPoint(0, 40))

    assert graphic.pos() != before
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=start + QPoint(0, 40))
