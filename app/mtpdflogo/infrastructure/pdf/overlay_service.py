"""Apply independent text and image overlays to PDF files."""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

import fitz
from PIL import Image, ImageDraw, ImageFont

from mtpdflogo.application.page_ranges import PageRange, page_in_ranges, parse_page_ranges
from mtpdflogo.application.positioning import resolve_overlay_top_left
from mtpdflogo.application.rule_pipeline import groups_read_text, resolve_page_overlays
from mtpdflogo.application.text_matching import count_words, normalize_text, searchable_text
from mtpdflogo.application.text_tokens import TextTokens
from mtpdflogo.domain.models import OverlayType, Position, PositionMode, StampReport
from mtpdflogo.domain.rules import RuleGroup, RuleScope

# Logo pixels per PDF point: 4 is 288 dpi.
_LOGO_RASTER_SCALE = 4


@dataclass(frozen=True, slots=True)
class PdfOverlaySpec:
    overlay_type: OverlayType
    position: Position
    position_mode: PositionMode = PositionMode.PRESET
    x_percent: float | None = None
    y_percent: float | None = None
    text: str = ""
    asset_path: Path | None = None
    font_size: float = 32.0
    font_path: Path | None = None
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)
    opacity: float = 1.0
    rotation: int = 0
    width_percent: float = 12.0
    margin_pt: float = 18.0
    enabled: bool = True
    z_index: int = 0
    x_mm: float | None = None
    y_mm: float | None = None
    width_mm: float | None = None
    anchor_mode: str = "top_left"


@dataclass(frozen=True, slots=True)
class PageTextRule:
    keyword: str
    min_occurrences: int = 1
    max_occurrences: int | None = None
    case_sensitive: bool = False
    use_regex: bool = False
    page_ranges: str = ""
    accepted_words: tuple[str, ...] = ()
    _compiled_regex: re.Pattern[str] | None = field(
        default=None,
        init=False,
        repr=False,
        compare=False,
    )
    _parsed_page_ranges: tuple[PageRange, ...] | None = field(
        default=None,
        init=False,
        repr=False,
        compare=False,
    )
    _searchable_words: tuple[str, ...] | None = field(
        default=None,
        init=False,
        repr=False,
        compare=False,
    )

    def normalized_pattern(self) -> str:
        return normalize_text(self.keyword)

    def count_occurrences(self, text: str) -> int:
        if not self.keyword.strip():
            return 0
        if self.use_regex:
            content = normalize_text(text)
            count = 0
            for _match in self.compiled_regex().finditer(content):
                count += 1
                if self.max_occurrences is not None and count > self.max_occurrences:
                    return count
            return count
        return count_words(
            searchable_text(text, self.case_sensitive),
            self.searchable_words(),
            stop_after=self.max_occurrences,
        )

    def compiled_regex(self) -> re.Pattern[str]:
        """Return a cached regex matching the normalized PDF text layer."""
        if not self.use_regex:
            raise ValueError("compiled_regex is only available when use_regex=True")
        if self._compiled_regex is None:
            flags = 0 if self.case_sensitive else re.IGNORECASE
            object.__setattr__(
                self,
                "_compiled_regex",
                re.compile(self.normalized_pattern(), flags),
            )
        return self._compiled_regex

    def searchable_words(self) -> tuple[str, ...]:
        """Return the cached keyword and accepted words, normalized like the pages."""
        if self._searchable_words is None:
            object.__setattr__(
                self,
                "_searchable_words",
                tuple(
                    searchable_text(word, self.case_sensitive)
                    for word in (self.keyword, *self.accepted_words)
                ),
            )
        return self._searchable_words

    def matches(self, text: str) -> bool:
        return self.matches_count(self.count_occurrences(text))

    def matches_count(self, count: int) -> bool:
        """Single acceptance rule shared by search diagnostics and export."""
        if not self.keyword.strip():
            return True
        if count < self.min_occurrences:
            return False
        if self.max_occurrences is not None and count > self.max_occurrences:
            return False
        return True

    def matches_page(self, page_number: int, page_count: int | None = None) -> bool:
        return page_in_ranges(page_number, self.parsed_page_ranges(), page_count)

    def parsed_page_ranges(self) -> tuple[PageRange, ...]:
        if self._parsed_page_ranges is None:
            object.__setattr__(
                self,
                "_parsed_page_ranges",
                parse_page_ranges(self.page_ranges),
            )
        return self._parsed_page_ranges


def _requires_explicit_font(value: str) -> bool:
    return any(ord(character) > 127 for character in value)


def _anchor_rect(
    page_rect: fitz.Rect,
    spec: PdfOverlaySpec,
    position: Position,
    width: float,
    height: float,
    margin: float,
) -> fitz.Rect:
    x, y = resolve_overlay_top_left(
        page_width=page_rect.width,
        page_height=page_rect.height,
        overlay_width=width,
        overlay_height=height,
        position=position,
        position_mode=spec.position_mode,
        x_percent=spec.x_percent,
        y_percent=spec.y_percent,
        x_mm=spec.x_mm,
        y_mm=spec.y_mm,
        anchor_mode=spec.anchor_mode,
        margin=margin,
    )
    horizontal = page_rect.x0 + x
    vertical = page_rect.y0 + y
    return fitz.Rect(horizontal, vertical, horizontal + width, vertical + height)


# spec -> (PDF xref, width, height) in points
_TextCache = dict[PdfOverlaySpec, tuple[int, float, float]]


def _apply_text(
    page: fitz.Page, page_rect: fitz.Rect, spec: PdfOverlaySpec, text_cache: _TextCache
) -> None:
    _apply_text_as_image(page, page_rect, spec, text_cache)


def _apply_text_as_image(
    page: fitz.Page,
    page_rect: fitz.Rect,
    spec: PdfOverlaySpec,
    text_cache: _TextCache,
) -> None:
    """Render text to a transparent image so Thai/Unicode glyphs survive PDF export."""
    if not spec.text:
        return
    if spec in text_cache:
        # Drawing and compressing the same text on every page is most of the export time.
        xref, width, height = text_cache[spec]
        rect = _anchor_rect(page_rect, spec, spec.position, width, height, spec.margin_pt)
        _insert_upright(page, rect, xref=xref)
        return
    image, width, height = render_text_layer(spec)
    stream = BytesIO()
    image.save(stream, format="PNG")
    rect = _anchor_rect(page_rect, spec, spec.position, width, height, spec.margin_pt)
    text_cache[spec] = (_insert_upright(page, rect, stream=stream.getvalue()), width, height)


def _insert_upright(page: fitz.Page, rect: fitz.Rect, **image: Any) -> int:
    """Insert at a rect measured on the page as displayed, honouring /Rotate."""
    rotation = page.rotation
    if not rotation:
        return page.insert_image(rect, overlay=True, **image)
    # PyMuPDF misplaces images on pages that are both rotated and cropped, so insert on the
    # unrotated page and map the displayed position ourselves.
    page.set_rotation(0)
    try:
        width, height = page.rect.width, page.rect.height
        to_unrotated = {
            90: fitz.Matrix(0, -1, 1, 0, 0, height),
            180: fitz.Matrix(-1, 0, 0, -1, width, height),
            270: fitz.Matrix(0, 1, -1, 0, width, 0),
        }[rotation]
        return page.insert_image(rect * to_unrotated, rotate=rotation, overlay=True, **image)
    finally:
        page.set_rotation(rotation)


def open_rgba(image: Image.Image) -> Image.Image:
    """Convert any supported picture to RGBA, keeping the grays of 16-bit files."""
    if image.mode.startswith("I"):
        # Pillow would clip 0-65535 at 255, which turns the whole picture white.
        image = image.point(lambda value: value / 256).convert("L")
    return image.convert("RGBA")


def render_text_layer(spec: PdfOverlaySpec) -> tuple[Image.Image, float, float]:
    """Transparent text raster and point dimensions shared with physical preview."""
    scale = 3
    if _requires_explicit_font(spec.text) and (
        spec.font_path is None or not spec.font_path.exists()
    ):
        raise FileNotFoundError("Unicode/Thai text overlay requires a bundled font")
    font = (
        ImageFont.truetype(str(spec.font_path), max(1, round(spec.font_size * scale)))
        if spec.font_path and spec.font_path.exists()
        else ImageFont.load_default()
    )
    padding = 12 * scale
    probe = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    draw = ImageDraw.Draw(probe)
    bbox = draw.multiline_textbbox((padding, padding), spec.text, font=font, spacing=4 * scale)
    left = min(0, bbox[0] - padding)
    top = min(0, bbox[1] - padding)
    right = max(padding, bbox[2] + padding)
    bottom = max(padding, bbox[3] + padding)
    image = Image.new(
        "RGBA",
        (max(1, right - left), max(1, bottom - top)),
        (0, 0, 0, 0),
    )
    draw = ImageDraw.Draw(image)
    color = tuple(round(channel * 255) for channel in spec.color)
    draw.multiline_text(
        (padding - left, padding - top),
        spec.text,
        font=font,
        fill=(*color, round(255 * spec.opacity)),
        spacing=4 * scale,
    )
    image = image.rotate(-spec.rotation, expand=True, resample=Image.Resampling.BICUBIC)
    return image, image.width / scale, image.height / scale


def render_physical_layer(
    spec: PdfOverlaySpec, page_width: float, units_per_mm: float = 72 / 25.4,
) -> tuple[Image.Image, float, float]:
    """Render physical overlays; image documents use an explicit 96-dpi convention."""
    if spec.overlay_type is OverlayType.TEXT:
        image, width, height = render_text_layer(spec)
        factor = units_per_mm / (72 / 25.4)
        return image, width * factor, height * factor
    if spec.asset_path is None:
        raise FileNotFoundError("Logo asset not found")
    with Image.open(spec.asset_path) as source:
        image = open_rgba(source)
    width = (
        spec.width_mm * units_per_mm if spec.width_mm is not None
        else page_width * spec.width_percent / 100
    )
    if not 0 < width <= 2000 * units_per_mm:
        raise ValueError("Invalid logo width")
    # Render above document resolution without changing the physical extent.
    raster_width = max(1, round(width * _LOGO_RASTER_SCALE))
    factor = width / raster_width
    image = image.resize(
        (raster_width, max(1, round(raster_width * image.height / image.width))),
        Image.Resampling.LANCZOS,
    )
    image.putalpha(image.getchannel("A").point(lambda value: round(value * spec.opacity)))
    image = image.rotate(-spec.rotation, expand=True, resample=Image.Resampling.BICUBIC)
    return image, image.width * factor, image.height * factor


# (asset, opacity, rotation, target width) -> (PDF xref, width, height) in points
_ImageCache = dict[tuple[Path | None, float, int, int], tuple[int, float, float]]


def _apply_image(
    page: fitz.Page,
    page_rect: fitz.Rect,
    spec: PdfOverlaySpec,
    image_cache: _ImageCache,
) -> None:
    target_width = max(1, round(page_rect.width * spec.width_percent / 100))
    cache_key = (spec.asset_path, spec.opacity, spec.rotation, target_width)
    cached = image_cache.get(cache_key)
    if cached is not None:
        # Decoding and resampling a large logo is slow, so do it once per document.
        xref, width, height = cached
        rect = _anchor_rect(page_rect, spec, spec.position, width, height, spec.margin_pt)
        _insert_upright(page, rect, xref=xref)
        return
    if spec.asset_path is None or not spec.asset_path.exists():
        raise FileNotFoundError(f"Logo asset not found: {spec.asset_path}")
    with Image.open(spec.asset_path) as source_image:
        image = open_rgba(source_image)
        # Keep logos sharp in print, but never invent pixels the source does not have.
        raster_width = max(target_width, min(image.width, target_width * _LOGO_RASTER_SCALE))
        raster_height = max(1, round(raster_width * image.height / image.width))
        image = image.resize((raster_width, raster_height), Image.Resampling.LANCZOS)
        if spec.opacity < 1.0:
            alpha = image.getchannel("A").point(lambda value: round(value * spec.opacity))
            image.putalpha(alpha)
        if spec.rotation % 360:
            image = image.rotate(-spec.rotation, expand=True, resample=Image.Resampling.BICUBIC)
    points_per_pixel = target_width / raster_width
    width, height = image.width * points_per_pixel, image.height * points_per_pixel
    rect = _anchor_rect(page_rect, spec, spec.position, width, height, spec.margin_pt)
    stream = BytesIO()
    image.save(stream, format="PNG")
    xref = _insert_upright(page, rect, stream=stream.getvalue())
    image_cache[cache_key] = (xref, width, height)


def apply_overlays(
    source: Path,
    destination: Path,
    overlays: list[PdfOverlaySpec],
    page_text_rule: PageTextRule | None = None,
    rule_groups: list[RuleGroup] | tuple[RuleGroup, ...] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    tokens: TextTokens | None = None,
) -> StampReport:
    """Create one marked PDF and report the pages that received no overlay."""
    if source.resolve() == destination.resolve():
        raise ValueError("destination must not overwrite the source PDF")
    destination.parent.mkdir(parents=True, exist_ok=True)
    legacy_active = sorted(
        (item for item in overlays if item.enabled), key=lambda item: item.z_index
    )
    with fitz.open(source) as document:
        if document.needs_pass:
            raise ValueError("ไฟล์นี้ตั้งรหัสผ่านไว้ ต้องปลดรหัสก่อนใช้งาน")
        image_cache: _ImageCache = {}
        text_cache: _TextCache = {}
        physical_cache = {}
        unstamped_pages: list[int] = []
        unreadable_pages: list[int] = []
        total_pages = document.page_count
        document_text = None
        # Look before stamping: pages may share one image list, which then also holds our stamp.
        has_picture = (
            [bool(page.get_images()) for page in document]
            if rule_groups is not None or page_text_rule is not None
            else []
        )
        if rule_groups is not None and any(
            group.enabled
            and (
                group.scope is RuleScope.DOCUMENT
                or any(
                    condition.enabled and condition.scope is RuleScope.DOCUMENT
                    for branch in group.branches
                    for condition in branch.conditions
                )
            )
            for group in rule_groups
        ):
            document_text = "\n".join(page.get_text("text") for page in document)
        for page_number, page in enumerate(document, 1):
            if cancel_check and cancel_check():
                raise RuntimeError("batch cancelled")
            page_rect = page.rect
            page_text: str | None = None  # Set only when a condition needs the text.
            if rule_groups is not None:
                rule_text = page.get_text("text")
                if groups_read_text(rule_groups, page_number, total_pages):
                    page_text = rule_text
                selected, _matches = resolve_page_overlays(
                    rule_groups,
                    page_text=rule_text,
                    page_number=page_number,
                    document_text=document_text,
                    page_count=total_pages,
                )
                active = sorted(
                    (item for item in selected if item.enabled),
                    key=lambda item: item.z_index,
                )
                should_apply = bool(active)
            else:
                active = legacy_active
                should_apply = page_text_rule is None or page_text_rule.matches_page(
                    page_number, total_pages
                )
                if should_apply and page_text_rule is not None:
                    rule_text = page.get_text("text")
                    if page_text_rule.keyword:
                        page_text = rule_text
                    should_apply = page_text_rule.matches(rule_text)
            if (
                page_text is not None
                and not page_text.strip()
                and has_picture[page_number - 1]
            ):
                unreadable_pages.append(page_number)
            stamped = False
            if should_apply:
                if tokens is not None:
                    active = tokens.fill_specs(active, page_number, total_pages)
                for spec in active:
                    if spec.overlay_type is OverlayType.TEXT and not spec.text:
                        continue
                    stamped = True
                    if spec.position_mode is PositionMode.FIXED_MM or spec.width_mm is not None:
                        key = (spec, page_rect.width, page.rotation)
                        if key not in physical_cache:
                            image, width, height = render_physical_layer(spec, page_rect.width)
                            stream = BytesIO()
                            image.save(stream, format="PNG")
                            physical_cache[key] = (stream.getvalue(), width, height, 0)
                        data, width, height, xref = physical_cache[key]
                        rect = _anchor_rect(
                            page_rect, spec, spec.position, width, height, spec.margin_pt
                        )
                        xref = _insert_upright(page, rect, stream=data, xref=xref)
                        physical_cache[key] = (data, width, height, xref)
                    elif spec.overlay_type is OverlayType.TEXT:
                        _apply_text(page, page_rect, spec, text_cache)
                    else:
                        _apply_image(page, page_rect, spec, image_cache)
            if not stamped:
                unstamped_pages.append(page_number)
            if progress_callback:
                progress_callback(page_number, total_pages)
        with tempfile.NamedTemporaryFile(
            prefix=f".{destination.stem}-",
            suffix=".tmp.pdf",
            dir=destination.parent,
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
        try:
            document.save(temporary_path, deflate=True, garbage=0)
            temporary_path.replace(destination)
        finally:
            temporary_path.unlink(missing_ok=True)
        repaired = document.is_repaired
    return StampReport(
        total_pages, tuple(unstamped_pages), tuple(unreadable_pages), repaired
    )
