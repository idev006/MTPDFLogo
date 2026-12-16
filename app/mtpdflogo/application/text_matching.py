"""One way to read and count PDF text, shared by the page filter and Rule Groups.

PDF text often looks right on the page but is stored differently. The repairs here only
undo known encodings of the same visible text; anything uncertain belongs in
``near_matches``, where the user decides.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# Positional Thai glyphs that older Windows fonts keep in the private use area.
_PRIVATE_GLYPHS = "ฐ" "ิีึื" "่้๊๋์" "่้๊๋์" "ญ" "ัํ็" "่้๊๋์" "ฺุู"
_GLYPH_TABLE: dict[int, str | None] = {
    0xF700 + offset: character for offset, character in enumerate(_PRIVATE_GLYPHS)
}
_GLYPH_TABLE.update(
    dict.fromkeys((0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF), None)  # invisible
)

# Microsoft Print to PDF stores some Thai marks and digits as these Latin letters. They
# are real letters in other languages, so they are only read as Thai next to Thai text.
_LATIN_MARKS = dict(zip("ÉÊËÌÍ", "่้๊๋์", strict=True))
_LATIN_MARK = re.compile(r"(?<=[ก-๎])[ÉÊËÌÍ](?![A-Za-z])")
_LATIN_DIGITS = {0x0158 + digit: str(digit) for digit in range(10)}
_LATIN_DIGIT_RUN = re.compile(r"(?<![A-Za-zÀ-ɏ])[Ř-š]+(?![A-Za-zÀ-ɏ])")

_NIKHAHIT_BEFORE_TONE = re.compile(r"ํ([่-๋])(?=า)")
_TONE_BEFORE_VOWEL = re.compile(r"([่-์])([ัิ-ื็])")
_THAI_DIGITS = {ord("๐") + digit: str(digit) for digit in range(10)}


@lru_cache(maxsize=32)
def normalize_text(value: str) -> str:
    """Return comparable text; used as is for regexes, so spaces and digits are kept."""
    value = value.translate(_GLYPH_TABLE)
    if _LATIN_MARK.search(value):
        value = _LATIN_MARK.sub(lambda match: _LATIN_MARKS[match[0]], value)
        value = _LATIN_DIGIT_RUN.sub(lambda match: match[0].translate(_LATIN_DIGITS), value)
    value = unicodedata.normalize("NFKD", value)
    value = _NIKHAHIT_BEFORE_TONE.sub(r"\1ํ", value)
    return _TONE_BEFORE_VOWEL.sub(r"\2\1", value).replace("เเ", "แ")


@lru_cache(maxsize=32)
def searchable_text(value: str, case_sensitive: bool = False) -> str:
    """Return text for plain matching, which also ignores spaces and Thai digits."""
    normalized = normalize_text(value).translate(_THAI_DIGITS)
    if not case_sensitive:
        normalized = normalized.casefold()
    return "".join(normalized.split())


def display_text(searchable: str) -> str:
    """Return matched text in the usual spelling; matching it again gives the same result."""
    return unicodedata.normalize("NFC", searchable).replace("ํา", "ำ")


def count_words(
    content: str,
    words: tuple[str, ...],
    *,
    stop_after: int | None = None,
) -> int:
    """Count places where any word occurs in searchable text, never one place twice."""
    words = tuple(word for word in words if word)
    if not words:
        return 0
    if len(words) == 1 and stop_after is None:
        return content.count(words[0])
    count = 0
    for _match in any_word_pattern(words).finditer(content):
        count += 1
        if stop_after is not None and count > stop_after:
            break
    return count


@lru_cache(maxsize=64)
def any_word_pattern(words: tuple[str, ...]) -> re.Pattern[str]:
    # Longest first: an accepted word may be the beginning of the correct one.
    return re.compile("|".join(map(re.escape, sorted(set(words), key=len, reverse=True))))
