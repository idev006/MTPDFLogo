import random

import pytest
from mtpdflogo.application.export_policy import settings_fingerprint
from mtpdflogo.application.near_matches import (
    NearMatchScan,
    allowed_errors,
    find_near_words,
)
from mtpdflogo.application.rule_pipeline import count_occurrences
from mtpdflogo.application.text_matching import (
    count_words,
    display_text,
    normalize_text,
    searchable_text,
)
from mtpdflogo.config.overlay_preset import load_page_filter_options, save_overlay_preset
from mtpdflogo.config.rule_preset import load_rule_preset, save_rule_preset
from mtpdflogo.infrastructure.pdf.overlay_service import PageTextRule

NAME = "สมประสงค์"


@pytest.mark.parametrize(
    ("stored", "typed"),
    [
        ("สมประสงคÍ", NAME),
        ("สมประสงค\uf70e", NAME),
        ("สม\u200bประ\nสงค์", NAME),
        ("ดอกเบีÊย", "ดอกเบี้ย"),
        ("งวดทีÉ Ś", "งวดที่ 2"),
        ("นํ้า", "น้ำ"),
        ("ก่ี", "กี่"),
        ("เเบบ", "แบบ"),
        ("พ.ศ. ๒๕๖๙", "พ.ศ. 2569"),
    ],
)
def test_same_visible_text_is_counted_by_both_filters(stored: str, typed: str) -> None:
    assert PageTextRule(typed).count_occurrences(stored) == 1
    assert count_occurrences(stored, typed) == 1


@pytest.mark.parametrize("text", ["École Étude", "Dvořák Škoda š", "Şişli Ş 5", "ร้าน École"])
def test_other_languages_are_not_read_as_thai(text: str) -> None:
    assert "้" not in normalize_text(text.replace("ร้าน", "ราน"))
    assert not any(character.isdigit() for character in normalize_text(text).replace("5", ""))
    assert count_occurrences(text, text) == 1


def test_regex_reads_repaired_text_but_keeps_spaces() -> None:
    assert PageTextRule(r"งวดที่\s+\d+", use_regex=True).count_occurrences("งวดทีÉ ŚŜ") == 1


def test_accepted_words_count_each_place_once() -> None:
    text = "สมประสงค์ สมประสงค สมปราสงค์ ประสงค์"
    accepted = ("สมประสงค", "สมปราสงค์")
    assert PageTextRule(NAME).count_occurrences(text) == 1
    assert PageTextRule(NAME, accepted_words=accepted).count_occurrences(text) == 3
    assert count_occurrences(text, NAME, accepted_words=accepted) == 3
    assert PageTextRule(NAME, 5, accepted_words=accepted).matches(text) is False
    assert count_words("aaaa", ("a",), stop_after=2) == 3


def _near(text: str, keyword: str = NAME) -> list[str]:
    content = searchable_text(text)
    found = find_near_words(content, searchable_text(keyword), allowed_errors(keyword))
    return [display_text(content[start:end]) for start, end, _distance in found]


def test_near_words_are_found_without_cutting_syllables() -> None:
    assert _near("นาย สมปราสงค์ มา และ สมประสงค้ครับ") == ["สมปราสงค์", "สมประสงค้"]
    assert _near("สมประสงค์ สมประสาท อื่นๆ") == []
    assert _near("ยอด 10,500 บาท", "10,000") == []
    assert _near("ยอด 10000 บาท", "10,000") == ["10000"]
    assert allowed_errors("รวม") == 0 and _near("รวย", "รวม") == []


def test_near_search_misses_nothing_within_the_limit() -> None:
    def distance_at_most(text: str, keyword: str, errors: int) -> bool:
        previous = list(range(len(keyword) + 1))
        for character in text:
            current = [0]
            for index, expected in enumerate(keyword, 1):
                current.append(
                    min(
                        previous[index - 1] + (character != expected),
                        previous[index] + 1,
                        current[-1] + 1,
                    )
                )
            previous = current
            if previous[-1] <= errors:
                return True
        return False

    generator = random.Random(7)
    for _ in range(1500):
        keyword = "".join(generator.choices("abc", k=generator.randint(4, 9)))
        text = "".join(generator.choices("abcd", k=16))
        if keyword not in text:
            errors = allowed_errors(keyword)
            found = find_near_words(text, keyword, errors)
            assert bool(found) is distance_at_most(text, keyword, errors), (text, keyword)


def test_scan_shows_what_accepting_a_word_changes() -> None:
    scan = NearMatchScan(NAME, lambda count: count == 5, accepted=("คำเก่า",))
    scan.add_page("a.pdf", 1, f"{NAME} " * 5)
    scan.add_page("a.pdf", 2, f"{NAME} " * 4 + "สมปราสงค์")
    scan.add_page("a.pdf", 3, f"{NAME} " * 4)
    old, near = scan.words
    assert (old.word, old.count) == ("คำเก่า", 0)
    assert (near.word, near.count, near.locations) == ("สมปราสงค์", 1, [("a.pdf", 2)])
    assert "[สมปราสงค์]" in near.context
    assert scan.matched_pages() == 1
    assert scan.matched_pages(("สมปราสงค์",)) == 2


def test_accepted_words_are_saved_and_change_the_fingerprint(tmp_path) -> None:
    plain, words = tmp_path / "plain.toml", tmp_path / "words.toml"
    save_overlay_preset(plain, [], {"enabled": True, "keyword": NAME})
    save_overlay_preset(
        words, [], {"enabled": True, "keyword": NAME, "accepted_words": ('สม"ปรา',)}
    )
    assert "accepted_words" not in plain.read_text(encoding="utf-8")
    assert "accepted_words" not in load_page_filter_options(plain)
    assert load_page_filter_options(words)["accepted_words"] == ['สม"ปรา']

    condition = {"id": "c", "keyword": NAME, "accepted_words": ["สมปราสงค์"]}
    group = {"id": "g", "branches": [{"id": "b", "conditions": [condition]}]}
    save_rule_preset(words, [group])
    loaded = load_rule_preset(words)[0]["branches"][0]["conditions"][0]
    assert loaded["accepted_words"] == ["สมปราสงค์"]

    assert settings_fingerprint([], PageTextRule(NAME)) != settings_fingerprint(
        [], PageTextRule(NAME, accepted_words=("สมปราสงค์",))
    )
