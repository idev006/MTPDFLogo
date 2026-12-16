import pytest
from mtpdflogo.application.rule_assistant import (
    AssistantError,
    describe_page_ranges,
    describe_proposal,
    matched_pages,
    parse_proposal,
    understand_locally,
)


def condition(keyword: str = "อนุมัติ", **changes: object) -> dict:
    return {
        "keyword": keyword,
        "use_regex": False,
        "negate": False,
        "scope": "page",
        "min_occurrences": 1,
        "max_occurrences": None,
    } | changes


def answer(*branches: list[dict], **changes: object) -> dict:
    return {
        "understood": True,
        "question": "",
        "page_ranges": "",
        "has_else": False,
        "branches": [
            {"name": f"ข้อ {index}", "logic": "all", "conditions": items}
            for index, items in enumerate(branches, 1)
        ],
    } | changes


def test_page_position_needs_no_rule_group() -> None:
    proposal = parse_proposal(answer(page_ranges="!last"))
    assert proposal.pages_only and proposal.fits_page_filter
    assert describe_proposal(proposal)[0] == "พิจารณา: ทุกหน้า ยกเว้นหน้าสุดท้าย"
    assert list(matched_pages(proposal, ["a", "b", "c"]).values()) == [[1, 2]]


def test_combined_conditions_are_described_and_evaluated_like_export() -> None:
    proposal = parse_proposal(
        answer([condition(), condition("ยกเลิก", negate=True)], has_else=True, page_ranges="2-")
    )
    assert not proposal.fits_page_filter
    assert "พบ “อนุมัติ” ในหน้า และ ไม่พบ “ยกเลิก” ในหน้า" in describe_proposal(proposal)[1]
    pages = matched_pages(proposal, ["อนุมัติ", "อนุมัติ", "อนุมัติ ยกเลิก", ""])
    assert pages == {"branch-1": [2], "else": [3, 4]}


@pytest.mark.parametrize(
    ("changes", "simple"),
    [
        ({}, True),
        ({"min_occurrences": 2, "max_occurrences": 5}, True),
        ({"negate": True}, False),
        ({"scope": "document"}, False),
        ({"min_occurrences": 0, "max_occurrences": 0}, False),
        ({"max_occurrences": 500}, False),
    ],
)
def test_simple_filter_is_used_only_when_it_means_the_same(changes: dict, simple: bool) -> None:
    assert parse_proposal(answer([condition(**changes)])).fits_page_filter is simple


@pytest.mark.parametrize(
    "bad",
    [
        {},
        answer(understood=False, question="หน้าไหนครับ"),
        answer(page_ranges="หน้าคู่"),
        answer([condition("")]),
        answer([condition(min_occurrences=3, max_occurrences=1)]),
        answer([condition(min_occurrences=-1)]),
        answer([condition(scope="file")]),
        answer([condition("(", use_regex=True)]),
        answer([condition(r"((\w+)\s?)+:", use_regex=True)]),
        answer([]),
        answer(*[[condition()]] * 11),
        answer() | {"branches": "x"},
        answer() | {"branches": ["x"]},
    ],
)
def test_unusable_answers_are_rejected(bad: dict) -> None:
    with pytest.raises(AssistantError):
        parse_proposal(bad)


def test_question_from_the_model_reaches_the_user() -> None:
    with pytest.raises(AssistantError, match="หน้าไหนครับ"):
        parse_proposal(answer(understood=False, question="หน้าไหนครับ"))


@pytest.mark.parametrize(
    ("expression", "text"),
    [
        ("", "ทุกหน้า"),
        ("1-3,last", "หน้า 1 ถึงหน้า 3, หน้าสุดท้าย"),
        ("10-", "ตั้งแต่หน้า 10 เป็นต้นไป"),
        ("last-1", "หน้าที่ 2 จากท้าย"),
        ("2-last,!5", "หน้า 2 ถึงหน้าสุดท้าย ยกเว้นหน้า 5"),
    ],
)
def test_page_ranges_in_words(expression: str, text: str) -> None:
    assert describe_page_ranges(expression) == text


@pytest.mark.parametrize(
    ("sentence", "ranges", "condition"),
    [
        ("ประทับทุกหน้า", "", None),
        ("ทุกหน้า ยกเว้นหน้าแรกและหน้าสุดท้ายครับ", "!1,!last", None),
        ("เฉพาะหน้าสุดท้าย", "last", None),
        ("หน้า 3 ถึง 5", "3-5", None),
        ("หน้า 2 และหน้า 4", "2,4", None),
        ('เฉพาะหน้าที่มีคำว่า "อนุมัติ"', "", ("อนุมัติ", 1, None)),
        ('หน้าที่มีข้อความ "สมประสงค์" จำนวน 5 ครั้ง', "", ("สมประสงค์", 5, 5)),
        ("หน้าที่มีคำว่า “ใบ เสร็จ” อย่างน้อย 2 ครั้ง", "", ("ใบ เสร็จ", 2, None)),
        ('หน้าที่มีคำว่า "A" 3 ครั้งขึ้นไป', "", ("A", 3, None)),
    ],
)
def test_simple_sentences_need_no_ai(sentence: str, ranges: str, condition) -> None:
    proposal = understand_locally(sentence)
    assert proposal.page_ranges == ranges
    found = [
        (item.keyword, item.min_occurrences, item.max_occurrences)
        for branch in proposal.branches
        for item in branch.conditions
    ]
    assert found == ([condition] if condition else [])


@pytest.mark.parametrize(
    "sentence",
    [
        "",
        "หน้าสำคัญ",
        "หน้าที่มีคำว่า อนุมัติ",
        'หน้าที่ไม่มีคำว่า "ยกเลิก"',
        'หน้าที่มีคำว่า "A" แต่ไม่มี "B"',
        'หน้าที่มีคำว่า "A" ไม่เกิน 3 ครั้ง',
        'หน้าแรกที่มีคำว่า "A"',
        "ทุกหน้า ยกเว้นหน้าที่ว่าง",
        "หน้า 5 ถึง 3",
        "หน้า 0",
        "ประทับมุมขวาทุกหน้า",
    ],
)
def test_unclear_sentences_are_left_to_ai(sentence: str) -> None:
    assert understand_locally(sentence) is None
