"""Find words that almost match a keyword so the user can decide which ones count."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from mtpdflogo.application.text_matching import (
    any_word_pattern,
    count_words,
    display_text,
    searchable_text,
)

MIN_KEYWORD_LENGTH = 4
MAX_WORDS = 50
_MAX_LOCATIONS = 20
_CONTEXT = 14
_MASK = "\0"
_SHIFT = 1 << 20


@dataclass(slots=True)
class NearWord:
    """One distinct spelling found in the scanned pages."""

    word: str
    distance: int
    count: int = 0
    context: str = ""
    locations: list[tuple[str, int]] = field(default_factory=list)


def allowed_errors(keyword: str) -> int:
    """Short words turn into other real words too easily, so they get fewer errors."""
    length = len(searchable_text(keyword))
    if length < MIN_KEYWORD_LENGTH:
        return 0
    return 1 if length < 7 else 2


class NearMatchScan:
    """Collect near matches page by page, then say what accepting them would change."""

    def __init__(
        self,
        keyword: str,
        matches_count: Callable[[int], bool],
        *,
        accepted: tuple[str, ...] = (),
    ) -> None:
        self._keyword = searchable_text(keyword)
        self._errors = allowed_errors(keyword)
        self._matches_count = matches_count
        spellings = (display_text(searchable_text(word)) for word in accepted)
        self.accepted = tuple(word for word in dict.fromkeys(spellings) if word)
        self._words = {word: NearWord(word, 0) for word in self.accepted}
        self._affected: list[str] = []
        self._unaffected_matches = 0
        self.page_count = 0

    def add_page(self, source: str, page_number: int, text: str) -> None:
        content = searchable_text(text)
        self.page_count += 1
        found = find_near_words(content, self._keyword, self._errors)
        for start, end, distance in found:
            word = display_text(content[start:end])
            entry = self._words.setdefault(word, NearWord(word, distance))
            entry.distance = distance
            entry.count += 1
            if not entry.context:
                before = display_text(content[max(0, start - _CONTEXT) : start])
                after = display_text(content[end : end + _CONTEXT])
                entry.context = f"…{before}[{word}]{after}…"
            location = (source, page_number)
            if location not in entry.locations and len(entry.locations) < _MAX_LOCATIONS:
                entry.locations.append(location)
        if found:
            self._affected.append(content)
        else:
            self._unaffected_matches += self._matches_count(
                count_words(content, (self._keyword,))
            )

    @property
    def words(self) -> list[NearWord]:
        """Accepted words first, then the closest and most frequent ones."""
        ordered = sorted(
            self._words.values(),
            key=lambda item: (item.word not in self.accepted, item.distance, -item.count),
        )
        return ordered[: max(MAX_WORDS, len(self.accepted))]

    def matched_pages(self, accepted: tuple[str, ...] = ()) -> int:
        """Count pages meeting the condition if these words also counted."""
        words = (self._keyword, *(searchable_text(word) for word in accepted))
        return self._unaffected_matches + sum(
            self._matches_count(count_words(content, words)) for content in self._affected
        )


def find_near_words(content: str, keyword: str, errors: int) -> list[tuple[int, int, int]]:
    """Return ``(start, end, distance)`` for close, non-exact spellings in searchable text."""
    if not errors or not keyword:
        return []
    masked = any_word_pattern((keyword,)).sub(_MASK * len(keyword), content)
    results: list[tuple[int, int, int]] = []
    # A different ending means the last character was lost or changed. Thai marks are
    # usually lost, others usually changed, so the changed one stays in the word.
    keep_last = not _is_thai_mark(keyword[-1])
    for low, high in _windows(masked, keyword, errors):
        for start, end, distance in _search_window(masked, low, high, keyword, errors):
            if results and start < results[-1][1]:
                last_start, _last_end, last_distance = results[-1]
                if distance < last_distance or (
                    keep_last
                    and (start, distance) == (last_start, last_distance)
                    and end - start <= len(keyword)
                ):
                    results[-1] = (start, end, distance)
            else:
                results.append((start, end, distance))
    digits = _digits(keyword)
    extended = []
    for start, end, distance in results:
        # Do not cut a syllable: "สมประสงค้" must not be reported as "สมประสงค".
        while end < len(masked) and _is_thai_mark(masked[end]):
            end += 1
        word = masked[start:end]
        # A different number is another value, not a misspelling.
        if _MASK not in word and _digits(word) == digits and not _is_thai_mark(word[0]):
            extended.append((start, end, distance))
    return extended


def _windows(content: str, keyword: str, errors: int) -> list[tuple[int, int]]:
    """Keep only text around an intact piece of the keyword.

    With ``errors`` edits, at least one of ``errors + 1`` pieces is untouched, so nothing
    within the limit is missed while most of the page is skipped.
    """
    size = len(keyword)
    cuts = [size * index // (errors + 1) for index in range(errors + 2)]
    windows: list[tuple[int, int]] = []
    for offset, stop in zip(cuts, cuts[1:], strict=False):
        piece = keyword[offset:stop]
        position = content.find(piece)
        while position >= 0:
            start = position - offset - errors
            windows.append((max(0, start), min(len(content), start + size + 2 * errors)))
            position = content.find(piece, position + 1)
    merged: list[tuple[int, int]] = []
    for low, high in sorted(windows):
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(high, merged[-1][1]))
        else:
            merged.append((low, high))
    return merged


def _search_window(
    content: str, low: int, high: int, keyword: str, errors: int
) -> list[tuple[int, int, int]]:
    """Approximate substring search; each cell packs (distance, latest start)."""
    previous = [index * _SHIFT - low for index in range(len(keyword) + 1)]
    results = []
    for position in range(low, high):
        character = content[position]
        current = [-(position + 1)]
        for index, expected in enumerate(keyword, 1):
            current.append(
                min(
                    previous[index - 1] + (character != expected) * _SHIFT,
                    previous[index] + _SHIFT,
                    current[index - 1] + _SHIFT,
                )
            )
        previous = current
        distance = -(-current[-1] // _SHIFT)
        start = distance * _SHIFT - current[-1]
        if distance <= errors and start <= position:
            results.append((start, position + 1, distance))
    return results


def _digits(value: str) -> str:
    return "".join(character for character in value if character.isdigit())


def _is_thai_mark(character: str) -> bool:
    return character == "ั" or "ิ" <= character <= "ฺ" or "็" <= character <= "๎"
