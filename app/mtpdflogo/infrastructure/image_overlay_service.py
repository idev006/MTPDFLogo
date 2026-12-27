"""Apply independent text and logo overlays to image files."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from mtpdflogo.application.positioning import resolve_overlay_top_left
from mtpdflogo.application.text_tokens import TextTokens
from mtpdflogo.domain.models import OverlayType, PositionMode, StampReport
from mtpdflogo.infrastructure.pdf.overlay_service import (
    PdfOverlaySpec,
    _requires_explicit_font,
    open_rgba,
    render_physical_layer,
)

TEXT_RASTER_SCALE = 3
# Pillow's default of 75 visibly damages scans; 95 keeps them close to the original.
JPEG_QUALITY = 95


def apply_image_overlays(
    source: Path,
    destination: Path,
    overlays: list[PdfOverlaySpec],
    cancel_check: Callable[[], bool] | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    tokens: TextTokens | None = None,
) -> StampReport:
    """Create one watermarked image; the report treats the image as one page."""
    if source.resolve() == destination.resolve():
        raise ValueError("destination must not overwrite the source image")
    if cancel_check and cancel_check():
        raise RuntimeError("batch cancelled")
    destination.parent.mkdir(parents=True, exist_ok=True)
    active = sorted((item for item in overlays if item.enabled), key=lambda item: item.z_index)
    if tokens is not None:
        active = tokens.fill_specs(active, 1, 1)
    with Image.open(source) as source_image:
        base = open_rgba(ImageOps.exif_transpose(source_image))
        metadata = _print_metadata(source_image)
        stamped = False
        for spec in active:
            if spec.overlay_type is OverlayType.TEXT and not spec.text:
                continue
            stamped = True
            if spec.position_mode is PositionMode.FIXED_MM or spec.width_mm is not None:
                layer, width, height = render_physical_layer(spec, base.width, 96 / 25.4)
                layer = layer.resize(
                    (max(1, round(width)), max(1, round(height))), Image.Resampling.LANCZOS
                )
                base.alpha_composite(layer, _anchor_xy(base.size, layer.size, spec))
            elif spec.overlay_type is OverlayType.TEXT:
                _apply_text(base, spec)
            else:
                _apply_logo(base, spec)
        _save_atomically(base, destination, metadata)
    if progress_callback:
        progress_callback(1, 1)
    return StampReport(1, () if stamped else (1,))


def render_image_text(spec: PdfOverlaySpec) -> Image.Image:
    """Unrotated text at TEXT_RASTER_SCALE times its final size, shared with the preview."""
    scale = TEXT_RASTER_SCALE
    font_size = max(1, round(spec.font_size * scale))
    if _requires_explicit_font(spec.text) and (
        spec.font_path is None or not spec.font_path.exists()
    ):
        raise FileNotFoundError("Unicode/Thai text overlay requires a bundled font")
    font = (
        ImageFont.truetype(str(spec.font_path), font_size)
        if spec.font_path and spec.font_path.exists()
        else ImageFont.load_default(size=font_size)
    )
    padding = max(12, round(spec.font_size * 0.4)) * scale
    probe = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    draw = ImageDraw.Draw(probe)
    bbox = draw.multiline_textbbox((padding, padding), spec.text, font=font)
    text_layer = Image.new(
        "RGBA",
        (max(1, bbox[2] + padding), max(1, bbox[3] + padding)),
        (0, 0, 0, 0),
    )
    draw = ImageDraw.Draw(text_layer)
    color = tuple(round(channel * 255) for channel in spec.color)
    draw.multiline_text(
        (padding, padding),
        spec.text,
        font=font,
        fill=(*color, round(255 * spec.opacity)),
    )
    return text_layer


def _apply_text(base: Image.Image, spec: PdfOverlaySpec) -> None:
    if not spec.text:
        return
    scale = TEXT_RASTER_SCALE
    text_layer = render_image_text(spec)
    if spec.rotation % 360:
        text_layer = text_layer.rotate(
            -spec.rotation,
            expand=True,
            resample=Image.Resampling.BICUBIC,
        )
    text_layer = text_layer.resize(
        (max(1, text_layer.width // scale), max(1, text_layer.height // scale)),
        Image.Resampling.LANCZOS,
    )
    base.alpha_composite(text_layer, _anchor_xy(base.size, text_layer.size, spec))


def _apply_logo(base: Image.Image, spec: PdfOverlaySpec) -> None:
    if spec.asset_path is None or not spec.asset_path.exists():
        raise FileNotFoundError(f"Logo asset not found: {spec.asset_path}")
    with Image.open(spec.asset_path) as source_logo:
        logo = open_rgba(ImageOps.exif_transpose(source_logo))
    target_width = max(1, round(base.width * spec.width_percent / 100))
    target_height = max(1, round(target_width * logo.height / logo.width))
    logo = logo.resize((target_width, target_height), Image.Resampling.LANCZOS)
    if spec.opacity < 1.0:
        alpha = logo.getchannel("A").point(lambda value: round(value * spec.opacity))
        logo.putalpha(alpha)
    if spec.rotation % 360:
        logo = logo.rotate(-spec.rotation, expand=True, resample=Image.Resampling.BICUBIC)
    base.alpha_composite(logo, _anchor_xy(base.size, logo.size, spec))


def _anchor_xy(
    base_size: tuple[int, int],
    overlay_size: tuple[int, int],
    spec: PdfOverlaySpec,
    margin: int = 24,
) -> tuple[int, int]:
    base_width, base_height = base_size
    width, height = overlay_size
    x, y = resolve_overlay_top_left(
        page_width=base_width,
        page_height=base_height,
        overlay_width=width,
        overlay_height=height,
        position=spec.position,
        position_mode=spec.position_mode,
        x_percent=spec.x_percent,
        y_percent=spec.y_percent,
        x_mm=spec.x_mm,
        y_mm=spec.y_mm,
        units_per_mm=96 / 25.4,
        anchor_mode=spec.anchor_mode,
        margin=margin,
    )
    return round(x), round(y)


def _print_metadata(source: Image.Image) -> dict[str, Any]:
    """What a printer needs to reproduce the picture: its real size and its colours."""
    metadata: dict[str, Any] = {}
    dpi = source.info.get("dpi")
    if dpi and all(value > 0 for value in dpi):
        metadata["dpi"] = (float(dpi[0]), float(dpi[1]))
    # The output is always RGB, so a gray or CMYK profile would describe it wrongly.
    if source.info.get("icc_profile") and source.mode in {"RGB", "RGBA", "P"}:
        metadata["icc_profile"] = source.info["icc_profile"]
    return metadata


def _save_atomically(
    image: Image.Image, destination: Path, metadata: dict[str, Any]
) -> None:
    options = dict(metadata)
    output = image
    if destination.suffix.lower() in {".jpg", ".jpeg"}:
        output = image.convert("RGB")
        options.update(quality=JPEG_QUALITY, subsampling=0)
    output.info.pop("icc_profile", None)  # Pillow would write it even when it no longer fits.
    with tempfile.NamedTemporaryFile(
        prefix=f".{destination.stem}-",
        suffix=f".tmp{destination.suffix}",
        dir=destination.parent,
        delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
    try:
        output.save(temporary_path, **options)
        temporary_path.replace(destination)
    finally:
        temporary_path.unlink(missing_ok=True)
