"""내 정보(입학년도·학과·학년)와 화면 사이 연결. Streamlit과 무관한 순수 함수라 테스트할 수 있다.

- 저장 형식: 보관함 ``settings.json``의 ``"me"`` = {admission_year, departments, grades, grades_semester}.
  새로고침하거나 앱을 다시 열어도 '시간표 만들기'의 학과·학년과 '졸업 요건'의 입학년도가 그대로 나온다.
- 학년 자동 계산 [가정]: 학기 연도 - 입학년도 + 1. 휴학·편입·조기졸업은 화면에서 직접 고친다.
  고른 학과 전공의 가장 높은 대상학년을 넘으면 그 학년(초과학기)으로 본다.
- 학과 이름 맞추기: 학기 파일의 개설학과('기계자동차공학부 기계공학전공', '간호학과(주)')와 편람의
  학과(전공) 이름('기계자동차공학부(기계공학전공)', '간호학과')을 띄어쓰기·괄호·가운뎃점·주야 표시를 빼고 비교한다.
  맞는 이름이 없으면 사용자가 한 번 고르고, 그 값이 저장된다.
- 학점 계산기 기록 → 이번 학기 과목코드('이미 들은 과목'으로 불러오기).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from timetable import config
from timetable.curriculum import Requirement, norm_name
from timetable.gpa import GradeRecord
from timetable.models import Category, Course
from timetable.mytable import clean_text

_SEMESTER_ID = re.compile(r"^(\d{4})-\d")
_DEPT_MARKS = re.compile(r"[\s()·・\-]")
_PARENT_SPLIT = re.compile(r"[(\s]")


@dataclass(frozen=True)
class MyInfo:
    """내 정보. 빈 값은 '모름'.

    Attributes:
        admission_year: 입학년도(학번 연도).
        departments: '시간표 만들기'에서 고른 개설학과 이름(학기 파일 기준).
        grades: 마지막으로 고른 학년.
        grades_semester: 그 학년을 고른 학기 id(다른 학기면 입학년도로 다시 계산한다).
    """

    admission_year: int | None = None
    departments: tuple[str, ...] = ()
    grades: tuple[int, ...] = ()
    grades_semester: str = ""

    def to_dict(self) -> dict[str, Any]:
        """저장용 사전."""
        return {
            "admission_year": self.admission_year, "departments": list(self.departments),
            "grades": list(self.grades), "grades_semester": self.grades_semester,
        }


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def info_from_dict(data: Any) -> MyInfo:
    """저장 파일 → 내 정보(형식이 틀린 값은 버림)."""
    if not isinstance(data, Mapping):
        return MyInfo()
    year = data.get("admission_year")
    low, high = config.ADMISSION_YEAR_RANGE
    admission = year if _is_int(year) and low <= year <= high else None
    raw_depts = data.get("departments")
    departments: tuple[str, ...] = ()
    if isinstance(raw_depts, list):
        names = [clean_text(d) for d in raw_depts]
        departments = tuple(dict.fromkeys(n for n in names if n))[: config.MY_DEPARTMENTS_MAX]
    raw_grades = data.get("grades")
    grades: tuple[int, ...] = ()
    if isinstance(raw_grades, list):
        grades = tuple(sorted({g for g in raw_grades if _is_int(g) and 1 <= g <= config.GRADE_MAX}))
    return MyInfo(admission, departments, grades, clean_text(data.get("grades_semester")))


# ---------------------------------------------------------------------------
# 학년
# ---------------------------------------------------------------------------


def semester_year(semester_id: str) -> int | None:
    """학기 id의 연도. 예: "2026-2" → 2026, 알 수 없으면 None."""
    match = _SEMESTER_ID.match(semester_id or "")
    return int(match.group(1)) if match else None


def grade_for(admission_year: int | None, semester_id: str, max_grade: int = config.DEFAULT_PROGRAM_YEARS) -> int | None:
    """입학년도 기준 그 학기의 학년 [가정: 학기 연도 - 입학년도 + 1].

    입학 전이면 None, max_grade(학과의 가장 높은 학년)를 넘으면 max_grade(초과학기로 본다).
    """
    year = semester_year(semester_id)
    if admission_year is None or year is None:
        return None
    grade = year - admission_year + 1
    if grade < 1:
        return None
    return min(grade, max(1, max_grade))


def max_grade_of(courses: Iterable[Course], departments: Iterable[str]) -> int:
    """고른 학과 전공의 가장 높은 대상학년(모르면 config.DEFAULT_PROGRAM_YEARS)."""
    chosen = set(departments)
    found = [g for c in courses if c.category is Category.MAJOR and c.dept in chosen for g in c.grade]
    return max(found) if found else config.DEFAULT_PROGRAM_YEARS


def default_grades(info: MyInfo, semester_id: str, max_grade: int) -> list[int]:
    """학년 칸의 처음 값: 이 학기에 고른 학년 → 입학년도로 계산한 학년 → 예전에 고른 학년 → 비움."""
    if info.grades and info.grades_semester == semester_id:
        return list(info.grades)
    computed = grade_for(info.admission_year, semester_id, max_grade)
    if computed is not None:
        return [computed]
    return list(info.grades)


def admission_years(this_year: int, saved: int | None = None) -> list[int]:
    """입학년도 선택지(올해부터 config.ADMISSION_YEARS_BACK년 전까지, 저장된 해가 범위 밖이면 더함)."""
    years = list(range(this_year, this_year - config.ADMISSION_YEARS_BACK - 1, -1))
    if saved is not None and saved not in years:
        years.append(saved)
        years.sort(reverse=True)
    return years


# ---------------------------------------------------------------------------
# 학과 이름 맞추기
# ---------------------------------------------------------------------------


def dept_key(name: str) -> str:
    """학과 이름 비교 키: 끝의 주야 표시(config.DEPT_NAME_SUFFIXES)와 띄어쓰기·괄호·가운뎃점·붙임표를 뺀다."""
    text = (name or "").strip()
    for suffix in config.DEPT_NAME_SUFFIXES:
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return _DEPT_MARKS.sub("", text)


def parent_key(name: str) -> str:
    """전공 이름의 학부 부분 비교 키. 예: '기계자동차공학부(기계공학전공)' → '기계자동차공학부'. 학부가 없으면 ""."""
    text = (name or "").strip()
    head = _PARENT_SPLIT.split(text, maxsplit=1)[0]
    return dept_key(head) if head and head != text else ""


def offered_for_requirement(requirement: Requirement, offered: Iterable[str]) -> list[str]:
    """편람의 학과(전공)에 맞는 개설학과: 이름이 같은 학과, 그리고 전공이면 그 학부(학부 공통 과목)."""
    names = [n for n in (requirement.name, requirement.dept or "") if n]
    keys = {dept_key(n) for n in names}
    parents = {parent_key(n) for n in names} - {""}
    offered = list(offered)
    exact = [d for d in offered if dept_key(d) in keys]
    family = [d for d in offered if dept_key(d) in parents and d not in exact]
    return exact + family


def requirement_names_for(departments: Iterable[str], names: Sequence[str]) -> list[str]:
    """개설학과 이름들에 맞는 편람 학과(전공) 이름(names 순서대로)."""
    keys = {dept_key(d) for d in departments} - {""}
    return [n for n in names if dept_key(n) in keys]


# ---------------------------------------------------------------------------
# 학점 계산기 기록 → 이번 학기 과목
# ---------------------------------------------------------------------------


def passed(record: GradeRecord) -> bool:
    """학점을 딴 기록인지('계산 포함'이고 성적이 있으며 F·NP·U가 아님)."""
    return (record.include and bool(record.grade) and record.grade not in config.FAILING_GRADES
            and record.grade not in config.NO_CREDIT_GRADES)


def completed_codes(records: Iterable[GradeRecord], courses: Iterable[Course]) -> list[str]:
    """학점을 딴 과목 중 이번 학기에 열린 과목코드(기록 순서대로).

    과목코드가 같으면 그 과목, 코드가 없거나 이번 학기에 없으면 과목명이 한 과목에만 맞을 때 그 과목.
    """
    offered: set[str] = set()
    by_name: dict[str, set[str]] = {}
    for course in courses:
        offered.add(course.code)
        by_name.setdefault(norm_name(course.name), set()).add(course.code)
    found: list[str] = []
    for record in records:
        if not passed(record):
            continue
        code = record.code if record.code in offered else ""
        if not code:
            matches = by_name.get(norm_name(record.name), set())
            code = next(iter(matches)) if len(matches) == 1 else ""
        if code and code not in found:
            found.append(code)
    return found
