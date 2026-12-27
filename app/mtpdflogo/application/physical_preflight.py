"""Check physical overlay bounds on applicable pages without writing output."""

from pathlib import Path

import fitz
from PIL import Image

from mtpdflogo.application.positioning import resolve_overlay_top_left
from mtpdflogo.application.rule_pipeline import resolve_page_overlays
from mtpdflogo.application.text_tokens import TextTokens
from mtpdflogo.domain.models import OverlayType, PositionMode
from mtpdflogo.domain.rules import RuleGroup, RuleScope
from mtpdflogo.infrastructure.pdf.overlay_service import (
    PageTextRule,
    PdfOverlaySpec,
    render_physical_layer,
)

_EXIF_ORIENTATION = 0x0112
# Raised while reading a damaged PDF; problems with the layers themselves are ValueError/OSError.
UNREADABLE_PDF_ERRORS = (RuntimeError, fitz.mupdf.FzErrorBase)


# (layer, page width, units per mm) -> (width, height); share one between the files of a batch,
# because measuring a logo decodes the whole picture.
SizeCache = dict[tuple[PdfOverlaySpec, float, float], tuple[float, float]]


def _needs_check(spec: PdfOverlaySpec) -> bool:
    return (
        spec.enabled
        and spec.position_mode is PositionMode.FIXED_MM
        and (spec.overlay_type is not OverlayType.TEXT or bool(spec.text))
    )


def _open_pdf(source: Path) -> fitz.Document | None:
    """None when the file cannot be read: export then reports that one file as failed."""
    try:
        document = fitz.open(source)
    except Exception:
        return None
    if document.needs_pass:
        document.close()
        return None
    return document


def _image_size(source: Path) -> tuple[int, int] | None:
    """Size as displayed, without decoding the picture; None when it cannot be read."""
    try:
        with Image.open(source) as image:
            turned = image.getexif().get(_EXIF_ORIENTATION, 1) in {5, 6, 7, 8}
            return (image.height, image.width) if turned else image.size
    except Exception:
        return None


def validate_physical_source(
    source: Path, specs: list[PdfOverlaySpec], rule: PageTextRule | None,
    tokens: TextTokens | None = None,
    cache: SizeCache | None = None,
) -> None:
    active = [spec for spec in specs if _needs_check(spec)]
    if not active:
        return
    cache = {} if cache is None else cache

    def check(width: float, height: float, units: float, page: int, pages: int) -> None:
        for spec in tokens.fill_specs(active, page, pages) if tokens else active:
            key = (spec, width, units)
            if key not in cache:
                _, w, h = render_physical_layer(spec, width, units)
                cache[key] = (w, h)
            w, h = cache[key]
            try:
                resolve_overlay_top_left(
                    page_width=width, page_height=height, overlay_width=w, overlay_height=h,
                    position=spec.position, position_mode=spec.position_mode,
                    x_mm=spec.x_mm, y_mm=spec.y_mm, units_per_mm=units,
                    anchor_mode=spec.anchor_mode,
                )
            except ValueError as error:
                raise ValueError(f"{source.name}, page {page}: {error}") from error

    if source.suffix.lower() == ".pdf":
        document = _open_pdf(source)
        if document is None:
            return
        with document:
            for number, page in enumerate(document, 1):
                if rule and (
                    not rule.matches_page(number, document.page_count)
                    or not rule.matches(page.get_text())
                ):
                    continue
                check(page.rect.width, page.rect.height, 72 / 25.4, number, document.page_count)
    elif (size := _image_size(source)) is not None:
        check(*size, 96 / 25.4, 1, 1)


def validate_rule_physical_source(
    source: Path,
    groups: list[RuleGroup] | tuple[RuleGroup, ...],
    tokens: TextTokens | None = None,
    cache: SizeCache | None = None,
) -> None:
    """Validate only physical layers selected by rules on each actual page."""
    if not any(
        _needs_check(spec)
        for group in groups
        if group.enabled
        for branch in group.branches
        if branch.enabled
        for spec in branch.overlays
    ):
        return
    cache = {} if cache is None else cache

    def check(
        specs: list[PdfOverlaySpec],
        width: float,
        height: float,
        units: float,
        page_number: int,
        page_count: int,
    ) -> None:
        if tokens is not None:
            specs = tokens.fill_specs(specs, page_number, page_count)
        for spec in specs:
            if not _needs_check(spec):
                continue
            key = (spec, width, units)
            if key not in cache:
                _, layer_width, layer_height = render_physical_layer(spec, width, units)
                cache[key] = (layer_width, layer_height)
            layer_width, layer_height = cache[key]
            try:
                resolve_overlay_top_left(
                    page_width=width,
                    page_height=height,
                    overlay_width=layer_width,
                    overlay_height=layer_height,
                    position=spec.position,
                    position_mode=spec.position_mode,
                    x_mm=spec.x_mm,
                    y_mm=spec.y_mm,
                    units_per_mm=units,
                    anchor_mode=spec.anchor_mode,
                )
            except ValueError as error:
                raise ValueError(f"{source.name}, page {page_number}: {error}") from error

    if source.suffix.lower() == ".pdf":
        document = _open_pdf(source)
        if document is None:
            return
        with document:
            document_text = None
            if any(
                group.enabled
                and (
                    group.scope is RuleScope.DOCUMENT
                    or any(
                        condition.enabled and condition.scope is RuleScope.DOCUMENT
                        for branch in group.branches
                        for condition in branch.conditions
                    )
                )
                for group in groups
            ):
                document_text = "\n".join(page.get_text("text") for page in document)
            for page_number, page in enumerate(document, 1):
                selected, _matches = resolve_page_overlays(
                    groups,
                    page_text=page.get_text("text"),
                    page_number=page_number,
                    document_text=document_text,
                    page_count=document.page_count,
                )
                check(
                    selected, page.rect.width, page.rect.height, 72 / 25.4,
                    page_number, document.page_count,
                )
    else:
        selected, _matches = resolve_page_overlays(
            groups,
            page_text="",
            page_number=1,
            document_text="",
            page_count=1,
        )
        size = _image_size(source)
        if size is not None:
            check(selected, *size, 96 / 25.4, 1, 1)
