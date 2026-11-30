"""테스트용 Course 생성 도우미."""

from __future__ import annotations

from typing import Iterable

from timetable.filters import CourseGroup
from timetable.models import Category, Course, TimeStatus, slots_to_mask

MON, TUE, WED, THU, FRI, SAT = range(6)


def make_course(
    code: str,
    section: str = "01",
    credits: float = 3,
    category: Category = Category.MAJOR,
    slots: Iterable[tuple[int, int]] = (),
    *,
    dept: str = "컴퓨터공학과",
    grade: Iterable[int] = (),
    campus: str = "",
    day_night: str = "주간",
    status: TimeStatus | None = None,
    name: str | None = None,
) -> Course:
    """간단한 Course. slots가 비면 기본 상태는 원격(ONLINE)."""
    slot_set = frozenset(slots)
    if status is None:
        status = TimeStatus.SCHEDULED if slot_set else TimeStatus.ONLINE
    return Course(
        code=code,
        section=section,
        name=name or code,
        credits=float(credits),
        category=category,
        category_raw=category.value,
        dept=dept,
        grade=frozenset(grade),
        professor="교수",
        slots=slot_set,
        time_mask=slots_to_mask(slot_set),
        is_online=status is not TimeStatus.SCHEDULED,
        raw_time="",
        time_status=status,
        remote=status is TimeStatus.ONLINE,
        campus=campus,
        day_night=day_night,
    )


def block(day: int, first: int, last: int) -> set[tuple[int, int]]:
    """한 요일의 연속 교시 칸."""
    return {(day, p) for p in range(first, last + 1)}


def group(*sections: Course, required: bool = False) -> CourseGroup:
    """분반들로 그룹을 만든다(모두 같은 과목코드여야 함)."""
    assert len({c.code for c in sections}) == 1
    return CourseGroup(sections[0].code, tuple(sections), required, len(sections))
