from dataclasses import replace
from datetime import datetime
from pathlib import Path

import fitz
import pytest
from mtpdflogo.application.export_engine import ExportEngine
from mtpdflogo.application.export_policy import preflight_batch_export
from mtpdflogo.application.text_tokens import TextTokens, tokens_for_jobs
from mtpdflogo.config import font_directory
from mtpdflogo.domain.models import OverlayType, Position, PositionMode
from mtpdflogo.infrastructure.pdf import overlay_service
from mtpdflogo.infrastructure.pdf.overlay_service import PdfOverlaySpec

WHEN = datetime(2026, 1, 5, 9, 7)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ลงวันที่ {วันที่}", "ลงวันที่ 5 มกราคม 2569"),
        ("{วันที่สั้น} {เวลา}", "05/01/2569 09:07"),
        ("{ชื่อไฟล์} หน้า {หน้า}/{จำนวนหน้า}", "ใบเสร็จ {หน้า} หน้า 2/9"),
        ("{เลขรัน} {เลขรัน:0001} {เลขรัน:0998}", "3 0003 1000"),
        ("{หน้า:2} {ไม่รู้จัก} {}", "{หน้า:2} {ไม่รู้จัก} {}"),
    ],
)
def test_values_are_filled_once_and_unknown_braces_stay(text: str, expected: str) -> None:
    # A file name that looks like a token is printed as it is.
    tokens = TextTokens("ใบเสร็จ {หน้า}", 3, WHEN)
    assert tokens.fill(text, 2, 9) == expected


def _spec(text: str, **changes) -> PdfOverlaySpec:
    return replace(
        PdfOverlaySpec(overlay_type=OverlayType.TEXT, position=Position.TOP_LEFT, text=text),
        **changes,
    )


def _jobs(tmp_path: Path, count: int) -> list[tuple[Path, Path]]:
    jobs = []
    for index in range(count):
        source = tmp_path / f"f{index}.pdf"
        with fitz.open() as document:
            document.new_page()
            document.new_page()
            document.save(source)
        jobs.append((source, tmp_path / "out" / source.name))
    return jobs


@pytest.mark.parametrize("mode", [PositionMode.PRESET, PositionMode.FIXED_MM])
def test_each_page_is_drawn_with_its_own_values(tmp_path, monkeypatch, mode) -> None:
    drawn = []
    render = overlay_service.render_text_layer
    monkeypatch.setattr(
        overlay_service, "render_text_layer",
        lambda spec: drawn.append(spec.text) or render(replace(spec, text="x")),
    )
    source, destination = _jobs(tmp_path, 1)[0]
    overlay_service.apply_overlays(
        source, destination, [_spec("{หน้า}/{จำนวนหน้า}", position_mode=mode, x_mm=5, y_mm=5)],
        tokens=TextTokens("f", 1, WHEN),
    )
    assert drawn == ["1/2", "2/2"]


def test_bounds_are_checked_with_the_text_that_will_be_printed(tmp_path) -> None:
    jobs = _jobs(tmp_path, 1)
    result = preflight_batch_export(
        jobs=jobs, input_root=None, output_root=tmp_path / "out", has_effective_overlay=True,
        page_filter_error=None, missing_logo_paths=[], page_text_rule=None, overwrite=False,
        resume_enabled=True,
        specs=[_spec("{เลขรัน:1}", position_mode=PositionMode.FIXED_MM, x_mm=204, y_mm=5,
                     font_size=20)],
        tokens={jobs[0][0]: TextTokens("f", 999_999_999_999, WHEN)},
    )
    assert not result.ok


def test_finished_file_is_redone_only_when_its_printed_number_changed(tmp_path) -> None:
    jobs = _jobs(tmp_path, 2)
    manifest = tmp_path / "out" / "status.json"

    def run(text: str, numbers: dict[Path, int] | None = None) -> int:
        return ExportEngine(
            jobs, [_spec(text)], None, manifest, 1, tokens=tokens_for_jobs(jobs, numbers)
        ).run().skipped

    moved = {jobs[0][0]: 1, jobs[1][0]: 3}
    assert run("same") == 0
    assert run("same", moved) == 2  # No number is printed, so the order does not matter.
    font = next(font_directory().rglob("*.ttf"))
    specs = [_spec("{เลขรัน}", font_path=font)]

    def run_numbered(numbers: dict[Path, int] | None = None) -> int:
        tokens = tokens_for_jobs(jobs, numbers)
        return ExportEngine(jobs, specs, None, manifest, 1, tokens=tokens).run().skipped

    assert run_numbered() == 0
    assert run_numbered() == 2
    assert run_numbered(moved) == 1
