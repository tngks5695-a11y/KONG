"""Phase 5: 화면용 데이터(시간표 HTML, 결과 표, 학점 경고, 선택 목록) 테스트."""

from __future__ import annotations

from dataclasses import replace
from html.parser import HTMLParser

import pytest

from tests.course_factory import MON, SAT, TUE, block, make_course
from timetable import config
from timetable.catalog import ROLE_COURSES, Semester, SourceFile
from timetable.models import Category
from timetable.solver import Combination
from timetable.views import (
    alternatives_frame,
    combination_courses_frame,
    course_options,
    credit_warnings,
    department_options,
    results_frame,
    section_options,
    semester_signature,
    timetable_html,
)

DATA1 = replace(make_course("A100", "01", name="자료구조", slots=block(MON, 1, 3)), room="공학관101")
DATA2 = make_course("A100", "02", name="자료구조", slots=block(TUE, 1, 3))
OS = make_course("B200", name="운영체제", slots=block(TUE, 5, 6), dept="전자공학과")
REMOTE = make_course("G900", name="원격교양", category=Category.GENERAL)


class _Cells(HTMLParser):
    """표의 행마다 셀의 rowspan 목록."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self.rows[-1].append(int(dict(attrs).get("rowspan") or 1))


def cells(markup: str) -> list[list[int]]:
    parser = _Cells()
    parser.feed(markup)
    return parser.rows


def test_timetable_html_merges_consecutive_periods() -> None:
    combo = Combination((DATA1, OS, REMOTE), 9.0)
    markup = timetable_html(combo)
    rows = cells(markup)
    width = 1 + config.GRID_BASE_DAYS  # 교시 칸 + 월~금
    periods = config.GRID_BASE_LAST_PERIOD - config.GRID_BASE_FIRST_PERIOD + 1
    assert len(rows) == 1 + periods
    assert sum(map(sum, rows)) == len(rows) * width  # rowspan을 펼치면 빈틈없는 직사각형
    assert markup.count('rowspan="3"') == 1 and markup.count('rowspan="2"') == 1
    assert "자료구조" in markup and "공학관101" in markup
    assert "원격·시간 없는 강좌:</b> 원격교양(원격)" in markup
    assert "토요일" not in markup


def test_timetable_html_saturday_and_escape() -> None:
    night = make_course("C300", name="<실습>", slots=block(SAT, 10, 11))
    markup = timetable_html(Combination((night,), 3.0))
    assert "&lt;실습&gt;" in markup and "<실습>" not in markup
    assert "토요일 10~14교시는 13:00부터" in markup
    rows = cells(markup)
    assert sum(map(sum, rows)) == len(rows) * (1 + 6)  # 월~토


@pytest.mark.parametrize(
    ("low", "high", "grades", "expected"),
    [
        (15, 18, [2], []),
        (config.REG_MIN_CREDITS - 1, 18, [2], [f"학기당 최저 신청 학점은 {config.REG_MIN_CREDITS:g}학점"]),
        (config.REG_MIN_CREDITS_SENIOR, 18, [4], []),
        (config.REG_MIN_CREDITS_SENIOR - 1, 18, [3, 4], [f"4학년 이상 최저 신청 학점은 {config.REG_MIN_CREDITS_SENIOR:g}학점"]),
        (15, config.REG_MAX_CREDITS + 1, [], [f"기준학점은 {config.REG_MAX_CREDITS:g}학점"]),
        (15, config.REG_MAX_WITH_CARRYOVER + 1, [], [f"최대 {config.REG_MAX_WITH_CARRYOVER:g}학점까지"]),
    ],
)
def test_credit_warnings(low: float, high: float, grades: list[int], expected: list[str]) -> None:
    warnings = credit_warnings(low, high, grades)
    assert len(warnings) == len(expected)
    for warning, part in zip(warnings, expected):
        assert part in warning


def test_results_frame() -> None:
    frame = results_frame([Combination((DATA1, OS, REMOTE), 7.5), Combination((DATA2,), 3.0, variant_count=4)])
    first = frame.iloc[0]
    assert list(frame["순위"]) == [1, 2]
    assert (first["학점"], first["전공"], first["등교일"]) == (9, 6, 2)
    assert first["전공 과목"] == "자료구조, 운영체제" and first["교양·기타"] == "원격교양"
    assert frame.iloc[1]["묶음"] == 4


def test_course_tables() -> None:
    combo = Combination((DATA1, REMOTE), 6.0)
    frame = combination_courses_frame(combo)
    assert list(frame["강의시간"]) == ["월1-3", "원격"]
    assert alternatives_frame(combo).empty and list(alternatives_frame(combo).columns) == ["칸", "고를 수", "과목 수", "과목"]


def test_selection_options() -> None:
    courses = [OS, DATA2, DATA1, REMOTE]
    assert list(course_options(courses)) == ["B200", "G900", "A100"]  # 과목명(운영체제·원격교양·자료구조) 순
    assert course_options(courses)["A100"] == "A100 자료구조 · 컴퓨터공학과 · 3학점"
    assert section_options(courses, "A100") == {"01": "01반 · 월1-3 · 교수", "02": "02반 · 화1-3 · 교수"}
    assert department_options(courses) == ["컴퓨터공학과", "전자공학과"]  # 전공 분반 많은 학과부터


def test_semester_signature() -> None:
    def semester(label: str, overrides: dict) -> Semester:
        return Semester("2026-2", label, [SourceFile("a.csv", "abc", ROLE_COURSES, overrides)])

    base = semester_signature(semester("가", {}))
    assert semester_signature(semester("나", {})) == base  # 이름만 바뀌면 다시 읽을 필요 없음
    assert semester_signature(semester("가", {"time": "언제"})) != base
