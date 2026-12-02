"""도메인 데이터 모델.

- ``Category``: 이수구분 정규화 값(전공/교양/기타). 원문은 ``Course.category_raw``에 유지한다.
- ``Course``: 분반 1개(=강좌 1개). 같은 ``code``의 분반들은 한 그룹이다.
- ``TimeStatus``: 강의시간 상태(시간 지정 / 원격 / 미정 / 시간 없음).
- 시간 비트마스크: 비트 위치 = ``day_index * PERIODS_PER_DAY + (period - MIN_PERIOD)``.
  MIN_PERIOD=1이면 요구사항의 ``day_index * MAX_PERIOD + (period - 1)``과 같다(config 참고).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Iterable

from timetable import config

Slot = tuple[int, int]
"""(day_index, period). day_index는 config.DAYS의 인덱스(0=월), period는 MIN_PERIOD부터."""


class Category(StrEnum):
    """이수구분 정규화 값."""

    MAJOR = config.CATEGORY_MAJOR
    GENERAL = config.CATEGORY_GENERAL
    OTHER = config.CATEGORY_OTHER


class TimeStatus(StrEnum):
    """강의시간 상태. SCHEDULED가 아니면 slots가 비고 is_online=True다."""

    SCHEDULED = "시간 지정"
    ONLINE = "원격"  # 강의시간 칸이 "원격"/"온라인" 등이거나, 비어 있고 원격 표시(Y)가 있음
    TBA = "미정"  # "미정", "TBA" 등
    EMPTY = "시간 없음"  # 빈 칸(현장실습·학점교류 등 시간이 없는 강좌)


def slot_bit(
    day_index: int,
    period: int,
    min_period: int = config.MIN_PERIOD,
    max_period: int = config.MAX_PERIOD,
) -> int:
    """(요일, 교시) 한 칸의 비트 위치를 돌려준다.

    Raises:
        ValueError: 요일·교시가 지원 범위를 벗어난 경우.
    """
    if not 0 <= day_index < len(config.DAYS):
        raise ValueError(f"day_index 범위 밖: {day_index}")
    if not min_period <= period <= max_period:
        raise ValueError(f"교시 범위 밖: {period} ({min_period}..{max_period})")
    return day_index * (max_period - min_period + 1) + (period - min_period)


def slots_to_mask(
    slots: Iterable[Slot],
    min_period: int = config.MIN_PERIOD,
    max_period: int = config.MAX_PERIOD,
) -> int:
    """슬롯 집합을 정수 비트마스크로 바꾼다."""
    mask = 0
    for day_index, period in slots:
        mask |= 1 << slot_bit(day_index, period, min_period, max_period)
    return mask


def mask_to_slots(
    mask: int,
    min_period: int = config.MIN_PERIOD,
    max_period: int = config.MAX_PERIOD,
) -> frozenset[Slot]:
    """비트마스크를 슬롯 집합으로 되돌린다(slots_to_mask의 역함수)."""
    per_day = max_period - min_period + 1
    slots: set[Slot] = set()
    bit = 0
    while mask:
        if mask & 1:
            slots.add((bit // per_day, bit % per_day + min_period))
        mask >>= 1
        bit += 1
    return frozenset(slots)


@dataclass(frozen=True, slots=True)
class Course:
    """개설 강좌(분반) 하나.

    Attributes:
        code: 과목코드. 같은 코드의 분반들이 한 그룹을 이룬다.
        section: 분반 문자열(숫자면 0 채움, 예: "01").
        name: 과목명.
        credits: 학점(0.5 단위 가능하므로 float).
        category: 정규화된 이수구분.
        category_raw: 원본 이수구분 문자열.
        dept: 개설학과.
        grade: 대상학년 집합. 빈 집합이면 '전체 학년'.
        professor: 담당교수.
        slots: 수업 칸 집합 (day_index, period).
        time_mask: ``slots``의 비트마스크.
        is_online: 수업 칸이 없는 강좌(원격·미정·시간 없음). 충돌 검사에서 빼고 따로 표시한다.
        raw_time: 원본 강의시간 문자열.
        room: 강의실(강의시간 문자열에서 분리한 것 포함).
        source_row: 원본 엑셀 행 번호(1부터). 리포트용.
        time_status: 강의시간 상태(TimeStatus). is_online = (time_status != SCHEDULED).
        remote: 원격 강의 표시(Y/N 컬럼·수업방식·강의시간 문구). 시간이 지정된 원격 강의는
            slots를 유지한다(실시간 수업이면 그 시간에 다른 수업을 들을 수 없으므로).
        campus: 개설 캠퍼스.
        day_night: 주야 구분 원문(주간/야간).
        curriculum: 교육과정구분 원문(예: 균형교양선택, 전공핵심).
        notes: 수강참고사항 원문(수강 제한 안내 등).
        source: 출처(파일명 · 시트명 또는 표 번호).
        area: 교양영역(교양 편성표에서 찾은 값, 없으면 "").
        conflict_mask: 같은 요일에 실제 시각이 겹치는 교시까지 넓힌 마스크(None이면 time_mask).
            예: 토 10교시(13:00-13:45)는 토 5교시(13:00-13:50)와 겹친다. 충돌은 한쪽의 clash_mask와
            다른 쪽의 time_mask로 판정한다(clash_mask는 상대가 차지하면 겹치는 교시를 모두 포함).
    """

    code: str
    section: str
    name: str
    credits: float
    category: Category
    category_raw: str
    dept: str
    grade: frozenset[int]
    professor: str
    slots: frozenset[Slot]
    time_mask: int
    is_online: bool
    raw_time: str
    room: str = ""
    source_row: int = 0
    grade_raw: str = field(default="", compare=False)
    time_status: TimeStatus = TimeStatus.SCHEDULED
    remote: bool = False
    campus: str = ""
    day_night: str = ""
    curriculum: str = ""
    notes: str = field(default="", compare=False)
    conflict_mask: int | None = field(default=None, compare=False)
    source: str = field(default="", compare=False)  # 어느 파일·시트·표에서 왔는지
    area: str = ""  # 교양영역(교양 편성표를 올렸을 때). 예: "A(인간사회문학역사)"

    @property
    def key(self) -> tuple[str, str]:
        """강좌 고유 키 (과목코드, 분반)."""
        return (self.code, self.section)

    @property
    def group(self) -> str:
        """그룹 키(과목코드). 한 조합에 그룹당 최대 1개만 들어간다."""
        return self.code

    @property
    def is_major(self) -> bool:
        """전공 과목 여부."""
        return self.category is Category.MAJOR

    @property
    def is_general(self) -> bool:
        """교양 과목 여부."""
        return self.category is Category.GENERAL

    @property
    def clash_mask(self) -> int:
        """시간 충돌 검사용 마스크(실제 시각이 겹치는 같은 요일 교시 포함)."""
        return self.time_mask if self.conflict_mask is None else self.conflict_mask

    def conflicts_with(self, other: "Course") -> bool:
        """두 강좌의 수업 시간이 실제로 겹치는지(같은 요일 다른 교시라도 시각이 겹치면 충돌)."""
        return (self.clash_mask & other.time_mask) != 0
