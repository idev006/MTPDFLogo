import json

import pytest
from mtpdflogo.application.rule_assistant import AssistantError
from mtpdflogo.application.word_judge import judge_request, parse_judgements


def _item(number: object, verdict: object, reason: object = "") -> dict:
    return {"number": number, "verdict": verdict, "reason": reason}


def test_request_holds_only_the_keyword_and_numbered_words() -> None:
    assert json.loads(judge_request("อนุมัติ", ["อนุมัต"])) == {
        "keyword": "อนุมัติ",
        "words": [{"number": 1, "word": "อนุมัต"}],
    }


def test_bad_items_never_become_a_recommendation() -> None:
    answer = {
        "words": [
            _item(1, "same", "สระ\nหาย " + "x" * 500),
            _item(2, "same"),
            _item(2, "different"),
            _item(3, "yes"),
            _item(True, "different"),
            _item(99, "same"),
            _item(4, ["same"]),
            "junk",
        ]
    }
    result = parse_judgements(answer, ["a", "b", "c", "d"])
    assert [result[word].verdict for word in "abcd"] == ["same", "unsure", "unsure", "unsure"]
    assert result["a"].text.startswith("น่าจะคำเดียวกัน: สระ หาย x")
    assert len(result["a"].reason) == 120


@pytest.mark.parametrize("words", ["same", [], ["junk"]])
def test_unusable_or_empty_answer_is_an_error(words: object) -> None:
    with pytest.raises(AssistantError):
        parse_judgements({"words": words}, ["a"])
