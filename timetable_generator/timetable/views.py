"""화면에 보여 줄 데이터 만들기(Streamlit과 무관한 순수 함수, 테스트 가능).

- 결과 목록 표, 조합의 과목 목록·교양 대안 표
- 요일 × 교시 시간표 HTML(같은 과목의 이어진 교시는 rowspan으로 합침, 과목마다 색)
- 학점 규정 경고, 과목 선택용 라벨
"""

from __future__ import annotations

import html
import json
from collections import Counter
from typing import Iterable, Sequence

import pandas as pd

from timetable import config
from timetable.catalog import Semester
from timetable.config import DEFAULT_PERIOD_SCHEDULE, PeriodSchedule
from timetable.exporter import course_colors, grid_extent, runs
from timetable.models import Category, Course
from timetable.parser import format_slots
from timetable.solver import Combination

CATEGORY_LABELS = {Category.MAJOR: "전공", Category.GENERAL: "교양", Category.OTHER: "기타"}


def semester_signature(semester: Semester) -> tuple:
    """학기 데이터가 바뀌었는지 판단하는 키(파일 이름·내용 해시·역할·매핑 수정값)."""
    return tuple(
        (f.name, f.sha256, f.role, json.dumps(f.overrides, sort_keys=True, ensure_ascii=False))
        for f in semester.files
    )


def course_label(course: Course) -> str:
    """과목 선택 목록에 보일 이름. 예: "2009311 융합캡스톤디자인 · 스마트인프라공학과 · 3학점"."""
    parts = [f"{course.code} {course.name}"]
    if course.dept:
        parts.append(course.dept)
    parts.append(f"{course.credits:g}학점")
    return " · ".join(parts)


def course_options(courses: Iterable[Course]) -> dict[str, str]:
    """과목코드 → 라벨(과목코드마다 하나, 과목명 순)."""
    first: dict[str, Course] = {}
    for course in courses:
        first.setdefault(course.code, course)
    return {code: course_label(c) for code, c in sorted(first.items(), key=lambda kv: kv[1].name)}


def section_options(courses: Iterable[Course], code: str) -> dict[str, str]:
    """과목 하나의 분반 → 라벨(분반 · 시간 · 교수)."""
    found = {}
    for course in courses:
        if course.code == code:
            when = format_slots(course.slots) or course.time_status.value
            found[course.section] = f"{course.section}반 · {when} · {course.professor or '-'}"
    return dict(sorted(found.items()))


def department_options(courses: Iterable[Course]) -> list[str]:
    """개설학과 목록(전공 분반이 많은 학과부터)."""
    counts = Counter(c.dept for c in courses if c.category is Category.MAJOR and c.dept)
    return [dept for dept, _ in counts.most_common()]


def period_label(period: int, schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE) -> str:
    """교시 선택 목록 라벨. 예: "1교시 09:00-09:50"."""
    return schedule.label(period)


def credit_warnings(min_credits: float, max_credits: float, grades: Iterable[int]) -> list[str]:
    """학칙(수강신청 안내문) 학점 규정과 맞지 않으면 경고 문구."""
    warnings = []
    senior = any(g >= 4 for g in grades)
    lowest = config.REG_MIN_CREDITS_SENIOR if senior else config.REG_MIN_CREDITS
    if min_credits < lowest:
        who = "4학년 이상" if senior else "학기당"
        warnings.append(f"{who} 최저 신청 학점은 {lowest:g}학점입니다.")
    if max_credits > config.REG_MAX_WITH_CARRYOVER:
        warnings.append(f"이월학점을 포함해도 최대 {config.REG_MAX_WITH_CARRYOVER:g}학점까지 신청할 수 있습니다.")
    elif max_credits > config.REG_MAX_CREDITS:
        warnings.append(
            f"기준학점은 {config.REG_MAX_CREDITS:g}학점(졸업 160학점 학과는 {config.REG_MAX_CREDITS_160:g}학점)입니다. "
            f"이월학점(최대 {config.REG_CARRYOVER_MAX:g}학점)이 있을 때만 더 신청할 수 있습니다."
        )
    return warnings


def results_frame(combinations: Sequence[Combination]) -> pd.DataFrame:
    """결과 목록 표."""
    rows = []
    for rank, combo in enumerate(combinations, start=1):
        days = len({d for c in combo.courses for d, _ in c.slots})
        majors = [c.name for c in combo.courses if c.category is Category.MAJOR]
        others = [c.name for c in combo.courses if c.category is not Category.MAJOR]
        rows.append(
            {
                "순위": rank,
                "점수": round(combo.score, 2),
                "%": round(combo.breakdown.percent) if combo.breakdown else None,
                "학점": combo.credits,
                "전공": combo.major_credits,
                "등교일": days,
                "전공 과목": ", ".join(majors),
                "교양·기타": ", ".join(others),
                "묶음": combo.variant_count,
            }
        )
    return pd.DataFrame(rows)


def combination_courses_frame(combo: Combination) -> pd.DataFrame:
    """조합의 과목 목록 표."""
    rows = [
        {
            "과목코드": c.code,
            "분반": c.section,
            "과목명": c.name,
            "학점": c.credits,
            "이수구분": c.category_raw or CATEGORY_LABELS[c.category],
            "교수": c.professor,
            "강의시간": format_slots(c.slots) or c.time_status.value,
            "강의실": c.room,
            "캠퍼스": c.campus,
            "교양영역": c.area,
            "수강참고사항": c.notes,
        }
        for c in combo.courses
    ]
    return pd.DataFrame(rows)


def alternatives_frame(combo: Combination) -> pd.DataFrame:
    """시간표 모양 묶기의 교양 대안 표(칸마다 고를 수와 과목들)."""
    rows = [
        {"칸": label, "고를 수": pick, "과목 수": len(options), "과목": ", ".join(c.name for c in options)}
        for label, pick, options in combo.alternative_blocks
    ]
    return pd.DataFrame(rows, columns=["칸", "고를 수", "과목 수", "과목"])


def courses_frame(courses: Iterable[Course]) -> pd.DataFrame:
    """강좌 목록 표(원격·시간 없는 강좌 탭 등)."""
    rows = [
        {
            "과목코드": c.code, "분반": c.section, "과목명": c.name, "학점": c.credits,
            "이수구분": c.category_raw, "개설학과": c.dept, "상태": c.time_status.value,
            "원격 표시": "예" if c.remote else "", "캠퍼스": c.campus, "수강참고사항": c.notes, "출처": c.source,
        }
        for c in courses
    ]
    return pd.DataFrame(rows)


def timetable_html(combo: Combination, schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE) -> str:
    """요일 × 교시 시간표 HTML. 같은 과목의 이어진 교시는 rowspan으로 합치고 과목마다 색을 칠한다."""
    days, periods = grid_extent(combo.courses)
    colors = course_colors(combo.courses)
    blocks: dict[tuple[int, int], tuple[int, Course]] = {}  # (요일, 시작 교시) → (칸 수, 과목)
    covered: set[tuple[int, int]] = set()
    for course in combo.scheduled:
        by_day: dict[int, list[int]] = {}
        for day, period in course.slots:
            by_day.setdefault(day, []).append(period)
        for day, day_periods in by_day.items():
            for start, end in runs(day_periods):
                blocks[(day, start)] = (end - start + 1, course)
                covered.update((day, p) for p in range(start + 1, end + 1))
    cell_style = "border:1px solid #bbb;padding:4px 6px;text-align:center;vertical-align:middle;"
    head_style = cell_style + "background:#e8eef7;color:#222;font-weight:600;"
    parts = [
        '<table style="border-collapse:collapse;width:100%;table-layout:fixed;font-size:13px;">',
        f'<tr><th style="{head_style}width:92px;">교시</th>'
        + "".join(f'<th style="{head_style}">{config.DAYS[d]}</th>' for d in days)
        + "</tr>",
    ]
    for period in periods:
        start, end = schedule.interval(period)
        label = f"{period}교시<br><span style='font-size:11px;'>{start // 60:02d}:{start % 60:02d}</span>"
        row = [f'<td style="{head_style}">{label}</td>']
        for day in days:
            if (day, period) in covered:
                continue
            if (day, period) in blocks:
                span, course = blocks[(day, period)]
                color = colors[course.key]
                text = f"<b>{html.escape(course.name)}</b><br><span style='font-size:11px;'>{html.escape(course.room)}</span>"
                row.append(
                    f'<td rowspan="{span}" style="{cell_style}background:#{color};color:#111;">{text}</td>'
                )
            else:
                row.append(f'<td style="{cell_style}height:30px;"></td>')
        parts.append("<tr>" + "".join(row) + "</tr>")
    parts.append("</table>")
    notes = []
    if combo.unscheduled:
        names = ", ".join(f"{html.escape(c.name)}({c.time_status.value})" for c in combo.unscheduled)
        notes.append(f"<b>원격·시간 없는 강좌:</b> {names}")
    if any(d == config.SATURDAY_INDEX and p in config.KNU_SATURDAY_NIGHT_TIMES for c in combo.courses for d, p in c.slots):
        notes.append("※ 토요일 10~14교시는 13:00부터(45분 수업 + 5분 휴식)")
    if notes:
        parts.append("<p style='margin-top:6px;font-size:13px;'>" + "<br>".join(notes) + "</p>")
    return "".join(parts)
