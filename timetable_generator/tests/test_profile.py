"""Phase 8: 내 정보(입학년도·학과·학년), 학과 이름 맞추기, 학점 계산기 → 이미 들은 과목."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from tests.course_factory import MON, block, make_course
from timetable import config
from timetable.curriculum import Requirement, find_requirement
from timetable.gpa import GradeRecord
from timetable.models import Category
from timetable.profile import (
    MyInfo,
    admission_years,
    completed_codes,
    default_grades,
    dept_key,
    grade_for,
    info_from_dict,
    max_grade_of,
    offered_for_requirement,
    parent_key,
    passed,
    requirement_names_for,
    semester_year,
)
from timetable.userdata import UserDataStore


def requirement(name: str, dept: str | None = None) -> Requirement:
    return Requirement(2026, "공과대학", name, dept, "", {"졸업": (130, None)})


# ---------------------------------------------------------------------------
# 저장 형식
# ---------------------------------------------------------------------------


def test_info_round_trip_and_validation() -> None:
    info = MyInfo(2023, ("스마트인프라공학과",), (4,), "2026-2")
    assert info_from_dict(info.to_dict()) == info
    bad = info_from_dict({
        "admission_year": True, "departments": ["A", "", "A", 3, "B\x00C"], "grades": [0, 2, 2, 7, "3", False, 1],
        "grades_semester": ["x"],
    })
    assert bad == MyInfo(None, ("A", "3", "B C"), (1, 2), "")
    assert info_from_dict("깨진 값") == MyInfo()
    assert info_from_dict({"admission_year": 1800}).admission_year is None
    many = info_from_dict({"departments": [f"학과{i}" for i in range(config.MY_DEPARTMENTS_MAX + 5)]})
    assert len(many.departments) == config.MY_DEPARTMENTS_MAX


def test_userdata_keeps_other_settings(tmp_path: Path) -> None:
    store = UserDataStore(tmp_path)
    store.set_profile("2023|스마트인프라공학과|단일전공")
    store.set_links([("포털", "https://portal.example.ac.kr")])
    assert store.my_info() == MyInfo()
    store.set_my_info(MyInfo(2023, ("스마트인프라공학과",), (4,), "2026-2"))
    assert store.my_info().admission_year == 2023
    assert store.profile() == "2023|스마트인프라공학과|단일전공"
    assert store.links() == [("포털", "https://portal.example.ac.kr")]


# ---------------------------------------------------------------------------
# 학년
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("admission", "semester", "max_grade", "expected"),
    [
        (2023, "2026-2", 4, 4),
        (2026, "2026-1", 4, 1),
        (2025, "2026-2", 4, 2),
        (2018, "2026-2", 4, 4),  # 초과학기는 학과의 가장 높은 학년으로
        (2018, "2026-2", 6, 6),
        (2027, "2026-2", 4, None),  # 입학 전
        (None, "2026-2", 4, None),
        (2023, "예시-mock", 4, None),  # 학기 id에서 연도를 모름
    ],
)
def test_grade_for(admission: int | None, semester: str, max_grade: int, expected: int | None) -> None:
    assert grade_for(admission, semester, max_grade) == expected


def test_default_grades_order() -> None:
    assert semester_year("2026-2") == 2026 and semester_year("예시") is None
    chosen_here = MyInfo(2023, (), (2, 3), "2026-2")
    assert default_grades(chosen_here, "2026-2", 4) == [2, 3]  # 이 학기에 고른 값이 먼저
    assert default_grades(chosen_here, "2027-1", 4) == [4]  # 다른 학기면 입학년도로 계산
    assert default_grades(MyInfo(None, (), (3,), "2026-1"), "2026-2", 4) == [3]  # 입학년도를 모르면 예전 값
    assert default_grades(MyInfo(), "2026-2", 4) == []


def test_max_grade_and_years() -> None:
    courses = [make_course("A1", grade=[1]), make_course("A2", grade=[5], dept="건축학과"),
               make_course("G1", category=Category.GENERAL, grade=[6], dept="교양")]
    assert max_grade_of(courses, ["컴퓨터공학과"]) == 1
    assert max_grade_of(courses, ["건축학과"]) == 5
    assert max_grade_of(courses, ["교양"]) == config.DEFAULT_PROGRAM_YEARS  # 전공만 본다
    years = admission_years(2026)
    assert years[0] == 2026 and len(years) == config.ADMISSION_YEARS_BACK + 1
    assert 2001 in admission_years(2026, saved=2001)


# ---------------------------------------------------------------------------
# 학과 이름 맞추기
# ---------------------------------------------------------------------------


def test_dept_key_and_parent() -> None:
    assert dept_key("간호학과(주)") == dept_key("간호학과") == "간호학과"
    assert dept_key("기계자동차공학부 기계공학전공") == dept_key("기계자동차공학부(기계공학전공)")
    assert dept_key("도시·교통공학과") == "도시교통공학과"
    assert parent_key("기계자동차공학부(기계공학전공)") == "기계자동차공학부"
    assert parent_key("기계자동차공학부 기계공학전공") == "기계자동차공학부"
    assert parent_key("스마트인프라공학과") == ""


def test_offered_for_requirement_includes_school() -> None:
    offered = ["기계자동차공학부 기계공학전공", "기계자동차공학부", "기계자동차공학부(주)", "기계자동차공학부 기계설계공학전공",
               "간호학과(주)", "스마트인프라공학과"]
    assert offered_for_requirement(requirement("기계자동차공학부(기계공학전공)"), offered) == [
        "기계자동차공학부 기계공학전공", "기계자동차공학부", "기계자동차공학부(주)",
    ]
    assert offered_for_requirement(requirement("간호학과"), offered) == ["간호학과(주)"]
    assert offered_for_requirement(requirement("연계전공", "스마트인프라공학과"), offered) == ["스마트인프라공학과"]
    assert offered_for_requirement(requirement("없는학과"), offered) == []


def test_requirement_names_for() -> None:
    names = ["간호학과", "기계자동차공학부(기계공학전공)", "스마트인프라공학과"]
    assert requirement_names_for(["기계자동차공학부 기계공학전공", "기계자동차공학부"], names) == ["기계자동차공학부(기계공학전공)"]
    assert requirement_names_for(["간호학과(주)"], names) == ["간호학과"]
    assert requirement_names_for([], names) == []


def test_real_requirement_maps_to_semester_names() -> None:
    """편람 데이터의 실제 이름으로: 2023 스마트인프라공학과 → 학기 파일의 같은 학과."""
    found = find_requirement("2023|스마트인프라공학과|단일전공")
    assert found is not None
    assert offered_for_requirement(found, ["스마트인프라공학과", "스마트팜공학과"]) == ["스마트인프라공학과"]


# ---------------------------------------------------------------------------
# 학점 계산기 → 이미 들은 과목
# ---------------------------------------------------------------------------


def test_passed() -> None:
    assert passed(GradeRecord("2024-1", "A", 3, "B+"))
    assert passed(GradeRecord("2024-1", "A", 3, "P"))
    assert not passed(GradeRecord("2024-1", "A", 3, ""))  # 예정
    assert not passed(GradeRecord("2024-1", "A", 3, "F"))
    assert not passed(GradeRecord("2024-1", "A", 3, "NP"))
    assert not passed(GradeRecord("2024-1", "A", 3, "A+", include=False))


def test_completed_codes() -> None:
    courses = [
        make_course("A100", name="자료구조", slots=block(MON, 1, 3)), make_course("A100", "02", name="자료구조"),
        make_course("B200", name="운영체제"), make_course("C300", name="글쓰기"), make_course("D400", name="글쓰기"),
        make_course("E500", name="이산 수학"),
    ]
    records = [
        GradeRecord("2024-1", "아무 이름", 3, "A0", code="A100"),  # 코드가 맞으면 그 과목
        GradeRecord("2024-1", "운영체제", 3, "B0"),  # 코드가 없으면 이름으로
        GradeRecord("2024-1", "글쓰기", 3, "A0"),  # 이름이 두 과목에 맞으면 건너뜀
        GradeRecord("2024-1", "이산수학", 3, "C+", code="Z999"),  # 코드가 이번 학기에 없으면 이름(띄어쓰기 무시)으로
        GradeRecord("2024-2", "운영체제", 3, "A+"),  # 중복은 한 번
        GradeRecord("2025-1", "자료구조", 3, "F", code="A100"),  # F는 따로 보지만 이미 A0로 넣음
        GradeRecord("2025-1", "없는과목", 3, "A+"),
    ]
    assert completed_codes(records, courses) == ["A100", "B200", "E500"]
    assert completed_codes([replace(records[1], grade="F")], courses) == []



def test_theme_setting(tmp_path: Path) -> None:
    store = UserDataStore(tmp_path)
    assert store.theme() == config.DEFAULT_COLOR_THEME
    store.set_theme("파스텔")
    assert store.theme() == "파스텔"
    store.set_theme("없는 테마")
    assert store.theme() == config.DEFAULT_COLOR_THEME
