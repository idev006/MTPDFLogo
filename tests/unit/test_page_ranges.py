from __future__ import annotations

import pytest
from mtpdflogo.application.page_ranges import page_in_ranges, parse_page_ranges


def test_parse_page_ranges_supports_single_closed_and_open_ranges() -> None:
    ranges = parse_page_ranges("1-3, 5, 10-")

    assert page_in_ranges(1, ranges)
    assert page_in_ranges(3, ranges)
    assert not page_in_ranges(4, ranges)
    assert page_in_ranges(5, ranges)
    assert not page_in_ranges(9, ranges)
    assert page_in_ranges(99, ranges)


def test_parse_page_ranges_empty_means_all_pages() -> None:
    assert parse_page_ranges("") == ()
    assert page_in_ranges(500, ())


@pytest.mark.parametrize("expression", [
        "0", "3-1", "1,,2", "x", "-3", "!", "last-2-last-4", "last+1", "1-2-3", "!!1",
    ])
def test_parse_page_ranges_rejects_invalid_user_input(expression: str) -> None:
    with pytest.raises(ValueError):
        parse_page_ranges(expression)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("last", [5]),
        ("สุดท้าย", [5]),
        ("last-1", [4]),
        ("last-1-last", [4, 5]),
        ("last-", [5]),
        ("1,last", [1, 5]),
        ("4-last", [4, 5]),
        ("2-last-1", [2, 3, 4]),
        ("!last", [1, 2, 3, 4]),
        ("!1,!last", [2, 3, 4]),
        ("1-4,!2", [1, 3, 4]),
        ("2–3", [2, 3]),
        ("last-9", []),
        ("last-9-last", [1, 2, 3, 4, 5]),
    ],
)
def test_page_ranges_from_the_end_and_exclusions(expression: str, expected: list[int]) -> None:
    ranges = parse_page_ranges(expression)
    assert [page for page in range(1, 6) if page_in_ranges(page, ranges, 5)] == expected


def test_last_page_rule_never_guesses_without_a_page_count() -> None:
    with pytest.raises(ValueError):
        page_in_ranges(1, parse_page_ranges("last"))
