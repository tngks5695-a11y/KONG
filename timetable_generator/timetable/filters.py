"""탐색 전 사전 필터.

적용 순서와 규칙 (필수 과목은 ①~③을 건너뛰고 ④만 적용):

① 제외 과목·기이수 과목 제거
② 학과·학년·이수구분: 선택 학과의 전공(대상학년이 내 학년이거나 '전체'/빈 값) + 교양 전체.
   일반선택·교직 등(OTHER)은 기본 제외(``include_other``).
③ 캠퍼스·주야·시간 상태:
   - 캠퍼스: 기본은 선택 학과 전공이 열리는 캠퍼스 + "공통"(``campuses=None``이면 자동).
   - 야간: 선택 학과 전공의 절반 이상이 야간이면 포함, 아니면 제외(``include_night=None``이면 자동).
   - 시간 없는 강좌: 원격은 기본 포함, '시간 없음'·'미정'은 기본 제외(현장실습·학점교류 등).
④ 공강 요일·기피 교시에 한 칸이라도 걸리는 분반 제거. 분반 지정이 있으면 그 분반만 남김.
⑤ 타대학(OCU, 과목명 "(타)…")은 학기당 1과목(3학점)까지: 필수로 넣은 OCU가 있으면 나머지 OCU를
   빼고, 없으면 OCU들을 한 그룹으로 묶는다.

필터 뒤 과목코드별로 묶어 ``CourseGroup``을 만들고, 그룹별 남은 분반 수를 로그로 남긴다.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

import pandas as pd

from timetable import config
from timetable.models import Category, Course, TimeStatus, slot_bit

logger = logging.getLogger(__name__)

REASON_EXCLUDED = "제외 과목"
REASON_COMPLETED = "기이수 과목"
REASON_DEPT = "다른 학과 전공"
REASON_GRADE = "대상학년 아님"
REASON_GENERAL = "교양 제외"
REASON_OTHER = "일반선택·교직 등"
REASON_CAMPUS = "다른 캠퍼스"
REASON_NIGHT = "야간 강좌"
REASON_REMOTE = "원격 강좌 제외"
REASON_NO_TIME = "시간 없음·미정"
REASON_FREE_DAY = "공강 요일"
REASON_AVOID_PERIOD = "기피 교시"
REASON_BLOCKED = "비울 시간"
REASON_PINNED = "지정 분반 아님"
REASON_AREA = "교양영역 아님"
REASON_OCU = "타대학(OCU) 학점 한도"


@dataclass(frozen=True)
class FilterOptions:
    """사전 필터 조건.

    Attributes:
        departments: 내 학과(개설학과 값). 비어 있으면 학과로 거르지 않는다.
        grades: 내 학년. 비어 있으면 학년으로 거르지 않는다. 전공에만 적용한다
            (실제 데이터의 교양은 모두 대상학년 '전체').
        campuses: 허용 캠퍼스. None이면 자동(선택 학과 전공의 캠퍼스 + 공통).
        include_general: 교양 포함.
        include_other: 일반선택·교직 등(OTHER) 포함.
        include_night: 야간 강좌 포함. None이면 자동.
        include_remote: 시간 없는 원격 강좌 포함.
        include_no_time: '시간 없음'·'미정' 강좌 포함.
        free_days: 공강 요일(day_index).
        avoid_periods: 기피 교시 번호(모든 요일).
        blocked_slots: 요일별로 비울 칸(day_index, 교시). 알바·동아리처럼 특정 요일의 일부 시간만 막을 때.
        excluded_codes: 제외 과목코드.
        completed_codes: 기이수 과목코드.
        required_codes: 필수 과목코드(반드시 포함).
        pinned_sections: 과목코드 → 허용 분반. 여기 있는 과목도 필수로 본다.
        general_areas: 교양영역 필터. 주면 이 영역의 교양만 남긴다(영역을 모르는 교양은 제외).
        extra_codes: 학과·학년·이수구분·캠퍼스 등(①~③)을 건너뛰고 항상 후보로 넣을 과목코드
            (필수는 아님). 직접 추가한 강좌에 쓴다.
    """

    departments: frozenset[str] = frozenset()
    grades: frozenset[int] = frozenset()
    campuses: frozenset[str] | None = None
    include_general: bool = True
    include_other: bool = False
    include_night: bool | None = None
    include_remote: bool = True
    include_no_time: bool = False
    free_days: frozenset[int] = frozenset()
    avoid_periods: frozenset[int] = frozenset()
    blocked_slots: frozenset[tuple[int, int]] = frozenset()
    excluded_codes: frozenset[str] = frozenset()
    completed_codes: frozenset[str] = frozenset()
    required_codes: frozenset[str] = frozenset()
    pinned_sections: Mapping[str, frozenset[str]] = field(default_factory=dict)
    general_areas: frozenset[str] | None = None
    extra_codes: frozenset[str] = frozenset()

    @property
    def all_required(self) -> frozenset[str]:
        """필수 과목코드 전체(분반 지정 과목 포함)."""
        return self.required_codes | frozenset(self.pinned_sections)


@dataclass(frozen=True)
class CourseGroup:
    """같은 과목코드의 분반 묶음. 한 조합에는 그룹당 최대 1개 분반만 들어간다."""

    code: str
    sections: tuple[Course, ...]
    required: bool = False
    total_sections: int = 0  # 필터 전 분반 수

    @property
    def name(self) -> str:
        """과목명(첫 분반 기준)."""
        return self.sections[0].name

    @property
    def max_credits(self) -> float:
        """분반 중 최대 학점."""
        return max(c.credits for c in self.sections)

    @property
    def min_credits(self) -> float:
        """분반 중 최소 학점."""
        return min(c.credits for c in self.sections)


@dataclass(frozen=True)
class Removal:
    """필터에서 빠진 분반과 사유."""

    course: Course
    reason: str
    detail: str = ""


@dataclass
class FilterResult:
    """``apply_filters`` 결과."""

    groups: list[CourseGroup]
    removed: list[Removal]
    campuses: frozenset[str] | None
    include_night: bool
    problems: list[str] = field(default_factory=list)

    @property
    def required_groups(self) -> list[CourseGroup]:
        """필수 과목 그룹."""
        return [g for g in self.groups if g.required]

    @property
    def section_count(self) -> int:
        """남은 분반 수."""
        return sum(len(g.sections) for g in self.groups)

    def removed_counts(self) -> Counter[str]:
        """사유별 제거 분반 수."""
        return Counter(r.reason for r in self.removed)

    def group_table(self) -> pd.DataFrame:
        """그룹별 남은 분반 수 표(과목코드, 과목명, 학점, 남은/전체 분반, 필수)."""
        rows = [
            {
                "code": g.code,
                "name": g.name,
                "credits": g.max_credits,
                "category": g.sections[0].category.value,
                "remaining": len(g.sections),
                "total": g.total_sections,
                "required": g.required,
            }
            for g in self.groups
        ]
        columns = ["code", "name", "credits", "category", "remaining", "total", "required"]
        return pd.DataFrame(rows, columns=columns)


def blocked_mask(
    free_days: Iterable[int],
    avoid_periods: Iterable[int],
    min_period: int = config.MIN_PERIOD,
    max_period: int = config.MAX_PERIOD,
    slots: Iterable[tuple[int, int]] = (),
) -> int:
    """공강 요일 전체 칸 + 모든 요일의 기피 교시 칸 + 요일별로 비울 칸을 비트마스크로."""
    mask = 0
    periods = range(min_period, max_period + 1)
    for day in free_days:
        for period in periods:
            mask |= 1 << slot_bit(day, period, min_period, max_period)
    for period in avoid_periods:
        for day in range(len(config.DAYS)):
            mask |= 1 << slot_bit(day, period, min_period, max_period)
    for day, period in slots:
        if min_period <= period <= max_period:
            mask |= 1 << slot_bit(day, period, min_period, max_period)
    return mask


def resolve_campuses(courses: Iterable[Course], options: FilterOptions) -> frozenset[str] | None:
    """허용 캠퍼스를 정한다. 지정값이 있으면 그대로, 없으면 선택 학과 전공의 캠퍼스 + 공통.

    학과를 고르지 않았거나 학과 전공에 캠퍼스 정보가 없으면 None(캠퍼스로 거르지 않음).
    """
    if options.campuses is not None:
        return options.campuses
    if not options.departments:
        return None
    found = {
        c.campus
        for c in courses
        if c.category is Category.MAJOR and c.dept in options.departments and c.campus
    }
    return frozenset(found | config.COMMON_CAMPUSES) if found else None


def resolve_include_night(courses: Iterable[Course], options: FilterOptions) -> bool:
    """야간 포함 여부. 지정값이 있으면 그대로, 없으면 선택 학과 전공의 야간 비율로 판단."""
    if options.include_night is not None:
        return options.include_night
    majors = [c for c in courses if c.category is Category.MAJOR and c.dept in options.departments]
    if not majors:
        return False
    night = sum(1 for c in majors if c.day_night == config.NIGHT_LABEL)
    return night / len(majors) >= config.AUTO_NIGHT_RATIO


def _eligibility_reason(
    course: Course,
    options: FilterOptions,
    campuses: frozenset[str] | None,
    include_night: bool,
) -> str | None:
    """필수가 아닌 강좌의 ①~③ 규칙. 통과하면 None, 아니면 제거 사유."""
    if course.code in options.excluded_codes:
        return REASON_EXCLUDED
    if course.code in options.completed_codes:
        return REASON_COMPLETED
    if course.category is Category.MAJOR:
        if options.departments and course.dept not in options.departments:
            return REASON_DEPT
        if options.grades and course.grade and not course.grade & options.grades:
            return REASON_GRADE
    elif course.category is Category.GENERAL:
        if not options.include_general:
            return REASON_GENERAL
        if options.general_areas is not None and course.area not in options.general_areas:
            return REASON_AREA
    elif not options.include_other:
        return REASON_OTHER
    if campuses is not None and course.campus and course.campus not in campuses:
        return REASON_CAMPUS
    if not include_night and course.day_night == config.NIGHT_LABEL:
        return REASON_NIGHT
    if course.time_status is TimeStatus.ONLINE and not options.include_remote:
        return REASON_REMOTE
    if course.time_status in (TimeStatus.EMPTY, TimeStatus.TBA) and not options.include_no_time:
        return REASON_NO_TIME
    return None


def _time_reason(course: Course, blocked: int, options: FilterOptions) -> tuple[str, str] | None:
    """④ 공강 요일·기피 교시·비울 시간. 걸리면 (사유, 세부) 반환."""
    if not course.time_mask & blocked:
        return None
    days = sorted({d for d, _ in course.slots if d in options.free_days})
    if days:
        return REASON_FREE_DAY, ",".join(config.DAYS[d] for d in days)
    periods = sorted({p for _, p in course.slots if p in options.avoid_periods})
    if periods:
        return REASON_AVOID_PERIOD, ",".join(f"{p}교시" for p in periods)
    cells = sorted(set(course.slots) & options.blocked_slots)
    return REASON_BLOCKED, ",".join(f"{config.DAYS[d]}{p}" for d, p in cells)


def apply_filters(courses: Iterable[Course], options: FilterOptions) -> FilterResult:
    """강좌 목록에 사전 필터를 적용하고 과목코드별 그룹으로 묶는다."""
    courses = list(courses)
    campuses = resolve_campuses(courses, options)
    include_night = resolve_include_night(courses, options)
    blocked = blocked_mask(options.free_days, options.avoid_periods, slots=options.blocked_slots)
    required = options.all_required

    total_by_code = Counter(c.code for c in courses)
    kept: dict[str, list[Course]] = {}
    removed: list[Removal] = []
    problems: list[str] = []

    for course in courses:
        if course.code in required:
            pinned = options.pinned_sections.get(course.code)
            if pinned and course.section not in pinned:
                removed.append(Removal(course, REASON_PINNED))
                continue
        elif course.code not in options.extra_codes:
            reason = _eligibility_reason(course, options, campuses, include_night)
            if reason:
                removed.append(Removal(course, reason))
                continue
        time_reason = _time_reason(course, blocked, options)
        if time_reason:
            removed.append(Removal(course, *time_reason))
            continue
        kept.setdefault(course.code, []).append(course)

    for code in sorted(required):
        if code in (options.excluded_codes | options.completed_codes):
            problems.append(f"필수 과목 {code}: 제외·기이수 목록에도 있어 필수로 처리했습니다.")
        if code not in total_by_code:
            problems.append(f"필수 과목 {code}: 개설 강좌 목록에 없습니다(또는 강의시간 파싱 실패).")
            continue
        pinned = options.pinned_sections.get(code)
        if pinned:
            sections = {c.section for c in courses if c.code == code}
            for missing in sorted(pinned - sections):
                problems.append(f"필수 과목 {code}: 지정한 분반 {missing}이(가) 없습니다.")
        if code not in kept:
            reasons = Counter(r.reason for r in removed if r.course.code == code)
            detail = ", ".join(f"{k} {v}" for k, v in reasons.items())
            problems.append(f"필수 과목 {code}: 남은 분반이 없습니다({detail}).")

    _limit_ocu(kept, required, removed, problems, total_by_code)
    groups = [
        CourseGroup(code, tuple(sections), code in required, total_by_code[code])
        for code, sections in sorted(kept.items())
    ]
    result = FilterResult(groups, removed, campuses, include_night, problems)
    _log_result(result)
    return result


def _is_ocu(sections: Sequence[Course]) -> bool:
    return sections[0].name.startswith(config.OCU_NAME_PREFIX)


def _limit_ocu(
    kept: dict[str, list[Course]],
    required: frozenset[str],
    removed: list[Removal],
    problems: list[str],
    total_by_code: Counter[str],
) -> None:
    """OCU("(타)") 과목은 학기당 3학점(1과목)까지.

    - 필수로 넣은 OCU가 있으면 나머지 OCU는 뺀다(사유: REASON_OCU).
    - 없으면 필수가 아닌 OCU를 한 그룹으로 묶어 한 조합에 1과목만 들어가게 한다.
    """
    required_ocu = [code for code in sorted(kept) if code in required and _is_ocu(kept[code])]
    optional_ocu = [code for code in sorted(kept) if code not in required and _is_ocu(kept[code])]
    if required_ocu:
        for code in optional_ocu:
            removed.extend(Removal(c, REASON_OCU) for c in kept.pop(code))
        credits = sum(min(c.credits for c in kept[code]) for code in required_ocu)
        if credits > config.REG_OCU_MAX_CREDITS:
            problems.append(
                f"타대학(OCU) 과목은 학기당 {config.REG_OCU_MAX_CREDITS:g}학점까지인데 "
                f"필수로 {credits:g}학점({', '.join(required_ocu)})을 골랐습니다."
            )
    elif len(optional_ocu) > 1:
        kept[config.OCU_GROUP_CODE] = [c for code in optional_ocu for c in kept.pop(code)]
        total_by_code[config.OCU_GROUP_CODE] = len(kept[config.OCU_GROUP_CODE])


def _log_result(result: FilterResult) -> None:
    """필터 결과와 그룹별 남은 분반 수를 로그로 남긴다."""
    logger.info(
        "필터 결과: 그룹 %d개, 분반 %d개 남음 / 제거 %d개 %s (캠퍼스=%s, 야간 포함=%s)",
        len(result.groups),
        result.section_count,
        len(result.removed),
        dict(result.removed_counts()),
        sorted(result.campuses) if result.campuses is not None else "전체",
        result.include_night,
    )
    for group in result.groups:
        logger.info(
            "  %s %s: 분반 %d/%d%s",
            group.code,
            group.name,
            len(group.sections),
            group.total_sections,
            " (필수)" if group.required else "",
        )
    for problem in result.problems:
        logger.warning(problem)
