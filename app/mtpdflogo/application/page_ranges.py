"""Page range parsing shared by search preview and PDF export."""

from __future__ import annotations

import re
from dataclasses import dataclass

LAST_PAGE = "last"
_LAST_PAGE_ALIASES = ("หน้าสุดท้าย", "สุดท้าย")
_PAGE = r"last(?:-\d+)?|\d+"
_PART_PATTERN = re.compile(rf"(?P<start>{_PAGE})(?P<open>-(?P<end>{_PAGE})?)?")


@dataclass(frozen=True, slots=True)
class PageRange:
    """One inclusive range; a ``*_from_last`` bound counts back from the last page."""

    start: int
    end: int | None = None
    start_from_last: bool = False
    end_from_last: bool = False
    exclude: bool = False

    @property
    def needs_page_count(self) -> bool:
        return self.start_from_last or self.end_from_last

    def contains(self, page_number: int, page_count: int | None = None) -> bool:
        if self.needs_page_count and page_count is None:
            raise ValueError("page_count is required for ranges that use the last page")
        start = page_count - self.start if self.start_from_last else self.start
        if page_number < start:
            return False
        if self.end is None:
            return True
        return page_number <= (page_count - self.end if self.end_from_last else self.end)


def parse_page_ranges(expression: str) -> tuple[PageRange, ...]:
    """Parse user-facing ranges into validated ranges.

    Supports ``1-3,5,10-``, the last page (``last``, ``last-1``, ``last-2-last``)
    and exclusions (``!1``, ``!last``). Only exclusions means every other page.
    """
    expression = expression.strip()
    if not expression:
        return ()
    return tuple(_parse_part(part.strip()) for part in expression.split(","))


def page_in_ranges(
    page_number: int,
    ranges: tuple[PageRange, ...],
    page_count: int | None = None,
) -> bool:
    included = [item for item in ranges if not item.exclude]
    if included and not any(item.contains(page_number, page_count) for item in included):
        return False
    return not any(item.contains(page_number, page_count) for item in ranges if item.exclude)


def _parse_part(part: str) -> PageRange:
    if not part:
        raise ValueError("ช่วงหน้ามีค่าว่าง")
    text = part.casefold().replace("–", "-")
    for alias in _LAST_PAGE_ALIASES:
        text = text.replace(alias, LAST_PAGE)
    text = "".join(text.split())
    exclude = text.startswith("!")
    match = _PART_PATTERN.fullmatch(text.removeprefix("!"))
    if match is None:
        raise ValueError(f"เลขหน้าไม่ถูกต้อง: {part}")
    start, start_from_last = _parse_page(match["start"])
    if match["open"] is None:
        end, end_from_last = start, start_from_last
    elif match["end"] is None:
        end, end_from_last = None, False
    else:
        end, end_from_last = _parse_page(match["end"])
        # Bounds counted from opposite ends can only be compared per document.
        if start_from_last == end_from_last and (
            end > start if start_from_last else end < start
        ):
            raise ValueError(f"ช่วงหน้าไม่ถูกต้อง: {part}")
    return PageRange(start, end, start_from_last, end_from_last, exclude)


def _parse_page(value: str) -> tuple[int, bool]:
    if value.startswith(LAST_PAGE):
        return int(value.removeprefix(LAST_PAGE).removeprefix("-") or 0), True
    page = int(value)
    if page < 1:
        raise ValueError("เลขหน้าต้องเริ่มที่ 1")
    return page, False
