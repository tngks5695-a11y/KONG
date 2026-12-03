"""Phase 3: 사전 필터 테스트."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from tests.course_factory import FRI, MON, SAT, THU, TUE, WED, block, make_course
from timetable import config
from timetable.filters import (
    REASON_AVOID_PERIOD,
    REASON_BLOCKED,
    REASON_CAMPUS,
    REASON_COMPLETED,
    REASON_DEPT,
    REASON_EXCLUDED,
    REASON_FREE_DAY,
    REASON_GRADE,
    REASON_NIGHT,
    REASON_NO_TIME,
    REASON_OTHER,
    REASON_PINNED,
    REASON_REMOTE,
    FilterOptions,
    FilterResult,
    apply_filters,
    blocked_mask,
)
from timetable.loader import load_course_table
from timetable.models import Category, TimeStatus, slot_bit
from timetable.parser import build_courses

CSE = "컴퓨터공학과"
EE = "전기전자공학과"
NIGHT_DEPT = "경영학과"  # 실제 데이터처럼 야간 과정이 별도 학과명

COURSES = [
    make_course("M2", grade={2}, slots=block(MON, 1, 3), campus="천안"),
    make_course("M2", "02", grade={2}, slots=block(TUE, 1, 3), campus="천안"),
    make_course("M3", grade={3}, slots=block(WED, 1, 3), campus="천안"),
    make_course("MALL", grade=(), slots=block(THU, 1, 3), campus="천안"),  # 대상학년 전체
    make_course("EE1", dept=EE, grade={2}, slots=block(MON, 5, 6), campus="천안"),
    make_course("G1", category=Category.GENERAL, dept="교양", slots=block(MON, 5, 6), campus="천안"),
    make_course("G2", category=Category.GENERAL, dept="교양", slots=block(TUE, 5, 6), campus="신관"),
    make_course("G3", category=Category.GENERAL, dept="교양", slots=(), campus="공통"),  # 원격
    make_course("G4", category=Category.GENERAL, dept="교양", slots=block(WED, 5, 6), campus=""),
    make_course("G5", category=Category.GENERAL, dept="교양", slots=block(THU, 10, 11),
                campus="천안", day_night="야간"),
    make_course("O1", category=Category.OTHER, dept="교직", slots=block(FRI, 1, 2), campus="천안"),
    make_course("FIELD", category=Category.GENERAL, dept="교양", status=TimeStatus.EMPTY, campus="천안"),
    make_course("TBA", category=Category.GENERAL, dept="교양", status=TimeStatus.TBA, campus="천안"),
    make_course("N1", dept=NIGHT_DEPT, grade={2}, slots=block(MON, 10, 12), campus="신관", day_night="야간"),
    make_course("N2", dept=NIGHT_DEPT, grade={2}, slots=block(SAT, 0, 2), campus="신관", day_night="야간"),
]


def kept_keys(result: FilterResult) -> set[tuple[str, str]]:
    return {c.key for g in result.groups for c in g.sections}


def removed_reasons(result: FilterResult) -> dict[str, str]:
    return {f"{r.course.code}-{r.course.section}": r.reason for r in result.removed}


def test_default_filters_for_cse_2nd_year() -> None:
    result = apply_filters(COURSES, FilterOptions(departments=frozenset({CSE}), grades=frozenset({2})))
    assert kept_keys(result) == {
        ("M2", "01"), ("M2", "02"), ("MALL", "01"),  # 내 학과 2학년 + 대상학년 전체
        ("G1", "01"), ("G3", "01"), ("G4", "01"),  # 같은 캠퍼스·공통·캠퍼스 미상 교양
    }
    reasons = removed_reasons(result)
    assert reasons["M3-01"] == REASON_GRADE
    assert reasons["EE1-01"] == REASON_DEPT
    assert reasons["G2-01"] == REASON_CAMPUS
    assert reasons["G5-01"] == REASON_NIGHT
    assert reasons["O1-01"] == REASON_OTHER
    assert reasons["FIELD-01"] == REASON_NO_TIME and reasons["TBA-01"] == REASON_NO_TIME
    assert reasons["N1-01"] == REASON_DEPT
    assert result.campuses == frozenset({"천안", "공통"})
    assert result.include_night is False
    assert result.problems == []


def test_options_widen_the_pool() -> None:
    options = FilterOptions(
        departments=frozenset({CSE}), grades=frozenset({2}), campuses=frozenset({"천안", "신관"}),
        include_other=True, include_night=True, include_no_time=True,
    )
    kept = kept_keys(apply_filters(COURSES, options))
    assert {("G2", "01"), ("G5", "01"), ("O1", "01"), ("FIELD", "01"), ("TBA", "01")} <= kept
    assert ("G3", "01") not in kept  # '공통'을 허용 캠퍼스에 넣지 않았으므로 제외


def test_remote_can_be_excluded() -> None:
    options = FilterOptions(departments=frozenset({CSE}), include_remote=False)
    assert removed_reasons(apply_filters(COURSES, options))["G3-01"] == REASON_REMOTE


def test_no_department_means_no_dept_campus_or_grade_filter() -> None:
    result = apply_filters(COURSES, FilterOptions())
    assert result.campuses is None
    kept = kept_keys(result)
    assert {("M3", "01"), ("EE1", "01"), ("G2", "01")} <= kept


def test_night_program_is_detected_automatically() -> None:
    result = apply_filters(COURSES, FilterOptions(departments=frozenset({NIGHT_DEPT}), grades=frozenset({2})))
    assert result.include_night is True
    assert {("N1", "01"), ("N2", "01")} <= kept_keys(result)  # 야간 학과 전공은 남는다
    forced = apply_filters(COURSES, FilterOptions(departments=frozenset({NIGHT_DEPT}), include_night=False))
    assert removed_reasons(forced)["N1-01"] == REASON_NIGHT


def test_free_days_and_avoided_periods() -> None:
    options = FilterOptions(
        departments=frozenset({CSE}), grades=frozenset({2}), free_days=frozenset({MON}),
        avoid_periods=frozenset({5}),
    )
    result = apply_filters(COURSES, options)
    removed = {f"{r.course.code}-{r.course.section}": r for r in result.removed}
    assert removed["M2-01"].reason == REASON_FREE_DAY and removed["M2-01"].detail == "월"
    assert removed["G4-01"].reason == REASON_AVOID_PERIOD and removed["G4-01"].detail == "5교시"
    assert ("M2", "02") in kept_keys(result)
    assert ("G3", "01") in kept_keys(result)  # 수업 칸 없는 원격 강좌는 시간 조건에 걸리지 않음


def test_blocked_mask_bits() -> None:
    mask = blocked_mask({MON}, {9})
    assert mask >> slot_bit(MON, config.MIN_PERIOD) & 1 and mask >> slot_bit(MON, config.MAX_PERIOD) & 1
    assert mask >> slot_bit(TUE, 9) & 1 and not mask >> slot_bit(TUE, 8) & 1


def test_blocked_slots_only_that_day() -> None:
    """Phase 9: 요일별로 비울 시간(알바·동아리). 그 요일 그 교시에 걸리는 강좌만 빠지고 다른 요일은 남는다."""
    options = FilterOptions(departments=frozenset({CSE}), grades=frozenset({2}),
                            blocked_slots=frozenset({(MON, 2), (MON, 3)}))
    result = apply_filters(COURSES, options)
    removed = {f"{r.course.code}-{r.course.section}": r for r in result.removed}
    assert removed["M2-01"].reason == REASON_BLOCKED and removed["M2-01"].detail == "월2,월3"
    assert ("M2", "02") in kept_keys(result)  # 화1-3은 그대로
    mask = blocked_mask((), (), slots={(TUE, 4), (WED, 99)})  # 교시 범위 밖 칸은 무시
    assert mask == 1 << slot_bit(TUE, 4)


def test_excluded_and_completed_codes() -> None:
    options = FilterOptions(departments=frozenset({CSE}), excluded_codes=frozenset({"G1"}),
                            completed_codes=frozenset({"MALL"}))
    reasons = removed_reasons(apply_filters(COURSES, options))
    assert reasons["G1-01"] == REASON_EXCLUDED and reasons["MALL-01"] == REASON_COMPLETED


def test_required_bypasses_eligibility_but_not_time_conditions() -> None:
    options = FilterOptions(
        departments=frozenset({CSE}), grades=frozenset({2}),
        required_codes=frozenset({"EE1", "O1", "FIELD", "M3"}),
        free_days=frozenset({WED}),
    )
    result = apply_filters(COURSES, options)
    groups = {g.code: g for g in result.groups}
    assert groups["EE1"].required and groups["O1"].required and groups["FIELD"].required
    assert "M3" not in groups  # 필수여도 공강 요일(수)에 걸리면 제거
    assert any("M3" in p and "남은 분반이 없습니다" in p for p in result.problems)


def test_pinned_sections() -> None:
    options = FilterOptions(departments=frozenset({CSE}), pinned_sections={"M2": frozenset({"02", "09"})})
    result = apply_filters(COURSES, options)
    groups = {g.code: g for g in result.groups}
    assert [c.section for c in groups["M2"].sections] == ["02"] and groups["M2"].required
    assert removed_reasons(result)["M2-01"] == REASON_PINNED
    assert any("지정한 분반 09" in p for p in result.problems)


def test_required_problems_are_reported() -> None:
    options = FilterOptions(required_codes=frozenset({"NOPE", "G1"}), excluded_codes=frozenset({"G1"}))
    result = apply_filters(COURSES, options)
    assert any("NOPE" in p and "개설 강좌 목록에 없습니다" in p for p in result.problems)
    assert any("G1" in p and "필수로 처리" in p for p in result.problems)
    assert "G1" in {g.code for g in result.required_groups}


def test_groups_and_log(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="timetable.filters"):
        result = apply_filters(COURSES, FilterOptions(departments=frozenset({CSE}), grades=frozenset({2}),
                                                      free_days=frozenset({MON})))
    m2 = next(g for g in result.groups if g.code == "M2")
    assert (len(m2.sections), m2.total_sections) == (1, 2)
    table = result.group_table()
    assert table.set_index("code").loc["M2", ["remaining", "total"]].tolist() == [1, 2]
    assert "필터 결과" in caplog.text and "M2 M2: 분반 1/2" in caplog.text


def test_filters_on_g1_like_file(g1_like_xlsx: Path) -> None:
    courses = build_courses(load_course_table(g1_like_xlsx).table).courses
    result = apply_filters(courses, FilterOptions(departments=frozenset({"교육학과"}), grades=frozenset({3})))
    codes = {g.code for g in result.groups}
    assert "0133139" in codes  # 내 학과 3학년 전공(공동 강의)
    assert {"0000125", "2000001"} <= codes  # 같은 캠퍼스 교양, 공통 캠퍼스 원격 교양
    assert "0617999" not in codes and "0800001" not in codes  # 시간 없음(현장실습·학점교류)
    assert "0900001" not in codes  # 일반교육학(OTHER) 기본 제외
    assert "0451001" not in codes  # 다른 학과 야간 전공
    assert result.campuses == frozenset({"신관", "공통"})
