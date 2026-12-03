"""Phase 7: 교육과정·졸업 요건(편람 추출 데이터, 영역 자동 분류, 이수 현황) 테스트."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest

from tests.course_factory import MON, block, make_course
from timetable import config
from timetable.curriculum import (
    AREA_LABELS,
    AuditResult,
    AuditRow,
    Requirement,
    _kind_to_area,
    audit,
    base_departments,
    find_requirement,
    general_area,
    load_curriculum,
    load_general,
    load_requirements,
    norm_name,
    requirement_years,
    requirements_for,
    suggest_area,
    with_overrides,
)
from timetable.gpa import GradeRecord, records_frame, records_from_frame
from timetable.models import Category
from timetable.userdata import UserDataStore

SMART_2023 = "2023|스마트인프라공학과|단일전공"


def req(key: str = SMART_2023) -> Requirement:
    found = find_requirement(key)
    assert found is not None, key
    return found


# ---------------------------------------------------------------------------
# 편람에서 뽑은 데이터
# ---------------------------------------------------------------------------


def test_requirement_years_and_rows() -> None:
    assert requirement_years() == [2026, 2025, 2024, 2023, 2022, 2021]
    rows = load_requirements()
    assert len(rows) > 800 and all("졸업" in r.values for r in rows)
    clean = sum(1 for r in rows if not r.notes)
    assert clean / len(rows) > 0.9  # 추출 회귀 방지: 원문 합계가 맞는 줄이 대부분
    for year in requirement_years():
        names = {r.name for r in requirements_for(year)}
        assert {"간호학과", "경영학과"} <= names
        assert ("컴퓨터공학과" in names) if year >= 2022 else ("컴퓨터공학부(컴퓨터공학전공)" in names)  # 2021은 학부 체제


def test_user_department_2023_values() -> None:
    single = req()
    assert single.college == "천안공과대학" and single.structure == "2021"
    assert dict(single.values) == {
        "기초교양필수": (8, 8), "기초교양선택": (14, 14), "균형교양": (12, 12), "소양교양필수": (2, 2), "교양계": (36, 36),
        "전공기초": (21, 21), "콜라주": (3, 3), "전공핵심": (24, 54), "최소전공인정": (48, 78), "전공심화": (6, None),
        "전공계": (69, 93), "일반선택": (1, 25), "졸업": (130, 130),
    }
    double = req("2023|스마트인프라공학과|복수전공(DSC)")
    assert double.values["공유대학"] == (36, 36) and double.values["전공계"] == (57, 57)


def test_2026_structure() -> None:
    computer = next(r for r in requirements_for(2026) if r.name == "컴퓨터공학과")
    assert computer.structure == "2026" and computer.values["교양계"] == (36, 36) and computer.values["졸업"] == (130, 130)
    assert {"전공필수", "전공선택", "최소전공인정"} <= set(computer.values)
    assert computer.areas()[:4] == ["기초교양필수", "기초교양선택", "균형교양", "교양기타"]


def test_garbled_names_were_repaired() -> None:
    names = {r.name for r in load_requirements()}
    assert "전기전자제어공학부(전기공학전공)" in names
    assert not any(n.startswith("전공필수") for n in names)


def test_department_course_lists() -> None:
    departments = base_departments()
    assert len(departments) == 114
    curriculum = load_curriculum(next(r for r in requirements_for(2026) if r.name == "스마트인프라공학과"))
    assert curriculum is not None and curriculum.exact
    first = curriculum.find("2009312")
    assert (first.name, first.area, first.year, first.term, first.credits, first.track) == (
        "소프트웨어IoT공학", "전공필수", 1, 1, 3.0, "A"
    )
    assert all(re.fullmatch(r"\d{7}", c.code) for c in curriculum.courses)


def test_general_course_list() -> None:
    general = load_general()
    assert len(general) == 209
    english = general["2006777"]
    assert (english.curriculum, english.area) == ("기초교양", "사고와표현")
    biology = general["2003901"]
    assert (biology.curriculum, biology.area, biology.class_21_24) == ("균형교양", "B영역", "균형교양제2영역")


@pytest.mark.parametrize(
    ("code", "year", "expected"),
    [
        ("2003901", 2023, "균형교양"), ("2008424", 2023, "기초교양선택"), ("2006777", 2026, "기초교양필수"),
        ("2003897", 2026, "기초교양선택"), ("2003901", 2026, "균형교양"),
    ],
)
def test_general_area(code: str, year: int, expected: str) -> None:
    assert general_area(load_general()[code], year) == expected


def test_norm_name_and_alternatives() -> None:
    assert norm_name("K-VALUE UP 미래설계Ⅰ") == norm_name("K-VALUE UP미래설계I")
    assert norm_name("캡스톤디자인(필수)#") == norm_name("캡스톤디자인")
    curriculum = load_curriculum(req())
    english = curriculum.find(name="Communication in English(S&W) Ⅱ")
    assert english is not None and english.area == "기초교양필수" and english.required


# ---------------------------------------------------------------------------
# 교육과정표와 영역 분류
# ---------------------------------------------------------------------------


def test_exact_and_estimated_curricula() -> None:
    exact = load_curriculum(req())
    assert exact.exact and exact.year == 2023 and len(exact.courses) == 62
    assert {c.area for c in exact.courses} >= {"전공기초", "콜라주", "전공핵심", "전공심화", "기초교양필수"}
    estimated = load_curriculum(next(r for r in requirements_for(2024) if r.name == "컴퓨터공학과"))
    assert estimated is not None and not estimated.exact and "추정" in estimated.notes[0]
    assert {c.area for c in estimated.courses} <= {"전공기초", "전공핵심", "전공심화", "콜라주"}  # 2024 체계로 바꿈


@pytest.mark.parametrize(
    ("kind", "structure", "expected"),
    [("전공필수", "2026", "전공필수"), ("전공필수", "2021", "전공기초"), ("전공선택", "2026", "전공선택"),
     ("전공선택", "2021", "전공핵심"), ("전공선택(심화)", "2026", "전공심화"), ("전공선택(공통및심화)", "2026", "전공선택")],
)
def test_kind_to_area(kind: str, structure: str, expected: str) -> None:
    assert _kind_to_area(kind, structure) == expected


def test_suggest_area_order() -> None:
    requirement = req()
    curriculum = load_curriculum(requirement)
    assert suggest_area("2009312", "", requirement, curriculum).area == "전공기초"  # 교육과정표(코드)
    assert suggest_area("", "발표와 토론", requirement, curriculum).area == "기초교양필수"  # 교육과정표(이름)
    by_list = suggest_area("2004720", "", requirement, curriculum)
    assert by_list.area == "균형교양" and by_list.reason == "교양 교과목 목록"
    general = make_course("9000001", category=Category.GENERAL)
    assert suggest_area("9000001", "", requirement, curriculum, {"9000001": general}).area == "교양기타"
    other = suggest_area("9999999", "경영학원론", requirement, curriculum)
    assert other.area == "일반선택" and other.estimated


def test_suggest_area_fits_requirement_structure() -> None:
    """2026 교육과정표의 '전공필수'를 2023 체계 요건에 쓰면 '전공기초'로 바꾼다."""
    requirement = req()
    curriculum_2026 = load_curriculum(next(r for r in requirements_for(2026) if r.name == "스마트인프라공학과"))
    assert suggest_area("2009312", "", requirement, curriculum_2026).area == "전공기초"


# ---------------------------------------------------------------------------
# 이수 현황
# ---------------------------------------------------------------------------


def rows(result: AuditResult) -> dict[str, AuditRow]:
    return {row.key: row for row in result.rows}


def test_audit_counts_and_missing() -> None:
    requirement = req()
    curriculum = load_curriculum(requirement)
    records = [
        GradeRecord("2023-1", "글쓰기기초", 2, "A0"),
        GradeRecord("2023-1", "소프트웨어IoT공학", 3, "A+", code="2009312"),
        GradeRecord("2023-1", "일반물리학및실험Ⅰ", 3, "F", code="2003897"),  # F: 학점 없음
        GradeRecord("2023-1", "K-VALUE UP 미래설계Ⅰ", 1, "P"),  # P: 학점 인정
        GradeRecord("2023-2", "옛 성적", 3, "D0", include=False),  # 계산에서 뺌
        GradeRecord("2026-2", "수문학", 3, ""),  # 예정
        GradeRecord("2024-1", "다른 학과 과목", 3, "B0", area="일반선택"),  # 직접 고름
    ]
    result = audit(records, requirement, curriculum)
    table = rows(result)
    assert table["기초교양필수"].earned == 2 and table["기초교양선택"].earned == 0
    assert table["소양교양필수"].earned == 1 and table["전공기초"].earned == 3
    assert table["전공핵심"].planned == 3 and table["일반선택"].earned == 3
    assert table["교양계"].earned == 3 and table["전공계"].earned == 3
    assert result.graduation_earned == 9 and result.graduation_planned == 3 and result.remaining == 121
    missing = {c.name for c in result.missing_required}
    assert "글쓰기기초" not in missing and "소프트웨어IoT공학" not in missing
    assert {"발표와토론", "K-VALUE UP 미래설계Ⅱ", "미래사회의구조물"} <= missing  # 코드 없는 과목도 이름으로 확인
    assert len(missing) == 16  # 필수 19과목 중 글쓰기기초·소프트웨어IoT공학·K-VALUE UP 미래설계Ⅰ(P) 이수
    direct = [guess for record, guess in result.assigned if record.name == "다른 학과 과목"]
    assert direct == [None]


def test_audit_planned_courses_and_general_cap() -> None:
    requirement = req()
    curriculum = load_curriculum(requirement)
    records = [GradeRecord("2023", f"교양{i}", 3, "A0", area="교양기타") for i in range(15)]  # 교양 45학점
    planned = [make_course("2007119", name="스마트인프라공학", slots=block(MON, 1, 3))]
    result = audit(records, requirement, curriculum, planned=planned)
    table = rows(result)
    assert table["교양계"].earned == 45
    assert result.graduation_earned == 36 + config.GENERAL_EXCESS_TO_ELECTIVE  # 초과분은 3학점까지만
    assert table["전공기초"].planned == 3
    assert "스마트인프라공학" not in {c.name for c in result.missing_required}


@pytest.mark.parametrize(
    ("low", "high", "earned", "planned", "status"),
    [(None, None, 0, 0, "-"), (6, None, 6, 0, "충족"), (6, None, 3, 3, "예정 포함 충족"), (6, None, 1, 2, "부족 3학점"),
     (24, 54, 57, 0, "상한 초과 3학점")],
)
def test_row_status(low: int | None, high: int | None, earned: float, planned: float, status: str) -> None:
    assert AuditRow("x", "x", low, high, earned, planned).status == status


def test_with_overrides() -> None:
    requirement = req()
    changed = with_overrides(requirement, {"전공심화": [9, None], "일반선택": [None, None]})
    assert changed.values["전공심화"] == (9, None) and "일반선택" not in changed.values
    assert changed.notes[-1] == "직접 고친 값이 반영됨" and with_overrides(requirement, {}) is requirement


# ---------------------------------------------------------------------------
# 저장
# ---------------------------------------------------------------------------


def test_profile_and_overrides_storage(tmp_path: Path) -> None:
    store = UserDataStore(tmp_path)
    assert store.profile() == "" and store.requirement_overrides(SMART_2023) == {}
    store.set_links([("수강신청", "https://example.ac.kr")])
    store.set_profile(SMART_2023)
    store.set_requirement_overrides(SMART_2023, {"전공심화": [9, None], "나쁜": ["x", 1]})
    again = UserDataStore(tmp_path)
    assert again.profile() == SMART_2023
    assert again.requirement_overrides(SMART_2023) == {"전공심화": [9, None]}  # 형식이 틀린 값은 버림
    assert again.links() == [("수강신청", "https://example.ac.kr")]  # 다른 설정은 그대로
    again.set_requirement_overrides(SMART_2023, {})
    assert again.requirement_overrides(SMART_2023) == {}


def test_grade_record_code_and_area_round_trip() -> None:
    records = [GradeRecord("2023-1", "소프트웨어IoT공학", 3, "A+", code="2009312", area="전공기초")]
    frame = records_frame(records)
    assert list(frame.columns) == ["학기", "과목명", "과목코드", "학점", "성적", "구분", "졸업 영역", "재이수", "계산 포함"]
    again, problems = records_from_frame(frame)
    assert again == records and not problems
    odd = frame.assign(**{"졸업 영역": "아무거나"})
    assert records_from_frame(odd)[0][0].area == ""  # 모르는 영역은 자동 분류로
    assert set(config.GRADUATION_AREAS) <= set(AREA_LABELS)
    assert pd.isna(pd.NA)


# ---------------------------------------------------------------------------
# Phase 8: 교육과정표에서 체크한 과목 → 학점 계산기 기록
# ---------------------------------------------------------------------------


def test_records_for_courses() -> None:
    from timetable.curriculum import CurriculumCourse, area_kind, records_for_courses

    english = CurriculumCourse("", "Communication in English(L&R) Ⅰ or Ⅱ", "기초교양필수", 1, 1, 2.0)
    survey = CurriculumCourse("2009313", "측량및드론공학", "전공필수", 2, 2, None, required=True)
    unknown = CurriculumCourse("9999999", "학점 모르는 과목", "전공선택", 3, 1, None)
    elective = CurriculumCourse("", "융합탐색", "일반선택", None, None, 2.0)
    existing = [GradeRecord("2023-1", "Communication in English(L&R) Ⅱ", 2, "B+")]
    catalog = {"2009313": make_course("2009313", name="측량및드론공학", credits=3, slots=block(MON, 2, 4))}
    new, notes = records_for_courses([english, survey, unknown, elective, survey], "2024-1", "A0", existing, catalog)
    assert [(r.name, r.code, r.credits, r.grade, r.kind, r.area, r.semester) for r in new] == [
        ("측량및드론공학", "2009313", 3.0, "A0", "전공", "전공필수", "2024-1"),  # 학점은 개설강좌에서
        ("학점 모르는 과목", "9999999", 0.0, "A0", "전공", "전공선택", "2024-1"),
        ("융합탐색", "", 2.0, "A0", "기타", "일반선택", "2024-1"),
    ]
    assert any("이미 학점 계산기에 있어" in n and n.startswith("Communication") for n in notes)  # Ⅰ or Ⅱ도 같은 과목
    assert any("0학점으로" in n for n in notes)
    assert sum("이미 학점 계산기에 있어" in n for n in notes) == 2  # 같은 과목을 두 번 체크해도 한 번만
    assert (area_kind("균형교양"), area_kind("전공심화"), area_kind("교직")) == ("교양", "전공", "기타")
