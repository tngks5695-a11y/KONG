"""공강 추출: 시간표에서 비어 있는 시간 찾기, 여러 시간표가 함께 비는 시간 찾기."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import pandas as pd

from timetable import config
from timetable.config import DEFAULT_PERIOD_SCHEDULE, PeriodSchedule
from timetable.models import Course, Slot, mask_to_slots

KIND_FULL = "하루 종일"
KIND_BEFORE = "첫 수업 전"
KIND_BETWEEN = "수업 사이"
KIND_AFTER = "마지막 수업 후"


@dataclass(frozen=True)
class FreeBlock:
    """같은 요일에 이어서 비어 있는 교시 구간."""

    day: int
    start: int
    end: int
    kind: str

    @property
    def length(self) -> int:
        """교시 수."""
        return self.end - self.start + 1

    @property
    def slots(self) -> list[Slot]:
        """구간의 칸."""
        return [(self.day, p) for p in range(self.start, self.end + 1)]


def busy_periods(courses: Iterable[Course]) -> dict[int, set[int]]:
    """요일별로 수업이 있는 교시. 토요일 야간처럼 실제 시각이 겹치는 교시도 바쁜 것으로 본다."""
    mask = 0
    for course in courses:
        mask |= course.clash_mask
    busy: dict[int, set[int]] = {}
    for day, period in mask_to_slots(mask):
        busy.setdefault(day, set()).add(period)
    return busy


def free_blocks(
    courses: Iterable[Course],
    days: Iterable[int] = range(config.FREE_DEFAULT_DAYS),
    first: int = config.FREE_DEFAULT_FIRST,
    last: int = config.FREE_DEFAULT_LAST,
) -> list[FreeBlock]:
    """요일·교시 범위 안의 빈 구간.

    종류: 그날 수업이 없으면 '하루 종일', 첫 수업보다 앞이면 '첫 수업 전', 수업과 수업 사이면
    '수업 사이'(우주공강), 마지막 수업 뒤면 '마지막 수업 후'. 원격 등 수업 칸이 없는 강좌는 보지 않는다.
    """
    if first > last:
        raise ValueError("교시 범위가 잘못됐습니다.")
    busy = busy_periods(courses)
    blocks: list[FreeBlock] = []
    for day in days:
        taken = busy.get(day, set())
        start = None
        for period in range(first, last + 2):
            free = period <= last and period not in taken
            if free and start is None:
                start = period
            elif not free and start is not None:
                end = period - 1
                if not taken:
                    kind = KIND_FULL
                elif end < min(taken):
                    kind = KIND_BEFORE
                elif start > max(taken):
                    kind = KIND_AFTER
                else:
                    kind = KIND_BETWEEN
                blocks.append(FreeBlock(day, start, end, kind))
                start = None
    return blocks


def common_free_blocks(
    timetables: Sequence[Sequence[Course]],
    days: Iterable[int] = range(config.FREE_DEFAULT_DAYS),
    first: int = config.FREE_DEFAULT_FIRST,
    last: int = config.FREE_DEFAULT_LAST,
) -> list[FreeBlock]:
    """여러 시간표가 모두 비어 있는 구간(같이 비는 시간)."""
    return free_blocks([c for courses in timetables for c in courses], days, first, last)


def free_days(blocks: Iterable[FreeBlock]) -> list[int]:
    """하루 종일 빈 요일."""
    return sorted({b.day for b in blocks if b.kind == KIND_FULL})


def block_time(block: FreeBlock, schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE) -> str:
    """구간의 시각. 예: "09:00~11:50"."""
    start = schedule.start_minutes(block.start, block.day)
    end = schedule.end_minutes(block.end, block.day)
    return f"{start // 60:02d}:{start % 60:02d}~{end // 60:02d}:{end % 60:02d}"


def block_label(block: FreeBlock) -> str:
    """구간 이름. 예: "화 1~3교시"."""
    periods = f"{block.start}교시" if block.start == block.end else f"{block.start}~{block.end}교시"
    return f"{config.DAYS[block.day]} {periods}"


def free_frame(blocks: Sequence[FreeBlock], schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE) -> pd.DataFrame:
    """빈 구간 표(요일, 교시, 시각, 길이, 종류)."""
    rows = [
        {
            "요일": config.DAYS[b.day],
            "교시": block_label(b).split(" ", 1)[1],
            "시각": block_time(b, schedule),
            "길이(교시)": b.length,
            "종류": b.kind,
        }
        for b in blocks
    ]
    return pd.DataFrame(rows, columns=["요일", "교시", "시각", "길이(교시)", "종류"])


def free_summary(blocks: Sequence[FreeBlock], schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE) -> list[str]:
    """요일마다 한 줄 요약. 예: "화: 하루 종일", "수: 1~4교시(09:00~12:50), 8~9교시(16:00~17:50)"."""
    by_day: dict[int, list[FreeBlock]] = {}
    for block in blocks:
        by_day.setdefault(block.day, []).append(block)
    lines = []
    for day in sorted(by_day):
        items = by_day[day]
        if len(items) == 1 and items[0].kind == KIND_FULL:
            lines.append(f"{config.DAYS[day]}: 하루 종일 ({block_time(items[0], schedule)})")
            continue
        parts = [f"{block_label(b).split(' ', 1)[1]}({block_time(b, schedule)}, {b.kind})" for b in items]
        lines.append(f"{config.DAYS[day]}: " + ", ".join(parts))
    return lines
