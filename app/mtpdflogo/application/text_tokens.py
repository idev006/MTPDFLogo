"""Automatic values inside overlay text, such as {วันที่} or {หน้า}."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from mtpdflogo.domain.models import OverlayType

THAI_MONTHS = (
    "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
    "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
)
# What the insert button offers, in order.
TOKENS = (
    "{วันที่}", "{วันที่สั้น}", "{เวลา}", "{ชื่อไฟล์}", "{หน้า}", "{จำนวนหน้า}",
    "{เลขรัน}", "{เลขรัน:0001}",
)
_TOKEN = re.compile(r"\{(วันที่|วันที่สั้น|เวลา|ชื่อไฟล์|หน้า|จำนวนหน้า|เลขรัน)(?::([0-9]{1,9}))?\}")


@dataclass(frozen=True, slots=True)
class TextTokens:
    """The values of one file; anything in braces that is not a token stays as typed."""

    file_name: str
    number: int
    when: datetime

    def fill(self, text: str, page: int, page_count: int) -> str:
        when = self.when

        def value(match: re.Match[str]) -> str:
            name, first = match.groups()
            if name == "เลขรัน":
                # {เลขรัน:0051} counts from 51 and keeps four digits.
                start, width = (int(first), len(first)) if first else (1, 1)
                return f"{start + self.number - 1:0{width}d}"
            if first is not None:
                return match.group()
            return {
                "วันที่": f"{when.day} {THAI_MONTHS[when.month - 1]} {when.year + 543}",
                "วันที่สั้น": f"{when:%d/%m}/{when.year + 543}",
                "เวลา": f"{when:%H:%M}",
                "ชื่อไฟล์": self.file_name,
                "หน้า": str(page),
                "จำนวนหน้า": str(page_count),
            }[name]

        return _TOKEN.sub(value, text)

    def fill_specs(self, specs: Iterable[Any], page: int, page_count: int) -> list[Any]:
        return [
            replace(spec, text=self.fill(spec.text, page, page_count))
            if spec.overlay_type is OverlayType.TEXT and "{" in spec.text
            else spec
            for spec in specs
        ]


def tokens_for_jobs(
    jobs: Iterable[tuple[Path, Path]],
    numbers: Mapping[Path, int] | None = None,
    when: datetime | None = None,
) -> dict[Path, TextTokens]:
    """Values of every file in a run; without numbers the files count from one."""
    when = when or datetime.now()
    return {
        source: TextTokens(source.stem, (numbers or {}).get(source, position), when)
        for position, (source, _destination) in enumerate(jobs, 1)
    }


def uses_running_number(specs: Iterable[Any], rule_groups: Iterable[Any] | None) -> bool:
    """True when a file's output depends on its place in the queue."""
    if rule_groups is not None:
        specs = [
            overlay for group in rule_groups for branch in group.branches
            for overlay in branch.overlays
        ]
    return any(
        match.group(1) == "เลขรัน"
        for spec in specs
        if spec.overlay_type is OverlayType.TEXT
        for match in _TOKEN.finditer(spec.text)
    )
