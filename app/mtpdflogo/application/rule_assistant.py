"""Turn an AI answer into page conditions the user can check before applying.

The model only proposes. Its answer is validated here, described from the parsed
data (never from the model's own words) and then runs through the normal rules.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

from mtpdflogo.application.page_ranges import parse_page_ranges
from mtpdflogo.application.rule_pipeline import blocking_rule_issues, evaluate_rule_group
from mtpdflogo.domain.rules import (
    ConditionLogic,
    RuleBranch,
    RuleCondition,
    RuleGroup,
    RuleScope,
)

MAX_REQUEST_CHARACTERS = 1000
_MAX_ITEMS = 10
_MAX_COUNT = 1_000_000
# Stricter than the editor's guard: nobody has reviewed a generated pattern yet.
_REPEATED_GROUP = re.compile(r"\)\s*[+*{]")

SCHEMA_NAME = "page_conditions"
_CONDITION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "keyword", "use_regex", "negate", "scope", "min_occurrences", "max_occurrences",
    ],
    "properties": {
        "keyword": {"type": "string"},
        "use_regex": {"type": "boolean"},
        "negate": {"type": "boolean"},
        "scope": {"type": "string", "enum": ["page", "document"]},
        "min_occurrences": {"type": "integer"},
        "max_occurrences": {"type": ["integer", "null"]},
    },
}
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["understood", "question", "page_ranges", "branches", "has_else"],
    "properties": {
        "understood": {"type": "boolean"},
        "question": {"type": "string"},
        "page_ranges": {"type": "string"},
        "branches": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "logic", "conditions"],
                "properties": {
                    "name": {"type": "string"},
                    "logic": {"type": "string", "enum": ["all", "any"]},
                    "conditions": {"type": "array", "items": _CONDITION_SCHEMA},
                },
            },
        },
        "has_else": {"type": "boolean"},
    },
}

SYSTEM_PROMPT = """\
You convert a user's sentence (usually Thai) into settings that decide which pages of a
document get stamped with text or logos. You never see the document. Answer only with JSON
matching the schema.

page_ranges: which page numbers are considered. "" means every page. Comma-separated parts:
"3", "1-3", "10-" (to the end), "last", "last-1" (second to last), "last-2-last" (last three),
and "!" to exclude: "!1", "!last". Use this for anything about page position.

branches: checked in order, the first match wins, and each branch can stamp something
different. Leave it empty when the sentence is only about page position. Normally use one
branch. Use several only when the sentence wants different stamps for different pages.
- name: a short label in the user's language.
- logic: "all" = every condition must hold, "any" = at least one.
- conditions: count how often keyword appears in scope ("page" = this page, "document" = the
  whole file). The condition holds when min_occurrences <= count <= max_occurrences; null
  max_occurrences means no upper limit. "Contains X" is min 1, max null.
- negate: true inverts that result. "Does not contain X" is negate true, min 1, max null.
- keyword: copy the user's words exactly. Plain matching ignores case and spaces.
- use_regex: false unless the sentence asks for a pattern such as a date or a number format.
  Never repeat a group, for example "(ab)+".

has_else: true only when the sentence asks for a different stamp on the remaining pages.

understood: false when the sentence does not say which pages to stamp, or needs something these
settings cannot do (position on the page, colour, dates, comparing amounts, reading images).
Then put one short question or explanation in "question", in the user's language, and leave the
rest empty. Otherwise "question" is "".
"""


class AssistantError(ValueError):
    """The proposal cannot be used; the text explains why to the user."""


@dataclass(frozen=True, slots=True)
class RuleProposal:
    """Validated conditions without any layers."""

    page_ranges: str
    branches: tuple[RuleBranch, ...] = ()

    @property
    def pages_only(self) -> bool:
        return not self.branches

    @property
    def fits_page_filter(self) -> bool:
        """Whether the simple page filter gives the same result as a Rule Group."""
        if self.pages_only:
            return True
        if len(self.branches) != 1 or len(self.branches[0].conditions) != 1:
            return False
        condition = self.branches[0].conditions[0]
        maximum = condition.max_occurrences
        return (
            not condition.negate
            and condition.scope is RuleScope.PAGE
            and condition.min_occurrences <= 100
            and (maximum is None or 1 <= maximum <= 100)
        )


def parse_proposal(answer: dict[str, Any]) -> RuleProposal:
    """Validate a model answer; nothing in it is trusted."""
    if answer.get("understood") is not True:
        question = str(answer.get("question") or "").strip()
        raise AssistantError(question[:500] or "AI ไม่เข้าใจคำสั่งนี้ ลองบอกให้ละเอียดขึ้น")
    page_ranges = str(answer.get("page_ranges") or "").strip()
    try:
        parse_page_ranges(page_ranges)
    except ValueError as error:
        raise AssistantError(f"AI เสนอช่วงหน้าที่ใช้ไม่ได้: {error}") from error
    raw_branches = answer.get("branches")
    if not isinstance(raw_branches, list) or len(raw_branches) > _MAX_ITEMS:
        raise AssistantError("AI เสนอเงื่อนไขในรูปแบบที่ใช้ไม่ได้ ลองใหม่อีกครั้ง")
    try:
        branches = [_branch(raw, index) for index, raw in enumerate(raw_branches, 1)]
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise AssistantError("AI เสนอเงื่อนไขในรูปแบบที่ใช้ไม่ได้ ลองใหม่อีกครั้ง") from error
    if branches and answer.get("has_else") is True:
        branches.append(RuleBranch("else", "หน้าอื่น ๆ", is_else=True))
    proposal = RuleProposal(page_ranges, tuple(branches))
    for branch in proposal.branches:
        for condition in branch.conditions:
            if condition.use_regex and _REPEATED_GROUP.search(condition.keyword):
                raise AssistantError("AI เสนอ Regex ที่อาจทำให้โปรแกรมค้าง ลองอธิบายใหม่")
    issues = blocking_rule_issues([proposal_group(proposal)])
    if issues:
        raise AssistantError(f"AI เสนอเงื่อนไขที่ใช้ไม่ได้: {issues[0]}")
    return proposal


_STAMP = r"(?:ช่วย)?(?:ประทับ|ใส่)?(?:เฉพาะ|แค่|ที่)?"
_PAGE = r"หน้า(?:แรก|สุดท้าย|ที่\d+|\d+)"
_POLITE = re.compile(r"(?:เท่านั้น|ครับ|ค่ะ|คะ|นะ)+$")
_ALL_PAGES = re.compile(rf"{_STAMP}ทุกหน้า(?:(?:ยกเว้น|เว้น)({_PAGE}(?:(?:และ|กับ|,){_PAGE})*))?")
_ONE_PLACE = re.compile(rf"{_STAMP}({_PAGE}(?:(?:และ|กับ|,){_PAGE})*)")
_PAGE_SPAN = re.compile(rf"{_STAMP}หน้า(?:ที่)?(\d+)(?:-|–|ถึง)(?:หน้า)?(?:ที่)?(\d+)")
_QUOTED = re.compile(r"""["“”']([^"“”']+)["“”']""")
_CONTAINS = re.compile(
    rf"{_STAMP}(?:ทุก)?หน้าที่(?:มี|พบ)(?:คำว่า|ข้อความ|คำ)?(?:ว่า)?\0"
    r"(?:จำนวน)?(?:(อย่างน้อย)?(\d+)ครั้ง(พอดี|ขึ้นไป)?)?"
)


def understand_locally(text: str) -> RuleProposal | None:
    """Read a few plain sentences without AI; None means "not sure", never a guess.

    The keyword must be in quotes, because Thai has no spaces to show where it ends.
    """
    quoted = _QUOTED.findall(text)
    plain = re.sub(r"\s+", "", _QUOTED.sub("\0", text))
    plain = _POLITE.sub("", plain)
    answer: dict[str, Any] = {"understood": True, "page_ranges": "", "branches": []}
    if not quoted:
        if match := _ALL_PAGES.fullmatch(plain):
            answer["page_ranges"] = _page_list(match[1] or "", "!")
        elif match := _PAGE_SPAN.fullmatch(plain):
            answer["page_ranges"] = f"{int(match[1])}-{int(match[2])}"
        elif match := _ONE_PLACE.fullmatch(plain):
            answer["page_ranges"] = _page_list(match[1], "")
        else:
            return None
    elif len(quoted) == 1 and (match := _CONTAINS.fullmatch(plain)):
        at_least, number, ending = match.groups()
        if at_least and ending == "พอดี":
            return None
        count = int(number) if number else 1
        exact = number and not at_least and ending != "ขึ้นไป"
        condition = {
            "keyword": quoted[0],
            "use_regex": False,
            "negate": False,
            "scope": "page",
            "min_occurrences": count,
            "max_occurrences": count if exact else None,
        }
        answer["branches"] = [{"logic": "all", "conditions": [condition]}]
    else:
        return None
    try:
        return parse_proposal(answer)
    except AssistantError:
        return None


def _page_list(text: str, prefix: str) -> str:
    pages = []
    for page in re.findall(_PAGE, text):
        number = re.search(r"\d+", page)
        pages.append(str(int(number[0])) if number else "1" if page == "หน้าแรก" else "last")
    return ",".join(prefix + page for page in pages)


def _branch(raw: dict[str, Any], index: int) -> RuleBranch:
    conditions = raw["conditions"]
    if not isinstance(conditions, list) or not 1 <= len(conditions) <= _MAX_ITEMS:
        raise ValueError("conditions")
    return RuleBranch(
        id=f"branch-{index}",
        name=str(raw.get("name") or "").strip()[:60] or f"เงื่อนไข {index}",
        conditions=tuple(
            _condition(item, f"condition-{index}-{position}")
            for position, item in enumerate(conditions, 1)
        ),
        condition_logic=ConditionLogic(raw["logic"]),
    )


def _condition(raw: dict[str, Any], condition_id: str) -> RuleCondition:
    maximum = raw["max_occurrences"]
    return RuleCondition(
        id=condition_id,
        name=str(raw["keyword"]).strip()[:60],
        keyword=str(raw["keyword"]).strip(),
        min_occurrences=min(int(raw["min_occurrences"]), _MAX_COUNT),
        max_occurrences=None if maximum is None else min(int(maximum), _MAX_COUNT),
        use_regex=raw["use_regex"] is True,
        negate=raw["negate"] is True,
        scope=RuleScope(raw["scope"]),
    )


def proposal_group(proposal: RuleProposal) -> RuleGroup:
    """Build the group that the normal evaluator runs, also for page-only proposals."""
    branches = proposal.branches or (RuleBranch("else", "หน้าที่เลือก", is_else=True),)
    return RuleGroup(
        id="assistant",
        name="AI",
        keyword="",
        branches=tuple(replace(branch, overlays=(branch.id,)) for branch in branches),
        page_ranges=proposal.page_ranges,
    )


def describe_page_ranges(expression: str) -> str:
    """Explain a page range expression in Thai."""
    ranges = parse_page_ranges(expression)

    def bound(value: int, from_last: bool) -> str:
        if not from_last:
            return f"หน้า {value}"
        return "หน้าสุดท้าย" if value == 0 else f"หน้าที่ {value + 1} จากท้าย"

    def text(item: Any) -> str:
        start = bound(item.start, item.start_from_last)
        if item.end is None:
            return f"ตั้งแต่{start} เป็นต้นไป"
        if (item.start, item.start_from_last) == (item.end, item.end_from_last):
            return start
        return f"{start} ถึง{bound(item.end, item.end_from_last)}"

    included = [text(item) for item in ranges if not item.exclude]
    excluded = [text(item) for item in ranges if item.exclude]
    result = ", ".join(included) or "ทุกหน้า"
    return result + (f" ยกเว้น{', '.join(excluded)}" if excluded else "")


def describe_proposal(proposal: RuleProposal) -> list[str]:
    """Explain exactly what will run, one line per decision."""
    lines = [f"พิจารณา: {describe_page_ranges(proposal.page_ranges)}"]
    if proposal.pages_only:
        return [*lines, "ประทับทุกหน้าข้างต้น โดยไม่ดูข้อความในหน้า"]
    for index, branch in enumerate(proposal.branches, 1):
        if branch.is_else:
            lines.append(f"{index}. {branch.name}: หน้าที่ไม่ตรงข้อใดข้างต้น")
            continue
        joiner = " และ " if branch.condition_logic is ConditionLogic.ALL else " หรือ "
        conditions = joiner.join(_describe_condition(item) for item in branch.conditions)
        lines.append(f"{index}. {branch.name}: {conditions}")
    return lines


def _describe_condition(condition: RuleCondition) -> str:
    place = "ทั้งเอกสาร" if condition.scope is RuleScope.DOCUMENT else "ในหน้า"
    kind = "รูปแบบ (Regex) " if condition.use_regex else ""
    subject = f"{kind}“{condition.keyword}” {place}"
    low, high = condition.min_occurrences, condition.max_occurrences
    if low == 1 and high is None:
        return f"{'ไม่พบ' if condition.negate else 'พบ'} {subject}"
    if high is None:
        count = f"อย่างน้อย {low} ครั้ง"
    elif low == high:
        count = f"{low} ครั้งพอดี"
    else:
        count = f"{low}–{high} ครั้ง"
    prefix = "จำนวนที่พบไม่ใช่" if condition.negate else "พบ"
    return f"{prefix} {subject} {count}"


def matched_pages(proposal: RuleProposal, page_texts: Iterable[str]) -> dict[str, list[int]]:
    """Return page numbers per branch ID for one document, using the export rules."""
    texts = list(page_texts)
    group = proposal_group(proposal)
    document_text = "\n".join(texts)
    result: dict[str, list[int]] = {branch.id: [] for branch in group.branches}
    for number, text in enumerate(texts, 1):
        match = evaluate_rule_group(
            group,
            page_text=text,
            page_number=number,
            document_text=document_text,
            page_count=len(texts),
        )
        if match.branch_id is not None:
            result[match.branch_id].append(number)
    return result
