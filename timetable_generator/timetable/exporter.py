"""선택한 시간표 조합을 엑셀(.xlsx)로 내보내기.

- 첫 시트 '요약': 조합별 순위·점수·학점·등교 일수·과목.
- 조합마다 시트 1개: 요일 × 교시 격자(같은 과목의 이어진 교시는 셀 병합, 과목마다 색),
  원격·시간 없는 강좌, 과목 목록, 항목별 점수, (시간표 모양 묶기일 때) 교양 대안.
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Sequence

from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from timetable import config
from timetable.config import DEFAULT_PERIOD_SCHEDULE, PeriodSchedule
from timetable.models import Course
from timetable.parser import format_slots
from timetable.solver import Combination

HEADER_FILL = PatternFill("solid", fgColor="DDEBF7")
THIN = Side(style="thin", color="999999")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
BOLD = Font(bold=True)
TITLE_FONT = Font(bold=True, size=13)

PERIOD_COLUMN_WIDTH = 15
DAY_COLUMN_WIDTH = 18
GRID_ROW_HEIGHT = 34
LIST_COLUMN_WIDTHS = (11, 6, 24, 6, 10, 14, 18, 16, 10, 18, 30)
LIST_HEADERS = ("과목코드", "분반", "과목명", "학점", "이수구분", "교수", "강의시간", "강의실", "상태", "교양영역", "수강참고사항")
SUMMARY_HEADERS = ("순위", "점수", "%", "학점", "전공 학점", "등교 일수", "과목", "묶음 수", "시트")
SUMMARY_WIDTHS = (6, 8, 6, 6, 9, 9, 80, 8, 10)


def course_colors(courses: Sequence[Course], palette: Sequence[str] | None = None) -> dict[tuple[str, str], str]:
    """과목(코드, 분반)마다 색. 시간표에 칸이 있는 과목 순서대로 팔레트(없으면 기본 색)를 돈다."""
    palette = palette or config.COURSE_COLORS
    scheduled = [c for c in courses if c.slots]
    return {c.key: palette[i % len(palette)] for i, c in enumerate(scheduled)}


def grid_extent(courses: Sequence[Course]) -> tuple[list[int], list[int]]:
    """격자에 보일 요일(인덱스)과 교시 범위. 기본 월~금·1~9교시, 수업이 있으면 넓힌다."""
    days = set(range(config.GRID_BASE_DAYS))
    first, last = config.GRID_BASE_FIRST_PERIOD, config.GRID_BASE_LAST_PERIOD
    for course in courses:
        for day, period in course.slots:
            days.add(day)
            first, last = min(first, period), max(last, period)
    return sorted(days), list(range(first, last + 1))


def runs(periods: Sequence[int]) -> list[tuple[int, int]]:
    """정렬된 교시 목록 → 이어진 구간 [(시작, 끝)]."""
    result: list[tuple[int, int]] = []
    for period in sorted(periods):
        if result and period == result[-1][1] + 1:
            result[-1] = (result[-1][0], period)
        else:
            result.append((period, period))
    return result


_SHEET_FORBIDDEN = re.compile(r"[\[\]:*?/\\]")


def _sheet_name(rank: int) -> str:
    return f"{rank}위"[: config.EXCEL_SHEET_NAME_MAX]


def _sheet_names(labels: Sequence[str]) -> list[str]:
    """엑셀에서 쓸 수 있는 서로 다른 시트 이름(금지 문자 제거, 31자 이하)."""
    names: list[str] = []
    for label in labels:
        base = _SHEET_FORBIDDEN.sub(" ", label).strip(" '") or "시간표"
        name = base[: config.EXCEL_SHEET_NAME_MAX]
        number = 2
        while name in names or name == "요약":
            suffix = f" ({number})"
            name = base[: config.EXCEL_SHEET_NAME_MAX - len(suffix)] + suffix
            number += 1
        names.append(name)
    return names


def _cell(ws: Worksheet, row: int, column: int, value: object) -> Cell:
    """셀에 값을 쓴다. '='로 시작하는 글자는 수식이 아니라 글자로 저장한다(공유받은 과목명 등)."""
    cell = ws.cell(row=row, column=column, value=value)
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"
    return cell


def _write_row(ws: Worksheet, row: int, values: Sequence[object], header: bool = False) -> None:
    for col, value in enumerate(values, start=1):
        cell = _cell(ws, row, col, value)
        cell.border = BORDER
        cell.alignment = CENTER if header else LEFT
        if header:
            cell.font = BOLD
            cell.fill = HEADER_FILL


def _write_grid(
    ws: Worksheet, top: int, combo: Combination, schedule: PeriodSchedule, palette: Sequence[str] | None = None
) -> int:
    """요일 × 교시 격자를 쓰고 다음 빈 행 번호를 돌려준다."""
    days, periods = grid_extent(combo.courses)
    colors = course_colors(combo.courses, palette)
    header = ["교시", *(config.DAYS[d] for d in days)]
    _write_row(ws, top, header, header=True)
    row_of = {p: top + 1 + i for i, p in enumerate(periods)}
    col_of = {d: 2 + i for i, d in enumerate(days)}
    for period, row in row_of.items():
        cell = ws.cell(row=row, column=1, value=schedule.label(period).replace(" ", "\n", 1))
        cell.alignment, cell.border, cell.font = CENTER, BORDER, BOLD
        ws.row_dimensions[row].height = GRID_ROW_HEIGHT
        for col in col_of.values():
            ws.cell(row=row, column=col).border = BORDER
    for course in combo.scheduled:
        fill = PatternFill("solid", fgColor=colors[course.key])
        by_day: dict[int, list[int]] = {}
        for day, period in course.slots:
            by_day.setdefault(day, []).append(period)
        for day, day_periods in by_day.items():
            for start, end in runs(day_periods):
                first_row, last_row, col = row_of[start], row_of[end], col_of[day]
                if last_row > first_row:
                    ws.merge_cells(start_row=first_row, start_column=col, end_row=last_row, end_column=col)
                cell = _cell(ws, first_row, col, f"{course.name}\n{course.room}".strip())
                cell.alignment, cell.fill, cell.border = CENTER, fill, BORDER
                for r in range(first_row, last_row + 1):
                    ws.cell(row=r, column=col).fill = fill
                    ws.cell(row=r, column=col).border = BORDER
    next_row = top + 1 + len(periods)
    saturday_night = any(
        d == config.SATURDAY_INDEX and p in config.KNU_SATURDAY_NIGHT_TIMES
        for c in combo.courses for d, p in c.slots
    )
    if saturday_night:
        ws.cell(row=next_row, column=1, value="※ 토요일 10~14교시는 13:00부터(45분 수업 + 5분 휴식)")
        next_row += 1
    return next_row + 1


def _write_combination_sheet(
    ws: Worksheet, rank: int, combo: Combination, schedule: PeriodSchedule, label: str | None = None,
    palette: Sequence[str] | None = None,
) -> None:
    breakdown = combo.breakdown
    score_text = f"{combo.score:.2f}점" + (f"({breakdown.percent:.0f}%)" if breakdown else "")
    head = label if label is not None else f"{rank}위"
    _cell(ws, 1, 1, f"{head} · {score_text} · {combo.credits:g}학점(전공 {combo.major_credits:g})").font = TITLE_FONT
    row = _write_grid(ws, 3, combo, schedule, palette)
    if combo.unscheduled:
        ws.cell(row=row, column=1, value="원격·시간 없는 강좌").font = BOLD
        names = ", ".join(f"{c.name}({c.credits:g}학점, {c.time_status.value})" for c in combo.unscheduled)
        _cell(ws, row, 2, names).alignment = LEFT
        row += 2
    ws.cell(row=row, column=1, value="과목 목록").font = BOLD
    row += 1
    list_top = row
    for offset, header in enumerate(LIST_HEADERS):
        cell = ws.cell(row=row, column=offset + 1, value=header)
        cell.font, cell.fill, cell.alignment, cell.border = BOLD, HEADER_FILL, CENTER, BORDER
    colors = course_colors(combo.courses, palette)
    for course in combo.courses:
        row += 1
        values = (
            course.code, course.section, course.name, course.credits, course.category_raw, course.professor,
            format_slots(course.slots) or course.raw_time, course.room, course.time_status.value,
            course.area, course.notes,
        )
        _write_row(ws, row, values)
        if course.key in colors:
            ws.cell(row=row, column=3).fill = PatternFill("solid", fgColor=colors[course.key])
    row += 2
    if breakdown:
        ws.cell(row=row, column=1, value="항목별 점수").font = BOLD
        row += 1
        _write_row(ws, row, ("항목", "원값", "점수(0~1)", "가중치", "가중 점수"), header=True)
        for item in breakdown.items:
            row += 1
            _write_row(ws, row, (item.label, item.raw_text, round(item.value, 3), item.weight, round(item.weighted, 3)))
        row += 2
    if combo.alternative_blocks:
        more = "+" if combo.variant_count >= config.LAYOUT_ALTERNATIVES_LIMIT else ""
        ws.cell(row=row, column=1, value=f"교양 대안(같은 시간표 모양) {combo.variant_count}{more}개").font = BOLD
        row += 1
        _write_row(ws, row, ("칸", "고를 수", "과목"), header=True)
        for label, pick, options in combo.alternative_blocks:
            row += 1
            _write_row(ws, row, (label, pick, ", ".join(c.name for c in options)))
    for offset, width in enumerate(LIST_COLUMN_WIDTHS, start=1):
        letter = get_column_letter(offset)
        is_day_column = 1 < offset <= 1 + len(config.DAYS)  # 1열은 교시, 그 뒤로 요일
        ws.column_dimensions[letter].width = max(width, DAY_COLUMN_WIDTH if is_day_column else width)
    ws.column_dimensions["A"].width = PERIOD_COLUMN_WIDTH
    ws.freeze_panes = ws.cell(row=4, column=2)
    _ = list_top


def export_combinations(
    combinations: Sequence[Combination],
    path: str | Path | None = None,
    ranks: Sequence[int] | None = None,
    schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE,
    title: str = "",
    labels: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
) -> bytes:
    """조합들을 엑셀로 만든다. ``path``를 주면 저장도 한다. 반환: xlsx 바이트(다운로드용).

    Args:
        combinations: 내보낼 조합(화면에서 고른 것).
        path: 저장 경로(선택).
        ranks: 각 조합의 원래 순위(없으면 1부터).
        schedule: 교시표(격자 왼쪽 시각 표시).
        title: 요약 시트 맨 위 제목(예: 학기 이름).
        labels: 시트 이름·제목으로 쓸 이름(내 시간표 이름 등). 없으면 "N위".
        palette: 과목 색(색 테마). 없으면 기본 색.
    """
    ranks = list(ranks) if ranks is not None else list(range(1, len(combinations) + 1))
    names = _sheet_names(labels) if labels is not None else [_sheet_name(rank) for rank in ranks]
    wb = Workbook()
    summary = wb.active
    summary.title = "요약"
    _cell(summary, 1, 1, title or "시간표 조합").font = TITLE_FONT
    _write_row(summary, 3, SUMMARY_HEADERS, header=True)
    for i, (rank, combo, name) in enumerate(zip(ranks, combinations, names)):
        days = len({d for c in combo.courses for d, _ in c.slots})
        percent = round(combo.breakdown.percent) if combo.breakdown else ""
        courses = ", ".join(f"{c.name}({format_slots(c.slots) or c.time_status.value})" for c in combo.courses)
        _write_row(
            summary, 4 + i,
            (rank, round(combo.score, 2), percent, combo.credits, combo.major_credits, days, courses,
             combo.variant_count, name),
        )
        sheet = wb.create_sheet(name)
        _write_combination_sheet(sheet, rank, combo, schedule, labels[i] if labels is not None else None, palette)
    for offset, width in enumerate(SUMMARY_WIDTHS, start=1):
        summary.column_dimensions[get_column_letter(offset)].width = width
    buffer = io.BytesIO()
    wb.save(buffer)
    data = buffer.getvalue()
    if path is not None:
        Path(path).write_bytes(data)
    return data
