"""Phase 5: 화면용 데이터(시간표 HTML, 결과 표, 학점 경고, 선택 목록) 테스트."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from html.parser import HTMLParser

import pytest

from tests.course_factory import MON, SAT, TUE, block, make_course
from timetable import config
from timetable.catalog import ROLE_COURSES, Semester, SourceFile
from timetable.models import Category, Course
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
    # 고른 학과가 없으면 교양 → 그 밖(전공), 묶음 안은 과목명(운영체제·자료구조) 순
    assert list(course_options(courses)) == ["G900", "B200", "A100"]
    # 고른 학과 전공이 맨 앞
    assert list(course_options(courses, ["컴퓨터공학과"])) == ["A100", "G900", "B200"]
    assert course_options(courses)["A100"] == "A100 자료구조 · 컴퓨터공학과 · 3학점 · 교수"
    assert section_options(courses, "A100") == {"01": "01반 · 월1-3 · 교수", "02": "02반 · 화1-3 · 교수"}
    assert department_options(courses) == ["컴퓨터공학과", "전자공학과"]  # 전공 분반 많은 학과부터


def test_option_labels_have_professors_and_ocu_last() -> None:
    """선택 칸은 라벨 글자로 찾으므로 교수 이름을 붙이고, '(타)' OCU 과목은 괄호 때문에 맨 앞에 오지 않게 맨 뒤로."""
    kim = replace(DATA1, professor="김교수")
    lee = replace(DATA2, professor="이교수")
    park = replace(make_course("A100", "03", name="자료구조", slots=block(SAT, 1, 2)), professor="박교수")
    ocu = make_course("C800", name="(타)가나다", category=Category.GENERAL)
    options = course_options([ocu, kim, lee, park, REMOTE])
    assert list(options) == ["G900", "A100", "C800"]
    assert options["A100"] == "A100 자료구조 · 컴퓨터공학과 · 3학점 · 김교수, 이교수 외 1"
    assert options["C800"].endswith("· 교수")


def test_semester_signature() -> None:
    def semester(label: str, overrides: dict) -> Semester:
        return Semester("2026-2", label, [SourceFile("a.csv", "abc", ROLE_COURSES, overrides)])

    base = semester_signature(semester("가", {}))
    assert semester_signature(semester("나", {})) == base  # 이름만 바뀌면 다시 읽을 필요 없음
    assert semester_signature(semester("가", {"time": "언제"})) != base


# ---------------------------------------------------------------------------
# Phase 6: 공강 표시, 이미지·인쇄, 비교, 시간표 경고
# ---------------------------------------------------------------------------


def test_highlight_and_extent() -> None:
    from timetable.views import courses_timetable_html

    markup = courses_timetable_html([DATA1], highlight={(TUE, 1), (TUE, 2)}, days=range(6), periods=range(0, 12))
    rows = cells(markup)
    assert len(rows) == 1 + 12 and sum(map(sum, rows)) == len(rows) * (1 + 6)  # 0~11교시 × 월~토
    assert markup.count(">빔<") == 2
    compact = courses_timetable_html([DATA1], compact=True)
    assert "공학관101" not in compact and "자료구조" in compact


def test_canvas_layout_and_script_escaping() -> None:
    from timetable.views import canvas_height, canvas_layout, timetable_canvas_html

    sneaky = make_course("X1", name="</script><img src=x onerror=alert(1)>", slots=block(MON, 1, 2))
    layout = canvas_layout([sneaky, REMOTE], "제목 & <b>")
    assert layout["blocks"][0]["name"] == sneaky.name and layout["blocks"][0]["h"] == 2 * layout["rows"][0]["h"]
    assert layout["notes"] == ["원격·시간 없는 강좌: 원격교양(원격)"]
    markup = timetable_canvas_html(layout, "a.png")
    assert markup.count("</script>") == 1 and "<img" not in markup  # 이름은 스크립트 밖으로 나가지 못한다
    assert "\\u003c/script\\u003e" in markup
    assert canvas_height(layout) > layout["height"]


def test_printable_html_escapes() -> None:
    from timetable.views import printable_html

    doc = printable_html("<시간표>", [DATA1, make_course("X1", name="<b>굵게</b>", slots=block(TUE, 5, 5))], subtitle="2026-2")
    assert doc.startswith("<!doctype html>") and "<script" not in doc
    assert "&lt;시간표&gt;" in doc and "&lt;b&gt;굵게&lt;/b&gt;" in doc and "<b>굵게</b>" not in doc
    assert "총 6학점 · 2과목" in doc


def test_compare_frame_and_matrix() -> None:
    from timetable.scorer import Scorer
    from timetable.views import compare_frame, course_matrix

    entries = [("A", [DATA1, OS]), ("B", [DATA2, OS, REMOTE])]
    frame = compare_frame(entries, Scorer()).set_index("항목")
    assert frame.loc["총 학점"].tolist() == ["6", "9"]
    assert frame.loc["공강 요일(월~금)"].tolist() == ["수, 목, 금", "월, 수, 목, 금"]
    assert frame.loc["등교 일수"].tolist() == ["2일", "1일"]
    matrix = course_matrix(entries)
    assert matrix.columns.tolist() == ["과목", "학점", "A", "B", "공통"]
    rows = {r["과목"]: r for r in matrix.to_dict("records")}
    assert rows["자료구조 (A100)"]["A"] == "01반" and rows["자료구조 (A100)"]["B"] == "02반"
    assert rows["운영체제 (B200)"]["공통"] == "✓" and rows["원격교양 (G900)"]["공통"] == ""


def test_timetable_warnings() -> None:
    from timetable.views import timetable_warnings

    assert timetable_warnings([]) == []
    few = timetable_warnings([DATA1])
    assert len(few) == 1 and "최저 신청 학점" in few[0]
    assert timetable_warnings([DATA1], senior=True) == []
    clash = make_course("Z1", name="겹침", slots={(MON, 2)})
    ocu = [make_course(f"O{i}", name=f"(타)과목{i}", category=Category.GENERAL) for i in range(2)]
    many = [make_course(f"M{i}", credits=3, slots={(4, i + 1)}) for i in range(7)]
    texts = timetable_warnings([DATA1, clash, DATA2, *ocu, *many])
    assert any("시간이 겹칩니다: 자료구조 · 겹침" in t for t in texts)
    assert any("같은 과목(A100)이 2번" in t for t in texts)
    assert any("타대학(OCU)" in t for t in texts)
    assert any("이월학점을 포함해도" in t for t in texts)  # 3×12 = 36학점


# ---------------------------------------------------------------------------
# Phase 8: 표 거르기, 결과 찾기, 학년 칸
# ---------------------------------------------------------------------------


def test_course_filter() -> None:
    from timetable.views import CourseFilter

    second = make_course("A1", name="자료구조", slots=block(MON, 1, 3), grade=[2])
    third = replace(make_course("A2", name="운영체제", slots=block(TUE, 5, 6), grade=[3]), professor="김교수")
    other = make_course("B1", name="회로이론", dept="전자공학과", grade=[2])
    general = make_course("G1", name="글쓰기", category=Category.GENERAL, slots=block(MON, 3, 3), grade=[])
    courses = [second, third, other, general]

    def names(keep: Callable[[Course], bool]) -> list[str]:
        return [c.name for c in courses if keep(c)]

    assert names(CourseFilter()) == ["자료구조", "운영체제", "회로이론", "글쓰기"]
    assert names(CourseFilter(departments=frozenset({"컴퓨터공학과"}))) == ["자료구조", "운영체제", "글쓰기"]  # 교양은 학과와 상관없음
    assert names(CourseFilter(grades=frozenset({2}))) == ["자료구조", "회로이론", "글쓰기"]  # 학년은 전공에만
    assert names(CourseFilter(categories=frozenset({Category.GENERAL}))) == ["글쓰기"]
    assert names(CourseFilter(query="김교수")) == ["운영체제"]
    assert names(CourseFilter(query="월3")) == ["자료구조", "글쓰기"]  # 요일+교시로 찾기
    assert names(CourseFilter(query="자료 월1-3")) == ["자료구조"]  # 낱말이 모두 있어야
    assert names(CourseFilter(query="A2")) == ["운영체제"]


def test_hidden_by_filter() -> None:
    from timetable.views import CourseFilter, hidden_by_filter

    courses = [make_course("A1", name="측량학", grade=[2]), make_course("A2", name="측량실습", grade=[3]),
               make_course("B1", name="측량기초", dept="토목과", grade=[3])]
    keep = CourseFilter(departments=frozenset({"컴퓨터공학과"}), grades=frozenset({3}), query="측량")
    assert hidden_by_filter(courses, keep) == 2
    assert hidden_by_filter(courses, CourseFilter(grades=frozenset({3}))) == 0  # 검색어가 없으면 알리지 않음
    assert hidden_by_filter(courses, CourseFilter(query="측량")) == 0


def test_combination_matches_and_ranks() -> None:
    from timetable.views import combination_matches

    first = Combination((DATA1, OS), 7.0)
    second = Combination((DATA2,), 3.0)
    assert combination_matches(first, "") and combination_matches(first, "  ")
    assert combination_matches(first, "자료구조 운영체제") and not combination_matches(second, "자료구조 운영체제")
    assert combination_matches(second, "a100") and combination_matches(first, "교수")
    frame = results_frame([second], ranks=[2])
    assert list(frame["순위"]) == [2]


def test_candidate_frame_grade_and_lead() -> None:
    from timetable.views import candidate_frame, grade_text, table_order

    third = make_course("A2", name="운영체제", grade=[3, 4])
    frame = candidate_frame([DATA1, third, REMOTE], ["필수", "", "제외"], lead="지정")
    assert list(frame.columns[:2]) == ["지정", "과목코드"] and "학년" in frame.columns
    assert list(frame["학년"]) == ["전체", "3,4", "전체"]
    assert grade_text(third) == "3,4"
    ordered = sorted([REMOTE, third, DATA2, DATA1], key=table_order)
    assert [c.key for c in ordered] == [third.key, DATA1.key, DATA2.key, REMOTE.key]  # 전공(과목명·분반) → 교양



# ---------------------------------------------------------------------------
# Phase 9: 시간·학점 거르기, 색 테마, 휴대폰 화면
# ---------------------------------------------------------------------------


def test_course_filter_time_window_and_credits() -> None:
    from timetable.views import CourseFilter

    monday = make_course("A1", name="월요일", slots=block(MON, 1, 3))
    late = make_course("A2", name="화요일 늦게", slots=block(TUE, 7, 9), credits=2)
    split = make_course("A3", name="월화", slots=block(MON, 5, 5) | block(TUE, 5, 5))
    online = make_course("G1", name="원격", category=Category.GENERAL)
    courses = [monday, late, split, online]

    def names(keep: Callable[[Course], bool]) -> list[str]:
        return [c.name for c in courses if keep(c)]

    assert names(CourseFilter(days=frozenset({MON}))) == ["월요일", "원격"]  # 수업이 모두 그 요일 안에
    assert names(CourseFilter(periods=(5, 9))) == ["화요일 늦게", "월화", "원격"]
    assert names(CourseFilter(days=frozenset({TUE}), periods=(6, 9), include_online=False)) == ["화요일 늦게"]
    assert names(CourseFilter(credits=frozenset({2.0}))) == ["화요일 늦게"]
    assert CourseFilter(periods=(1, 2)).time_limited and not CourseFilter(query="x").time_limited


def test_palette_and_narrow_screen_css() -> None:
    from timetable.views import canvas_layout, courses_timetable_html, printable_html

    palette = ("ABCDEF",)
    markup = courses_timetable_html([DATA1, OS], palette=palette)
    assert markup.count("background:#ABCDEF") == 2  # 색이 하나뿐이면 돌아가며 같은 색
    assert "@media (max-width:" in markup and "tt-short" in markup and "overflow-wrap:anywhere" in markup
    assert canvas_layout([DATA1], "제목", palette=palette)["blocks"][0]["color"] == "#ABCDEF"
    assert "#ABCDEF" in printable_html("제목", [DATA1], palette=palette)
    assert f"#{config.COURSE_COLORS[0]}" in courses_timetable_html([DATA1])  # 주지 않으면 기본 색
    themes = config.COLOR_THEMES
    assert config.DEFAULT_COLOR_THEME in themes and all(len(c) == 6 for colors in themes.values() for c in colors)
