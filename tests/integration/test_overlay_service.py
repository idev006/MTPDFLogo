from pathlib import Path

import fitz
import pytest
from mtpdflogo.domain.models import OverlayType, Position, PositionMode, StampReport
from mtpdflogo.domain.rules import RuleBranch, RuleCondition, RuleGroup
from mtpdflogo.infrastructure.pdf.overlay_service import (
    PageTextRule,
    PdfOverlaySpec,
    apply_overlays,
)
from PIL import Image


def test_text_and_logo_settings_create_valid_output(tmp_path: Path) -> None:
    source = tmp_path / "source.pdf"
    logo = tmp_path / "logo.png"
    output = tmp_path / "output.pdf"

    document = fitz.open()
    document.new_page(width=600, height=800)
    document.save(source)
    document.close()
    Image.new("RGBA", (100, 50), (255, 0, 0, 180)).save(logo)

    apply_overlays(
        source,
        output,
        [
            PdfOverlaySpec(
                overlay_type=OverlayType.TEXT,
                position=Position.MIDDLE_CENTER,
                text="CONFIDENTIAL",
                font_size=28,
                font_path=Path("app/assets/fonts/TH-SarabunNew/THSarabunNew.ttf").resolve(),
                color=(1.0, 0.0, 0.0),
                opacity=0.25,
                rotation=45,
            ),
            PdfOverlaySpec(
                overlay_type=OverlayType.IMAGE,
                position=Position.TOP_RIGHT,
                asset_path=logo,
                width_percent=20,
                opacity=0.5,
                rotation=15,
            ),
        ],
    )

    result = fitz.open(output)
    assert result.page_count == 1
    assert len(result[0].get_images(full=True)) == 2
    result.close()


def test_mixed_portrait_and_landscape_pages_keep_page_geometry(tmp_path: Path) -> None:
    source = tmp_path / "mixed.pdf"
    output = tmp_path / "mixed_marked.pdf"
    document = fitz.open()
    document.new_page(width=600, height=800)
    document.new_page(width=800, height=600)
    document.save(source)
    document.close()

    apply_overlays(
        source,
        output,
        [PdfOverlaySpec(OverlayType.TEXT, Position.TOP_RIGHT, text="MIXED", font_size=18)],
    )

    result = fitz.open(output)
    assert result.page_count == 2
    assert (result[0].rect.width, result[0].rect.height) == (600, 800)
    assert (result[1].rect.width, result[1].rect.height) == (800, 600)
    result.close()


def test_rotated_logo_cache_is_reused_without_double_rotation(tmp_path: Path) -> None:
    source = tmp_path / "rotated-logo.pdf"
    logo = tmp_path / "logo.png"
    output = tmp_path / "rotated-logo-output.pdf"
    document = fitz.open()
    document.new_page(width=400, height=240)
    document.new_page(width=400, height=240)
    document.save(source)
    document.close()
    Image.new("RGBA", (80, 40), (255, 0, 0, 180)).save(logo)

    apply_overlays(
        source,
        output,
        [
            PdfOverlaySpec(
                overlay_type=OverlayType.IMAGE,
                position=Position.MIDDLE_CENTER,
                asset_path=logo,
                width_percent=20,
                rotation=15,
            )
        ],
    )

    with fitz.open(output) as result:
        assert result.page_count == 2
        assert [len(page.get_images(full=True)) for page in result] == [1, 1]


def test_percent_logo_is_decoded_once_per_rendered_size(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "pages.pdf"
    logo = tmp_path / "logo.png"
    output = tmp_path / "output.pdf"
    document = fitz.open()
    for width, height in ((600, 800), (600, 800), (800, 600), (600, 800), (800, 600)):
        document.new_page(width=width, height=height)
    document.save(source)
    document.close()
    Image.new("RGBA", (400, 200), (255, 0, 0, 255)).save(logo)
    opened: list[Path] = []
    real_open = Image.open

    def counting_open(path, *args, **kwargs):
        if path == logo:
            opened.append(path)
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(Image, "open", counting_open)
    apply_overlays(
        source,
        output,
        [
            PdfOverlaySpec(
                OverlayType.IMAGE, position, asset_path=logo, width_percent=20, rotation=90
            )
            for position in (Position.TOP_LEFT, Position.BOTTOM_RIGHT)
        ],
    )

    assert len(opened) == 2  # One per page width, shared by both positions.
    with fitz.open(output) as result:
        for page in result:
            width = page.rect.width * 0.2
            xrefs = {image[0] for image in page.get_images()}
            boxes = sorted(
                (box for xref in xrefs for box in page.get_image_rects(xref)),
                key=lambda box: box.x0,
            )
            assert len(boxes) == 2
            assert all(abs(box.height - width) < 1 for box in boxes)
            assert all(abs(box.width - width / 2) < 1 for box in boxes)
            assert boxes[0].x0 < page.rect.width / 2 < boxes[1].x0


def test_overlay_service_reports_real_page_progress(tmp_path: Path) -> None:
    source = tmp_path / "progress.pdf"
    output = tmp_path / "progress_marked.pdf"
    document = fitz.open()
    for _ in range(3):
        document.new_page()
    document.save(source)
    document.close()
    progress: list[tuple[int, int]] = []

    apply_overlays(
        source,
        output,
        [PdfOverlaySpec(OverlayType.TEXT, Position.TOP_LEFT, text="P")],
        progress_callback=lambda current, total: progress.append((current, total)),
    )

    assert progress == [(1, 3), (2, 3), (3, 3)]


def test_page_text_rule_applies_overlays_only_to_matching_pages(tmp_path: Path) -> None:
    source = tmp_path / "conditional.pdf"
    output = tmp_path / "conditional_marked.pdf"
    document = fitz.open()
    first = document.new_page(width=400, height=240)
    first.insert_text((72, 72), "total amount")
    second = document.new_page(width=400, height=240)
    second.insert_text((72, 72), "amount amount amount")
    third = document.new_page(width=400, height=240)
    third.insert_text((72, 72), "no match")
    document.save(source)
    document.close()

    apply_overlays(
        source,
        output,
        [PdfOverlaySpec(OverlayType.TEXT, Position.TOP_LEFT, text="MATCH")],
        page_text_rule=PageTextRule("amount", min_occurrences=1, max_occurrences=2),
    )

    with fitz.open(output) as result:
        assert [len(page.get_images(full=True)) for page in result] == [1, 0, 0]


def test_page_text_rule_applies_overlays_only_to_page_range(tmp_path: Path) -> None:
    source = tmp_path / "range.pdf"
    output = tmp_path / "range_marked.pdf"
    document = fitz.open()
    for _ in range(4):
        document.new_page(width=400, height=240)
    document.save(source)
    document.close()

    apply_overlays(
        source,
        output,
        [PdfOverlaySpec(OverlayType.TEXT, Position.TOP_LEFT, text="RANGE")],
        page_text_rule=PageTextRule("", page_ranges="2-3"),
    )

    with fitz.open(output) as result:
        assert [len(page.get_images(full=True)) for page in result] == [0, 1, 1, 0]


def test_page_text_rule_counts_keyword_anywhere_on_page() -> None:
    rule = PageTextRule("จำนวนเงิน", min_occurrences=1, max_occurrences=3)

    text = "ข้าพเจ้าขอยืนยันจํานวนเงิน\nหุ้นปกติ\nจํานวนเงิน\nบาท\nจํานวนเงิน"

    assert rule.count_occurrences(text) == 3
    assert rule.matches(text)


def test_page_text_rule_supports_regex() -> None:
    rule = PageTextRule(
        r"จํานวนเงิน\s*บาท\s*\d{1,3}(?:,\d{3})*\.\d{2}",
        use_regex=True,
    )

    assert rule.count_occurrences("จํานวนเงิน\nบาท\n7,500.00") == 1
    assert rule.matches("จํานวนเงิน\nบาท\n7,500.00")
    assert not rule.matches("จํานวนเงิน\nบาท\nเจ็ดพันห้าร้อย")


def test_page_text_rule_reuses_compiled_regex_for_large_searches() -> None:
    rule = PageTextRule(r"\d{3}-\d{3}", use_regex=True)

    first = rule.compiled_regex()
    second = rule.compiled_regex()

    assert first is second
    assert rule.count_occurrences("ref 123-456 ref 999-000") == 2


def test_page_text_rule_reuses_normalized_plain_keyword() -> None:
    rule = PageTextRule("จำนวน เงิน")

    first = rule.searchable_words()
    second = rule.searchable_words()

    assert first is second
    assert first == ("จํานวนเงิน",)
    assert rule.matches("จํานวน\nเงิน")


def test_page_text_rule_stops_regex_counting_after_max_occurrences() -> None:
    rule = PageTextRule(r"\d+", max_occurrences=2, use_regex=True)

    assert rule.count_occurrences("1 2 3 4 5") == 3
    assert not rule.matches("1 2 3 4 5")


def test_page_text_rule_stops_plain_counting_after_max_occurrences() -> None:
    rule = PageTextRule("amount", max_occurrences=2)

    assert rule.count_occurrences("amount amount amount amount") == 3
    assert not rule.matches("amount amount amount amount")


def test_thai_text_exports_as_visible_pdf_overlay_without_question_marks_path(
    tmp_path: Path,
) -> None:
    source = tmp_path / "thai-source.pdf"
    output = tmp_path / "thai-output.pdf"
    document = fitz.open()
    document.new_page(width=400, height=240)
    document.save(source)
    document.close()

    apply_overlays(
        source,
        output,
        [
            PdfOverlaySpec(
                overlay_type=OverlayType.TEXT,
                position=Position.TOP_CENTER,
                position_mode=PositionMode.ABSOLUTE,
                x_percent=50,
                y_percent=25,
                text="ข้อความภาษาไทย",
                font_size=36,
                font_path=Path("app/assets/fonts/TH-SarabunNew/THSarabunNew.ttf").resolve(),
                color=(1.0, 0.0, 0.0),
                opacity=1.0,
                rotation=0,
            )
        ],
    )

    with fitz.open(output) as result:
        assert result.page_count == 1
        assert len(result[0].get_images(full=True)) == 1
        pixmap = result[0].get_pixmap(alpha=False)
        assert any(
            pixmap.samples[index] > 180
            and pixmap.samples[index + 1] < 120
            and pixmap.samples[index + 2] < 120
            for index in range(0, len(pixmap.samples), pixmap.n)
        )


def test_conditional_rule_pipeline_applies_different_layers_per_page(tmp_path: Path) -> None:
    source = tmp_path / "conditional-source.pdf"
    output = tmp_path / "conditional-output.pdf"
    with fitz.open() as document:
        for count in (3, 5, 4):
            page = document.new_page(width=400, height=240)
            page.insert_text((36, 72), " ".join(["amount"] * count))
        document.save(source)
    red = PdfOverlaySpec(
        overlay_type=OverlayType.TEXT,
        position=Position.TOP_LEFT,
        text="THREE",
        color=(1.0, 0.0, 0.0),
    )
    blue = PdfOverlaySpec(
        overlay_type=OverlayType.TEXT,
        position=Position.TOP_RIGHT,
        text="FIVE",
        color=(0.0, 0.0, 1.0),
    )
    rules = [
        RuleGroup(
            "amount",
            "Amount count",
            "amount",
            (
                RuleBranch("three", "Equals 3", (red,), 3, 3),
                RuleBranch("five", "Equals 5", (blue,), 5, 5),
                RuleBranch("else", "Else", (), is_else=True),
            ),
        )
    ]

    apply_overlays(source, output, [], rule_groups=rules)

    with fitz.open(output) as result:
        assert [len(page.get_images(full=True)) for page in result] == [1, 1, 0]


def test_compound_conditions_gate_overlay_export_per_page(tmp_path: Path) -> None:
    source = tmp_path / "compound-source.pdf"
    output = tmp_path / "compound-output.pdf"
    with fitz.open() as document:
        for text in (
            "amount amount amount approved",
            "amount amount amount",
            "amount amount amount amount amount approved",
        ):
            page = document.new_page(width=400, height=240)
            page.insert_text((36, 72), text)
        document.save(source)
    mark = PdfOverlaySpec(
        overlay_type=OverlayType.TEXT,
        position=Position.TOP_LEFT,
        text="MATCH",
        color=(1.0, 0.0, 0.0),
    )
    branch = RuleBranch(
        "approved-three",
        "Amount 3 and approved",
        (mark,),
        conditions=(
            RuleCondition("amount", "Amount", "amount", 3, 3),
            RuleCondition("approved", "Approved", "approved", 1, 1),
        ),
    )
    rules = [RuleGroup("compound", "Compound", "", (branch,))]

    apply_overlays(source, output, [], rule_groups=rules)

    with fitz.open(output) as result:
        assert [len(page.get_images(full=True)) for page in result] == [1, 0, 0]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("physical", [False, True])
def test_logo_is_upright_at_displayed_top_left_on_rotated_pages(
    tmp_path: Path, rotation: int, physical: bool
) -> None:
    source, logo, output = tmp_path / "in.pdf", tmp_path / "logo.png", tmp_path / "out.pdf"
    document = fitz.open()
    document.new_page(width=600, height=800).set_rotation(rotation)
    document.save(source)
    document.close()
    image = Image.new("RGB", (200, 100), (0, 0, 255))
    image.paste((255, 0, 0), (0, 0, 100, 100))  # The left half is red.
    image.save(logo)

    apply_overlays(
        source,
        output,
        [
            PdfOverlaySpec(
                OverlayType.IMAGE,
                Position.TOP_LEFT,
                asset_path=logo,
                width_percent=20,
                width_mm=40 if physical else None,
            )
        ],
    )

    with fitz.open(output) as result:
        page = result[0]
        width = 40 * 72 / 25.4 if physical else page.rect.width * 0.2
        pixels = page.get_pixmap()
        middle = round(18 + width / 4)
        assert pixels.pixel(round(18 + width * 0.25), middle) == (255, 0, 0)
        assert pixels.pixel(round(18 + width * 0.75), middle) == (0, 0, 255)
        assert pixels.pixel(round(18 + width + 5), middle) == (255, 255, 255)


def test_rotated_page_text_is_drawn_at_displayed_top_left(tmp_path: Path) -> None:
    source, output = tmp_path / "in.pdf", tmp_path / "out.pdf"
    document = fitz.open()
    document.new_page(width=600, height=800).set_rotation(90)
    document.save(source)
    document.close()

    apply_overlays(
        source, output, [PdfOverlaySpec(OverlayType.TEXT, Position.TOP_LEFT, text="LONG TEXT LINE")]
    )

    with fitz.open(output) as result:
        pixels = result[0].get_pixmap()
        image = Image.frombytes("L", (pixels.width, pixels.height), bytes(pixels.samples[::3]))
        left, top, right, bottom = image.point(lambda value: 255 - value).getbbox()
        assert left < 100 and top < 100
        assert right - left > 2 * (bottom - top)


def test_percent_logo_keeps_print_resolution_without_upscaling(tmp_path: Path) -> None:
    source, output = tmp_path / "in.pdf", tmp_path / "out.pdf"
    document = fitz.open()
    document.new_page(width=600, height=800)
    document.save(source)
    document.close()
    for pixels, expected in ((2000, 240), (150, 150)):
        logo = tmp_path / f"logo-{pixels}.png"
        Image.new("RGB", (pixels, pixels), "red").save(logo)
        apply_overlays(
            source,
            output,
            [
                PdfOverlaySpec(
                    OverlayType.IMAGE, Position.TOP_LEFT, asset_path=logo, width_percent=10
                )
            ],
        )
        with fitz.open(output) as result:
            info = result[0].get_image_info()[0]
            assert info["width"] == expected
            assert abs(fitz.Rect(info["bbox"]).width - 60) < 0.1


def test_stamp_report_lists_pages_without_overlay(tmp_path: Path) -> None:
    source, output = tmp_path / "in.pdf", tmp_path / "out.pdf"
    document = fitz.open()
    for text in ("receipt", "cover", "receipt"):
        document.new_page().insert_text((50, 50), text)
    document.save(source)
    document.close()
    specs = [PdfOverlaySpec(OverlayType.TEXT, Position.TOP_LEFT, text="OK")]

    assert apply_overlays(source, output, specs) == StampReport(3)
    assert apply_overlays(
        source, output, specs, page_text_rule=PageTextRule("receipt")
    ) == StampReport(3, (2,))
    empty = [PdfOverlaySpec(OverlayType.TEXT, Position.TOP_LEFT, text="")]
    assert apply_overlays(source, output, empty).stamped_pages == 0


def test_last_page_is_resolved_per_document(tmp_path: Path) -> None:
    for pages in (1, 4):
        source = tmp_path / f"{pages}.pdf"
        with fitz.open() as document:
            for _ in range(pages):
                document.new_page()
            document.save(source)
        report = apply_overlays(
            source,
            tmp_path / f"{pages}-out.pdf",
            [PdfOverlaySpec(OverlayType.TEXT, Position.MIDDLE_CENTER, text="X")],
            page_text_rule=PageTextRule("", page_ranges="last"),
        )
        assert report.unstamped_pages == tuple(range(1, pages))


def _stamp_box(path: Path) -> tuple[int, int, tuple[int, int, int, int] | None]:
    with fitz.open(path) as document:
        pixels = document[0].get_pixmap()
        page = Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples)
    ink = page.convert("L").point(lambda value: 255 if value < 200 else 0).getbbox()
    return page.width, page.height, ink


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [None, (100, 100, 500, 750), (20, 20, 580, 780)])
def test_stamp_keeps_its_margin_on_rotated_and_cropped_pages(tmp_path, rotation, crop) -> None:
    source, output = tmp_path / "in.pdf", tmp_path / "out.pdf"
    with fitz.open() as document:
        page = document.new_page(width=600, height=800)
        if crop:
            page.set_cropbox(fitz.Rect(crop))
        page.set_rotation(rotation)
        document.save(source)
    spec = PdfOverlaySpec(
        overlay_type=OverlayType.TEXT, position=Position.BOTTOM_RIGHT, text="APPROVED"
    )

    apply_overlays(source, output, [spec])

    width, height, ink = _stamp_box(output)
    assert ink is not None
    assert width - ink[2] == pytest.approx(30, abs=3)
    assert height - ink[3] == pytest.approx(30, abs=3)
    assert ink[2] - ink[0] > ink[3] - ink[1]  # Still reads left to right.
    with fitz.open(output) as document:
        assert document[0].rotation == rotation


def test_same_text_is_drawn_once_per_document(tmp_path, monkeypatch) -> None:
    from mtpdflogo.infrastructure.pdf import overlay_service

    source, output = tmp_path / "in.pdf", tmp_path / "out.pdf"
    with fitz.open() as document:
        for _ in range(4):
            document.new_page()
        document.save(source)
    drawn: list[str] = []
    draw = overlay_service.render_text_layer
    monkeypatch.setattr(
        overlay_service, "render_text_layer",
        lambda spec: drawn.append(spec.text) or draw(spec),
    )

    apply_overlays(
        source, output,
        [PdfOverlaySpec(
            overlay_type=OverlayType.TEXT, position=Position.MIDDLE_CENTER, text="SAME"
        )],
    )

    assert drawn == ["SAME"]
    with fitz.open(output) as document:
        assert all(len(page.get_images()) == 1 for page in document)


def test_scanned_page_is_reported_when_a_condition_needs_its_text(tmp_path) -> None:
    source, output, scan = tmp_path / "in.pdf", tmp_path / "out.pdf", tmp_path / "scan.png"
    Image.new("RGB", (60, 60), "gray").save(scan)
    with fitz.open() as document:
        document.new_page().insert_text((40, 72), "public")
        document.new_page().insert_image(fitz.Rect(0, 0, 300, 300), filename=scan)
        document.new_page()  # Blank, not scanned.
        document.save(source)
    spec = PdfOverlaySpec(
        overlay_type=OverlayType.TEXT, position=Position.MIDDLE_CENTER, text="OK"
    )
    condition = RuleCondition("c", "c", "secret", 1, None, negate=True)
    group = RuleGroup(
        "g", "g", "", (RuleBranch("b", "b", (spec,), conditions=(condition,)),)
    )

    report = apply_overlays(source, output, [], rule_groups=[group])

    assert report == StampReport(3, (), (2,))
    assert apply_overlays(source, output, [spec]).unreadable_pages == ()


def test_damaged_source_is_reported(tmp_path) -> None:
    source, output = tmp_path / "in.pdf", tmp_path / "out.pdf"
    with fitz.open() as document:
        for number in range(20):
            document.new_page().insert_text((40, 72), f"page {number} " * 20)
        document.save(source)
    content = source.read_bytes()
    source.write_bytes(content[: content.rindex(b"xref\n0")])  # Lost its index.
    spec = PdfOverlaySpec(
        overlay_type=OverlayType.TEXT, position=Position.MIDDLE_CENTER, text="OK"
    )

    assert apply_overlays(source, output, [spec]).repaired
