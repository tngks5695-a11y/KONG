"""교육과정·졸업 요건: 편람에서 뽑은 졸업소요학점·학과 전공과목·교양 목록으로 이수 현황을 계산한다.

데이터(data/curriculum/, 개발할 때 편람 PDF에서 한 번 뽑아 넣음):

- ``requirements.json``: 2021~2026학년도 입학자의 단과대학(학과)별 졸업소요학점 구성표.
  값은 [최소, 최대]이고 최대가 None이면 '이상'이다. notes는 원문 합계가 맞지 않는 줄 표시.
- ``courses_2026.json``: 2026학년도 입학자 학과별 전공과목(교과목번호·이수구분·학년-학기·학점·트랙).
- ``general_courses.json``: 교양 교과목 목록(교양영역, 21~24학년도·17~20학년도 구분).
- ``department_curricula.json``: 입학년도·학과별 교육과정표(있으면 영역을 정확히 쓴다. 지금은 2023 스마트인프라공학과).

학과 교육과정표가 없는 해는 2026 전공과목표의 이수구분으로 영역을 '추정'하고 화면에 그렇게 알린다.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from timetable import config
from timetable.gpa import GradeRecord
from timetable.models import Category, Course

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / config.CURRICULUM_DIR_NAME

AREA_LABELS: dict[str, str] = {
    "기초교양필수": "기초교양 필수", "기초교양선택": "기초교양 선택", "균형교양": "균형교양",
    "소양교양필수": "소양교양 필수", "소양교양선택": "소양교양 선택", "교양기타": "교양(그 밖)",
    "전공필수": "전공필수", "전공선택": "전공선택", "전공기초": "전공기초", "콜라주": "콜라주", "전공핵심": "전공핵심",
    "전공심화": "전공심화", "교직": "교직", "일반선택": "일반선택(융합탐색)", "공유대학": "공유대학·연계전공",
}
TOTAL_LABELS = {"교양계": "교양 합계", "최소전공인정": "최소전공인정학점", "전공계": "전공 합계", "졸업": "졸업 학점"}
GENERAL_PARTS = ("기초교양필수", "기초교양선택", "균형교양", "소양교양필수", "소양교양선택", "교양기타")
MINIMUM_PARTS = ("전공필수", "전공선택", "전공기초", "콜라주", "전공핵심")
MAJOR_PARTS = (*MINIMUM_PARTS, "전공심화")
OTHER_PARTS = ("교직", "일반선택", "공유대학")
_MARKS = re.compile(r"\(\d영역\)|\(필수\)|[#*◆☆\s·・]")


def norm_name(name: str) -> str:
    """과목명 비교용 키(띄어쓰기·표시 기호·로마 숫자 모양 차이를 없앰)."""
    key = _MARKS.sub("", name or "")
    return key.replace("Ⅰ", "I").replace("Ⅱ", "II").replace("Ⅲ", "III").replace("Ⅳ", "IV").lower()


def _range(value: Sequence[int | None] | None) -> tuple[int, int | None] | None:
    if not value:
        return None
    return (int(value[0]), None if value[1] is None else int(value[1]))


# ---------------------------------------------------------------------------
# 졸업소요학점
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Requirement:
    """한 입학년도·학과(전공)·구분의 졸업소요학점."""

    year: int
    college: str
    name: str
    dept: str | None  # 2026 학과 목록의 이름(전공과목표를 찾을 때 씀). 연계전공 등은 None
    variant: str  # 단일전공, 복수전공(DSC), 교직과정, 편입 … (없으면 "")
    values: Mapping[str, tuple[int, int | None]]
    notes: tuple[str, ...] = ()
    page: int = 0

    @property
    def key(self) -> str:
        """저장용 식별자."""
        return f"{self.year}|{self.name}|{self.variant}"

    @property
    def label(self) -> str:
        """선택 목록 라벨."""
        return self.name + (f" · {self.variant}" if self.variant else "")

    @property
    def structure(self) -> str:
        """'2026'(전공필수·전공선택) 또는 '2021'(전공기초·콜라주·전공핵심) 체계."""
        return "2026" if "전공필수" in self.values or "전공선택" in self.values else "2021"

    def areas(self) -> list[str]:
        """이 요건에서 쓰는 영역(성적 기록에 고를 수 있는 값)."""
        found = [a for a in AREA_LABELS if a in self.values]
        if "교양계" in self.values and "교양기타" not in found:
            found.insert(len([a for a in found if a in GENERAL_PARTS]), "교양기타")
        if "일반선택" not in found:
            found.append("일반선택")
        return found


@lru_cache(maxsize=1)
def load_requirements() -> tuple[Requirement, ...]:
    """편람에서 뽑은 졸업소요학점 전체."""
    data = json.loads((DATA_DIR / "requirements.json").read_text(encoding="utf-8"))
    rows = []
    for row in data["rows"]:
        values = {k: v for k, v in ((k, _range(v)) for k, v in row["values"].items()) if v is not None}
        rows.append(Requirement(row["year"], row["college"] or "", row["name"], row.get("dept"), row.get("variant", ""),
                                values, tuple(row.get("notes") or ()), row.get("page", 0)))
    return tuple(rows)


def with_overrides(requirement: Requirement, overrides: Mapping[str, Sequence[int | None]]) -> Requirement:
    """직접 고친 값을 반영한 요건(편람 추출값과 다를 때)."""
    if not overrides:
        return requirement
    values = dict(requirement.values)
    for key, value in overrides.items():
        if value is None or value[0] is None:
            values.pop(key, None)
        else:
            values[key] = (int(value[0]), None if value[1] is None else int(value[1]))
    return replace(requirement, values=values, notes=requirement.notes + ("직접 고친 값이 반영됨",))


def requirement_years() -> list[int]:
    """데이터가 있는 입학년도(최근부터)."""
    return sorted({r.year for r in load_requirements()}, reverse=True)


def requirements_for(year: int) -> list[Requirement]:
    """입학년도의 학과(전공)·구분 목록(단과대학·이름 순)."""
    return sorted((r for r in load_requirements() if r.year == year), key=lambda r: (r.college, r.name, r.variant))


def find_requirement(key: str | None) -> Requirement | None:
    """저장한 식별자로 찾기."""
    return next((r for r in load_requirements() if r.key == key), None) if key else None


# ---------------------------------------------------------------------------
# 학과 교육과정(전공과목표)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CurriculumCourse:
    """교육과정표의 과목 하나."""

    code: str
    name: str
    area: str  # 졸업 요건 영역(AREA_LABELS의 키)
    year: int | None
    term: int | None
    credits: float | None
    required: bool = False  # 반드시 이수
    track: str = ""
    note: str = ""

    @property
    def alternatives(self) -> tuple[str, ...]:
        """'A or B'처럼 고를 수 있는 이름들(비교 키)."""
        name = self.name
        if " or " in name:
            head = re.sub(r"\s*[ⅠⅡI]+\s*or\s*[ⅠⅡI]+\s*$", "", name)
            if head != name:  # "Communication in English(L&R) Ⅰ or Ⅱ"
                return (norm_name(head + "Ⅰ"), norm_name(head + "Ⅱ"))
            return tuple(norm_name(part) for part in name.split(" or "))
        return (norm_name(name),)

    @property
    def when(self) -> str:
        """권장 학년-학기."""
        return f"{self.year}-{self.term}" if self.year and self.term else ""


@dataclass(frozen=True)
class Curriculum:
    """한 학과·입학년도의 교육과정표."""

    dept: str
    year: int
    source: str
    courses: tuple[CurriculumCourse, ...]
    exact: bool  # 그 해 교육과정표면 True, 2026 과목표로 추정했으면 False
    notes: tuple[str, ...] = ()

    def find(self, code: str = "", name: str = "") -> CurriculumCourse | None:
        """과목코드(우선)나 이름으로 찾기."""
        if code:
            for course in self.courses:
                if course.code == code:
                    return course
        key = norm_name(name)
        if key:
            for course in self.courses:
                if key in course.alternatives:
                    return course
        return None


@lru_cache(maxsize=1)
def _base_courses() -> dict:
    return json.loads((DATA_DIR / f"courses_{config.CURRICULUM_BASE_YEAR}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _exact_curricula() -> dict:
    path = DATA_DIR / config.CURRICULUM_EXACT_FILE
    return json.loads(path.read_text(encoding="utf-8"))["curricula"] if path.exists() else {}


def base_departments() -> list[str]:
    """2026 전공과목표가 있는 학과."""
    return list(_base_courses()["departments"])


def _kind_to_area(kind: str, structure: str) -> str:
    """2026 과목표의 이수구분 → 졸업 요건 영역."""
    if "심화" in kind and "공통" not in kind:
        return "전공심화"
    if kind.startswith("전공필수") or kind in ("필수", "전공기초"):
        return "전공필수" if structure == "2026" else "전공기초"
    if kind == "콜라주":
        return "콜라주"
    if kind == "전공핵심":
        return "전공선택" if structure == "2026" else "전공핵심"
    return "전공선택" if structure == "2026" else "전공핵심"


def load_curriculum(requirement: Requirement) -> Curriculum | None:
    """요건에 맞는 교육과정표. 그 해 파일이 있으면 그것을, 없으면 2026 전공과목표로 추정한다."""
    dept = requirement.dept or requirement.name
    data = _exact_curricula().get(f"{requirement.year}|{dept}")
    if data is not None:
        courses = tuple(
            CurriculumCourse(c["code"], c["name"], c["kind"], c.get("year"), c.get("term"), c.get("credits"),
                             bool(c.get("required")), c.get("sw", ""), c.get("note", ""))
            for c in data["courses"]
        )
        return Curriculum(dept, requirement.year, data["source"], courses, True, tuple(data.get("notes", ())))
    base = _base_courses()["departments"].get(dept)
    if base is None:
        return None
    structure = requirement.structure
    courses = tuple(
        CurriculumCourse(c["code"], c["name"], _kind_to_area(c["kind"], structure), c.get("year"), c.get("term"),
                         c.get("credits"), c["kind"].startswith("전공필수"), c.get("track", ""), c.get("note", ""))
        for c in base["courses"]
    )
    exact = requirement.year == config.CURRICULUM_BASE_YEAR
    source = f"{config.CURRICULUM_BASE_YEAR}학년도 적용 교육과정 편람 '{dept} 전공과목 현황'"
    notes = () if exact else (
        f"{requirement.year}학년도 입학자 교육과정표가 없어 {config.CURRICULUM_BASE_YEAR}학년도 전공과목표로 영역을 추정했습니다. "
        "학과 교육과정표와 다른 과목은 성적 기록의 '졸업 영역'에서 직접 고쳐 주세요.",
    )
    return Curriculum(dept, requirement.year, source, courses, exact, notes)


def area_kind(area: str) -> str:
    """졸업 요건 영역 → 학점 계산기의 구분(전공·교양·기타)."""
    major, general, other = config.GPA_KINDS
    if area in MAJOR_PARTS:
        return major
    return general if area in GENERAL_PARTS else other


def records_for_courses(
    courses: Sequence[CurriculumCourse], semester: str, grade: str, existing: Sequence[GradeRecord],
    catalog: Mapping[str, Course],
) -> tuple[list[GradeRecord], list[str]]:
    """교육과정표에서 체크한 과목 → 학점 계산기 기록(과목코드·졸업 영역까지 채움).

    이미 기록에 있는 과목(과목코드나 과목명이 같음)은 건너뛴다. 교육과정표에 학점이 없으면 이번 학기 개설강좌의
    학점을, 그것도 없으면 0학점으로 넣고 알려 준다. 반환: (새 기록, 안내).
    """
    have_codes = {r.code for r in existing if r.code}
    have_names = {norm_name(r.name) for r in existing if r.name}
    new: list[GradeRecord] = []
    notes: list[str] = []
    for course in courses:
        label = course.name or course.code
        names = {a for a in course.alternatives if a}
        if (course.code and course.code in have_codes) or have_names & names:
            notes.append(f"{label}: 이미 학점 계산기에 있어 건너뛰었습니다.")
            continue
        credits = course.credits
        if credits is None and course.code in catalog:
            credits = catalog[course.code].credits
        if credits is None:
            credits = 0.0
            notes.append(f"{label}: 교육과정표에 학점이 없어 0학점으로 넣었습니다. 학점 계산기에서 고쳐 주세요.")
        area = course.area if course.area in config.GRADUATION_AREAS else ""
        new.append(GradeRecord(semester, label, float(credits), grade, area_kind(course.area), code=course.code, area=area))
        if course.code:
            have_codes.add(course.code)
        have_names.update(names)
    return new, notes


# ---------------------------------------------------------------------------
# 교양 목록
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GeneralCourse:
    """교양 교과목 목록의 과목 하나."""

    code: str
    name: str
    credits: float | None
    curriculum: str  # 기초교양 / 균형교양 (2025학년도~)
    area: str  # 사고와표현, 기초학문, A영역 …
    class_21_24: str  # 기초교양필수, 기초교양선택, 균형교양제3영역, 소양교양선택 …
    class_17_20: str


@lru_cache(maxsize=1)
def load_general() -> dict[str, GeneralCourse]:
    """교양 목록(과목코드 → 과목)."""
    data = json.loads((DATA_DIR / "general_courses.json").read_text(encoding="utf-8"))
    return {
        c["code"]: GeneralCourse(c["code"], c["name"], c.get("credits"), c.get("curriculum", ""), c.get("area", ""),
                                 c.get("class_21_24", ""), c.get("class_17_20", ""))
        for c in data["courses"]
    }


@lru_cache(maxsize=1)
def _general_by_name() -> dict[str, GeneralCourse]:
    return {norm_name(c.name): c for c in load_general().values()}


def general_area(course: GeneralCourse, admission_year: int) -> str:
    """교양 과목의 졸업 요건 영역(입학년도 기준)."""
    if admission_year >= config.GENERAL_AREA_RULE_YEAR:
        if course.curriculum.startswith("기초교양"):
            return "기초교양필수" if course.area in config.BASIC_REQUIRED_AREAS else "기초교양선택"
        if course.curriculum.startswith("균형교양"):
            return "균형교양"
        return "교양기타"
    label = course.class_21_24
    for prefix, area in (("기초교양필수", "기초교양필수"), ("기초교양선택", "기초교양선택"), ("균형교양", "균형교양"),
                         ("소양교양필수", "소양교양필수"), ("소양교양선택", "소양교양선택")):
        if label.startswith(prefix):
            return area
    return "교양기타"


# ---------------------------------------------------------------------------
# 영역 자동 분류
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AreaGuess:
    """자동 분류 결과."""

    area: str
    reason: str
    estimated: bool = False  # 학과 교육과정표가 없어 추정한 것


def suggest_area(
    code: str,
    name: str,
    requirement: Requirement,
    curriculum: Curriculum | None,
    catalog: Mapping[str, Course] | None = None,
) -> AreaGuess:
    """과목 하나의 졸업 요건 영역을 고른다: 학과 교육과정표 → 교양 목록 → 개설강좌 이수구분 → 일반선택."""
    allowed = set(requirement.areas())

    def fit(area: str) -> str:
        if area in allowed:
            return area
        if area in GENERAL_PARTS:
            return "교양기타" if "교양기타" in allowed else "일반선택"
        if area in MAJOR_PARTS:  # 체계가 다른 해(전공필수 ↔ 전공기초)
            mapping = {"전공필수": "전공기초", "전공기초": "전공필수", "전공선택": "전공핵심", "전공핵심": "전공선택"}
            other = mapping.get(area)
            return other if other in allowed else ("전공심화" if "전공심화" in allowed else "일반선택")
        return "일반선택"

    if curriculum is not None:
        found = curriculum.find(code, name)
        if found is not None:
            return AreaGuess(fit(found.area), f"{curriculum.year}학년도 교육과정표", not curriculum.exact)
    general = load_general().get(code) if code else None
    if general is None and name:
        general = _general_by_name().get(norm_name(name))
    if general is not None:
        return AreaGuess(fit(general_area(general, requirement.year)), "교양 교과목 목록")
    course = (catalog or {}).get(code) if code else None
    if course is not None:
        if course.category is Category.GENERAL:
            return AreaGuess(fit("교양기타"), "개설강좌 이수구분(교양)", True)
        if course.category is Category.MAJOR and curriculum is not None and course.dept == curriculum.dept:
            return AreaGuess(fit("전공선택"), "개설강좌 이수구분(전공)", True)
    return AreaGuess("일반선택", "교육과정표·교양 목록에 없음(타 학과 전공 등)", True)


# ---------------------------------------------------------------------------
# 이수 현황
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AuditRow:
    """영역 한 줄."""

    key: str
    label: str
    low: int | None
    high: int | None
    earned: float
    planned: float
    total: bool = False  # 합계 줄

    @property
    def shortage(self) -> float:
        """최소 학점까지 남은 학점(예정 포함 전)."""
        return max(0.0, (self.low or 0) - self.earned)

    @property
    def status(self) -> str:
        """충족 / 예정 포함 충족 / 부족 n학점 / 상한 초과."""
        if self.low is None:
            return "-"
        if self.high is not None and self.earned > self.high:
            return f"상한 초과 {self.earned - self.high:g}학점"
        if self.earned >= self.low:
            return "충족"
        if self.earned + self.planned >= self.low:
            return "예정 포함 충족"
        return f"부족 {self.low - self.earned - self.planned:g}학점"


@dataclass
class AuditResult:
    """이수 현황 전체."""

    rows: list[AuditRow]
    assigned: list[tuple[GradeRecord, AreaGuess | None]]  # (기록, 자동 분류(직접 고른 기록은 None))
    missing_required: list[CurriculumCourse] = field(default_factory=list)
    graduation_earned: float = 0.0
    graduation_planned: float = 0.0
    graduation_low: int = 0

    @property
    def remaining(self) -> float:
        """졸업까지 남은 학점(예정 제외)."""
        return max(0.0, self.graduation_low - self.graduation_earned)


def _earned(record: GradeRecord) -> bool:
    return bool(record.grade) and record.grade not in config.FAILING_GRADES and record.grade not in config.NO_CREDIT_GRADES


def audit(
    records: Iterable[GradeRecord],
    requirement: Requirement,
    curriculum: Curriculum | None = None,
    catalog: Mapping[str, Course] | None = None,
    planned: Iterable[Course] = (),
) -> AuditResult:
    """성적 기록(+ 수강 예정 강좌)으로 영역별 이수 현황을 계산한다.

    - 성적이 있고 F·NP·U가 아닌 기록은 '이수', 성적이 빈 기록과 planned 강좌는 '예정'.
    - '계산 포함'을 끈 기록(재이수 전 성적 등)은 빼고, 기록에 영역이 없으면 suggest_area로 고른다.
    - 졸업 학점: 교양이 교양 합계 기준을 넘긴 학점은 일반선택으로 최대 3학점까지만 인정한다.
    """
    earned: dict[str, float] = {}
    pending: dict[str, float] = {}
    assigned: list[tuple[GradeRecord, AreaGuess | None]] = []
    taken_codes: set[str] = set()
    taken_names: set[str] = set()
    for record in records:
        if not record.include:
            continue
        guess = None
        area = record.area
        if area not in requirement.areas():
            guess = suggest_area(record.code, record.name, requirement, curriculum, catalog)
            area = guess.area
        assigned.append((record, guess))
        if _earned(record):
            earned[area] = earned.get(area, 0.0) + record.credits
        elif not record.grade:
            pending[area] = pending.get(area, 0.0) + record.credits
        if record.grade not in config.FAILING_GRADES and record.grade not in config.NO_CREDIT_GRADES:
            if record.code:
                taken_codes.add(record.code)
            taken_names.add(norm_name(record.name))
    for course in planned:
        guess = suggest_area(course.code, course.name, requirement, curriculum, catalog)
        pending[guess.area] = pending.get(guess.area, 0.0) + course.credits
        if course.code:
            taken_codes.add(course.code)
        taken_names.add(norm_name(course.name))

    def total(keys: Iterable[str], source: Mapping[str, float]) -> float:
        return sum(source.get(k, 0.0) for k in keys)

    rows: list[AuditRow] = []

    def add(key: str, value_earned: float, value_planned: float, is_total: bool = False) -> None:
        low, high = requirement.values.get(key, (None, None))
        label = AREA_LABELS.get(key) or TOTAL_LABELS.get(key, key)
        rows.append(AuditRow(key, label, low, high, value_earned, value_planned, is_total))

    areas = requirement.areas()
    for key in [a for a in areas if a in GENERAL_PARTS]:
        add(key, earned.get(key, 0.0), pending.get(key, 0.0))
    general_earned, general_planned = total(GENERAL_PARTS, earned), total(GENERAL_PARTS, pending)
    add("교양계", general_earned, general_planned, True)
    minimum = [a for a in areas if a in MINIMUM_PARTS]
    for key in minimum:
        add(key, earned.get(key, 0.0), pending.get(key, 0.0))
    if "최소전공인정" in requirement.values:
        add("최소전공인정", total(minimum, earned), total(minimum, pending), True)
    if "전공심화" in areas:
        add("전공심화", earned.get("전공심화", 0.0), pending.get("전공심화", 0.0))
    major_earned, major_planned = total(MAJOR_PARTS, earned), total(MAJOR_PARTS, pending)
    add("전공계", major_earned, major_planned, True)
    for key in [a for a in areas if a in OTHER_PARTS]:
        add(key, earned.get(key, 0.0), pending.get(key, 0.0))

    general_low = requirement.values.get("교양계", (0, None))[0]
    cap = general_low + config.GENERAL_EXCESS_TO_ELECTIVE if general_low else None

    def countable(general: float, rest: float) -> float:
        return (min(general, cap) if cap is not None else general) + rest

    grad_earned = countable(general_earned, major_earned + total(OTHER_PARTS, earned))
    grad_all = countable(general_earned + general_planned,
                         major_earned + major_planned + total(OTHER_PARTS, earned) + total(OTHER_PARTS, pending))
    add("졸업", grad_earned, grad_all - grad_earned, True)

    missing = [
        c for c in (curriculum.courses if curriculum else ())
        if c.required and not (c.code and c.code in taken_codes) and not (set(c.alternatives) & taken_names)
    ]
    return AuditResult(rows, assigned, missing, grad_earned, grad_all - grad_earned,
                       requirement.values.get("졸업", (0, None))[0])
