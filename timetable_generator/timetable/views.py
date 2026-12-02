"""화면에 보여 줄 데이터 만들기(Streamlit과 무관한 순수 함수, 테스트 가능).

- 결과 목록 표, 조합의 과목 목록·교양 대안 표
- 요일 × 교시 시간표 HTML(같은 과목의 이어진 교시는 rowspan으로 합침, 과목마다 색)
- 학점 규정 경고, 과목 선택용 라벨
"""

from __future__ import annotations

import html
import json
from collections import Counter
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

import pandas as pd

from timetable import config
from timetable.catalog import Semester
from timetable.config import DEFAULT_PERIOD_SCHEDULE, PeriodSchedule
from timetable.exporter import course_colors, grid_extent, runs
from timetable.models import Category, Course
from timetable.parser import format_slots
from timetable.scorer import Scorer
from timetable.solver import Combination

CATEGORY_LABELS = {Category.MAJOR: "전공", Category.GENERAL: "교양", Category.OTHER: "기타"}


def semester_signature(semester: Semester) -> tuple:
    """학기 데이터가 바뀌었는지 판단하는 키(파일 이름·내용 해시·역할·매핑 수정값)."""
    return tuple(
        (f.name, f.sha256, f.role, json.dumps(f.overrides, sort_keys=True, ensure_ascii=False))
        for f in semester.files
    )


def course_label(course: Course, professors: Sequence[str] = ()) -> str:
    """과목 선택 목록에 보일 이름. 예: "2009311 융합캡스톤디자인 · 스마트인프라공학과 · 3학점 · 홍길동 외 1".

    professors(분반별 담당교수)를 주면 끝에 붙인다. 선택 칸은 라벨 글자로 찾으므로 교수 이름으로도 찾을 수 있다.
    """
    parts = [f"{course.code} {course.name}"]
    if course.dept:
        parts.append(course.dept)
    parts.append(f"{course.credits:g}학점")
    if professors:
        shown = list(professors[: config.LABEL_PROFESSORS_MAX])
        more = len(professors) - len(shown)
        parts.append(", ".join(shown) + (f" 외 {more}" if more else ""))
    return " · ".join(parts)


def _option_rank(course: Course, departments: frozenset[str]) -> int:
    """선택 목록 순서: 고른 학과 전공 → 교양 → 그 밖 → 타대학(OCU)."""
    if course.name.startswith(config.OCU_NAME_PREFIX):
        return 3
    if course.category is Category.MAJOR and course.dept in departments:
        return 0
    return 1 if course.category is Category.GENERAL else 2


def course_options(courses: Iterable[Course], departments: Iterable[str] = ()) -> dict[str, str]:
    """과목코드 → 라벨(과목코드마다 하나). 순서는 고른 학과 전공 → 교양 → 그 밖 → 타대학(OCU), 묶음 안은 과목명 순.

    라벨 끝에 담당교수를 붙여 교수 이름으로도 찾게 한다('(타)'로 시작하는 OCU 과목이 괄호 때문에 맨 앞에 오던 문제도 없앤다).
    """
    first: dict[str, Course] = {}
    professors: dict[str, list[str]] = {}
    for course in courses:
        first.setdefault(course.code, course)
        names = professors.setdefault(course.code, [])
        if course.professor and course.professor not in names:
            names.append(course.professor)
    chosen = frozenset(departments)
    ordered = sorted(first.values(), key=lambda c: (_option_rank(c, chosen), c.name, c.code))
    return {c.code: course_label(c, professors[c.code]) for c in ordered}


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


def timetable_warnings(courses: Sequence[Course], senior: bool = False) -> list[str]:
    """시간표 하나의 학칙·구성 경고(학점 규정, 타대학 과목 수, 시간 겹침, 같은 과목 중복)."""
    warnings = []
    total = sum(c.credits for c in courses)
    lowest = config.REG_MIN_CREDITS_SENIOR if senior else config.REG_MIN_CREDITS
    if courses and total < lowest:
        warnings.append(f"총 {total:g}학점: 최저 신청 학점({lowest:g}학점)보다 적습니다.")
    if total > config.REG_MAX_WITH_CARRYOVER:
        warnings.append(f"총 {total:g}학점: 이월학점을 포함해도 최대 {config.REG_MAX_WITH_CARRYOVER:g}학점까지입니다.")
    elif total > config.REG_MAX_CREDITS:
        warnings.append(
            f"총 {total:g}학점: 기준학점 {config.REG_MAX_CREDITS:g}학점(160학점 학과 {config.REG_MAX_CREDITS_160:g}학점)을 "
            f"넘습니다. 이월학점(최대 {config.REG_CARRYOVER_MAX:g}학점)이 있어야 합니다."
        )
    ocu = [c for c in courses if c.name.startswith(config.OCU_NAME_PREFIX)]
    if len(ocu) > 1:
        warnings.append(f"타대학(OCU) 과목은 학기당 1과목({config.REG_OCU_MAX_CREDITS:g}학점)까지입니다: {len(ocu)}과목")
    codes = Counter(c.code for c in courses)
    for code, count in codes.items():
        if count > 1:
            warnings.append(f"같은 과목({code})이 {count}번 들어 있습니다.")
    for i, first in enumerate(courses):
        for second in courses[i + 1:]:
            if first.code != second.code and (first.conflicts_with(second) or second.conflicts_with(first)):
                warnings.append(f"시간이 겹칩니다: {first.name} · {second.name}")
    return warnings


def credit_warnings(min_credits: float, max_credits: float, grades: Iterable[int]) -> list[str]:
    """학칙(수강신청 안내문) 학점 규정과 맞지 않으면 경고 문구."""
    warnings = []
    senior = any(g >= config.SENIOR_GRADE for g in grades)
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


def combination_matches(combo: Combination, query: str) -> bool:
    """결과 찾기: 띄어 쓴 낱말마다 시간표의 어느 과목(과목명·교수·과목코드)에든 들어 있으면 True."""
    terms = query.lower().split()
    texts = [f"{c.name} {c.professor} {c.code}".lower() for c in combo.courses]
    return all(any(term in text for text in texts) for term in terms)


def results_frame(combinations: Sequence[Combination], ranks: Sequence[int] | None = None) -> pd.DataFrame:
    """결과 목록 표. ranks를 주면 그 순위 번호로 보여 준다(결과 찾기로 일부만 보일 때)."""
    rows = []
    numbers = ranks if ranks is not None else range(1, len(combinations) + 1)
    for rank, combo in zip(numbers, combinations):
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


def _blocks(courses: Sequence[Course]) -> tuple[dict[tuple[int, int], tuple[int, Course]], set[tuple[int, int]]]:
    """(요일, 시작 교시) → (칸 수, 과목)과, 합쳐져서 그리지 않는 칸."""
    blocks: dict[tuple[int, int], tuple[int, Course]] = {}
    covered: set[tuple[int, int]] = set()
    for course in courses:
        by_day: dict[int, list[int]] = {}
        for day, period in course.slots:
            by_day.setdefault(day, []).append(period)
        for day, day_periods in by_day.items():
            for start, end in runs(day_periods):
                if (day, start) in blocks or (day, start) in covered:
                    continue  # 겹치는 강좌(공유받은 시간표 등)는 먼저 그린 것만
                blocks[(day, start)] = (end - start + 1, course)
                covered.update((day, p) for p in range(start + 1, end + 1))
    return blocks, covered


def _extent(
    courses: Sequence[Course], days: Iterable[int] | None, periods: Iterable[int] | None
) -> tuple[list[int], list[int]]:
    base_days, base_periods = grid_extent(courses)
    if days is not None:
        base_days = sorted(set(base_days) | set(days))
    if periods is not None:
        wanted = set(base_periods) | set(periods)
        base_periods = list(range(min(wanted), max(wanted) + 1))
    return base_days, base_periods


def has_saturday_night(courses: Iterable[Course]) -> bool:
    """토요일 야간(13:00부터) 교시가 있는지."""
    return any(d == config.SATURDAY_INDEX and p in config.KNU_SATURDAY_NIGHT_TIMES for c in courses for d, p in c.slots)


#: 좁은 화면(휴대폰)에서 시간표 칸을 넓게 쓰도록: 교시 칸을 줄이고 '1교시' 대신 '1', 강의실 줄은 숨긴다.
#: 화면 표는 칸마다 인라인 스타일을 쓰므로 !important로 덮는다.
TIMETABLE_NARROW_CSS = (
    "<style>.tt-grid .tt-short{display:none}"
    f"@media (max-width:{config.NARROW_SCREEN_PX}px){{"
    ".tt-grid{font-size:11px!important}"
    ".tt-grid .tt-period{width:2.4em!important;padding:2px 1px!important;font-size:10px!important}"
    ".tt-grid td,.tt-grid th{padding:2px 1px!important}"
    ".tt-grid .tt-long,.tt-grid .tt-room{display:none}.tt-grid .tt-short{display:inline}"
    ".tt-grid .tt-time{font-size:9px!important}}</style>"
)


def courses_timetable_html(
    courses: Sequence[Course],
    schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE,
    highlight: Iterable[tuple[int, int]] = (),
    days: Iterable[int] | None = None,
    periods: Iterable[int] | None = None,
    compact: bool = False,
    palette: Sequence[str] | None = None,
) -> str:
    """요일 × 교시 시간표 HTML. 같은 과목의 이어진 교시는 rowspan으로 합치고 과목마다 색을 칠한다.

    Args:
        highlight: 연한 초록으로 칠할 빈 칸(공강 표시).
        days, periods: 수업이 없어도 보여 줄 요일·교시.
        compact: 작은 글씨·강의실 생략(비교 화면·결과 미리보기).
        palette: 과목 색(색 테마). 없으면 기본 색.
    """
    scheduled = [c for c in courses if not c.is_online]
    grid_days, grid_periods = _extent(scheduled, days, periods)
    colors = course_colors(scheduled, palette)
    blocks, covered = _blocks(scheduled)
    marked = set(highlight)
    font = 11 if compact else 13
    cell_style = (f"border:1px solid #bbb;padding:{2 if compact else 4}px {3 if compact else 6}px;text-align:center;"
                  "vertical-align:middle;overflow-wrap:anywhere;")  # 띄어쓰기 없는 긴 영어 과목명도 칸 안에서 줄바꿈
    head_style = cell_style + "background:#e8eef7;color:#222;font-weight:600;"
    parts = [
        TIMETABLE_NARROW_CSS,
        # 표 바탕을 흰색으로 둬서 어두운 화면 모드에서도 빈 칸·과목 칸이 한 장의 시간표처럼 보이게 한다.
        f'<table class="tt-grid" style="border-collapse:collapse;width:100%;table-layout:fixed;font-size:{font}px;'
        'background:#fff;color:#111;">',
        f'<tr><th class="tt-period" style="{head_style}width:{58 if compact else 92}px;">교시</th>'
        + "".join(f'<th style="{head_style}">{config.DAYS[d]}</th>' for d in grid_days)
        + "</tr>",
    ]
    for period in grid_periods:
        start, _ = schedule.interval(period)
        time_text = "" if compact else f"<br><span class='tt-time' style='font-size:11px;'>{start // 60:02d}:{start % 60:02d}</span>"
        label = f"<span class='tt-long'>{period}교시</span><span class='tt-short'>{period}</span>"
        row = [f'<td class="tt-period" style="{head_style}">{label}{time_text}</td>']
        for day in grid_days:
            if (day, period) in covered:
                continue
            if (day, period) in blocks:
                span, course = blocks[(day, period)]
                room = "" if compact or not course.room else (
                    f"<br><span class='tt-room' style='font-size:11px;'>{html.escape(course.room)}</span>"
                )
                row.append(
                    f'<td rowspan="{span}" style="{cell_style}background:#{colors[course.key]};color:#111;">'
                    f"<b>{html.escape(course.name)}</b>{room}</td>"
                )
            elif (day, period) in marked:
                row.append(f'<td style="{cell_style}background:#{config.FREE_CELL_COLOR};color:#2d6a3e;">빔</td>')
            else:
                row.append(f'<td style="{cell_style}height:{22 if compact else 30}px;"></td>')
        parts.append("<tr>" + "".join(row) + "</tr>")
    parts.append("</table>")
    notes = []
    unscheduled = [c for c in courses if c.is_online]
    if unscheduled:
        names = ", ".join(f"{html.escape(c.name)}({c.time_status.value})" for c in unscheduled)
        notes.append(f"<b>원격·시간 없는 강좌:</b> {names}")
    if has_saturday_night(courses):
        notes.append("※ 토요일 10~14교시는 13:00부터(45분 수업 + 5분 휴식)")
    if notes:
        parts.append(f"<p style='margin-top:6px;font-size:{font}px;'>" + "<br>".join(notes) + "</p>")
    return "".join(parts)


def timetable_html(
    combo: Combination, schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE, palette: Sequence[str] | None = None
) -> str:
    """조합 하나의 시간표 HTML(courses_timetable_html 참고)."""
    return courses_timetable_html(combo.courses, schedule, palette=palette)


# ---------------------------------------------------------------------------
# 이미지 저장·인쇄
# ---------------------------------------------------------------------------

CANVAS_PERIOD_WIDTH = 92
CANVAS_DAY_WIDTH = 150
CANVAS_HEADER_HEIGHT = 34
CANVAS_ROW_HEIGHT = 46
CANVAS_TITLE_HEIGHT = 40
CANVAS_NOTE_HEIGHT = 26
CANVAS_BUTTON_AREA = 56
CANVAS_SCALE = 2


def _script_json(data: object) -> str:
    """<script> 안에 넣어도 안전한 JSON(</script> 등으로 빠져나가지 못하게)."""
    text = json.dumps(data, ensure_ascii=False)
    return (text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def canvas_layout(
    courses: Sequence[Course], title: str, schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE,
    palette: Sequence[str] | None = None,
) -> dict:
    """이미지로 그릴 시간표 배치(픽셀 좌표, 색, 글자). JS는 이 값대로 그리기만 한다."""
    scheduled = [c for c in courses if not c.is_online]
    days, periods = grid_extent(scheduled)
    colors = course_colors(scheduled, palette)
    blocks, _ = _blocks(scheduled)
    top = CANVAS_TITLE_HEIGHT + CANVAS_HEADER_HEIGHT
    column = {d: CANVAS_PERIOD_WIDTH + i * CANVAS_DAY_WIDTH for i, d in enumerate(days)}
    row = {p: top + i * CANVAS_ROW_HEIGHT for i, p in enumerate(periods)}
    notes = []
    unscheduled = [c for c in courses if c.is_online]
    if unscheduled:
        notes.append("원격·시간 없는 강좌: " + ", ".join(f"{c.name}({c.time_status.value})" for c in unscheduled))
    if has_saturday_night(courses):
        notes.append("※ 토요일 10~14교시는 13:00부터")
    width = CANVAS_PERIOD_WIDTH + len(days) * CANVAS_DAY_WIDTH
    height = top + len(periods) * CANVAS_ROW_HEIGHT + len(notes) * CANVAS_NOTE_HEIGHT + (8 if notes else 0)
    return {
        "title": title,
        "width": width,
        "height": height,
        "scale": CANVAS_SCALE,
        "header": [{"x": column[d], "w": CANVAS_DAY_WIDTH, "text": config.DAYS[d]} for d in days],
        "rows": [
            {"y": row[p], "h": CANVAS_ROW_HEIGHT, "label": f"{p}교시",
             "time": "{:02d}:{:02d}".format(*divmod(schedule.interval(p)[0], 60))}
            for p in periods
        ],
        "blocks": [
            {"x": column[day], "y": row[start], "w": CANVAS_DAY_WIDTH, "h": span * CANVAS_ROW_HEIGHT,
             "color": f"#{colors[course.key]}", "name": course.name, "room": course.room}
            for (day, start), (span, course) in sorted(blocks.items())
        ],
        "notes": notes,
        "gridTop": CANVAS_TITLE_HEIGHT,
        "headerHeight": CANVAS_HEADER_HEIGHT,
        "periodWidth": CANVAS_PERIOD_WIDTH,
    }


def canvas_height(layout: dict) -> int:
    """컴포넌트 높이(그림 + 버튼)."""
    return int(layout["height"] + CANVAS_BUTTON_AREA)


def timetable_canvas_html(layout: dict, filename: str) -> str:
    """시간표를 캔버스에 그리고 '이미지로 저장(PNG)'·'인쇄' 버튼을 붙인 HTML(st.components.v1.html용)."""
    data = _script_json({**layout, "filename": filename})
    return """<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",sans-serif;}
.bar{display:flex;gap:8px;margin:0 0 8px 0}
button{font:inherit;font-size:14px;padding:6px 12px;border:1px solid #c9ced6;border-radius:6px;background:#fff;cursor:pointer}
button:hover{background:#f3f5f8}
canvas{max-width:100%;height:auto;border:1px solid #e3e6ea}
@media print{.bar{display:none}canvas{border:none;width:100%}}
</style></head><body>
<div class="bar"><button id="save">이미지로 저장 (PNG)</button><button id="print">인쇄</button></div>
<canvas id="tt"></canvas>
<script>
(() => {
const L = """ + data + """;
const c = document.getElementById("tt"), s = L.scale;
c.width = L.width * s; c.height = L.height * s; c.style.width = L.width + "px";
const g = c.getContext("2d"); g.scale(s, s);
const FONT = '"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",sans-serif';
g.fillStyle = "#fff"; g.fillRect(0, 0, L.width, L.height);
g.fillStyle = "#111"; g.font = "bold 17px " + FONT; g.textBaseline = "middle";
g.fillText(L.title, 4, L.gridTop / 2);
const bodyTop = L.gridTop + L.headerHeight;
const bottom = L.rows.length ? L.rows[L.rows.length - 1].y + L.rows[L.rows.length - 1].h : bodyTop;
g.fillStyle = "#e8eef7"; g.fillRect(0, L.gridTop, L.width, L.headerHeight); g.fillRect(0, bodyTop, L.periodWidth, bottom - bodyTop);
g.textAlign = "center"; g.fillStyle = "#222"; g.font = "bold 14px " + FONT;
for (const h of L.header) g.fillText(h.text, h.x + h.w / 2, L.gridTop + L.headerHeight / 2);
g.fillText("교시", L.periodWidth / 2, L.gridTop + L.headerHeight / 2);
for (const r of L.rows) {
  g.font = "bold 13px " + FONT; g.fillStyle = "#222"; g.fillText(r.label, L.periodWidth / 2, r.y + r.h / 2 - 8);
  g.font = "11px " + FONT; g.fillStyle = "#555"; g.fillText(r.time, L.periodWidth / 2, r.y + r.h / 2 + 9);
}
g.strokeStyle = "#c8ccd2"; g.lineWidth = 1;
for (const r of L.rows) { g.beginPath(); g.moveTo(0, r.y + 0.5); g.lineTo(L.width, r.y + 0.5); g.stroke(); }
g.beginPath(); g.moveTo(0, bottom - 0.5); g.lineTo(L.width, bottom - 0.5); g.stroke();
g.beginPath(); g.moveTo(L.periodWidth + 0.5, L.gridTop); g.lineTo(L.periodWidth + 0.5, bottom); g.stroke();
for (const h of L.header) { g.beginPath(); g.moveTo(h.x + h.w - 0.5, L.gridTop); g.lineTo(h.x + h.w - 0.5, bottom); g.stroke(); }
function wrap(text, width, font) {
  g.font = font; const lines = []; let line = "";
  for (const ch of String(text)) {
    if (g.measureText(line + ch).width > width && line) { lines.push(line); line = ch; } else { line += ch; }
  }
  if (line) lines.push(line);
  return lines;
}
for (const b of L.blocks) {
  g.fillStyle = b.color; g.fillRect(b.x + 1, b.y + 1, b.w - 2, b.h - 2);
  const nameFont = "bold 13px " + FONT, roomFont = "11px " + FONT;
  let lines = wrap(b.name, b.w - 12, nameFont);
  const room = b.room ? wrap(b.room, b.w - 12, roomFont) : [];
  const max = Math.max(1, Math.floor((b.h - 8) / 16) - room.length);
  if (lines.length > max) { lines = lines.slice(0, max); lines[max - 1] = lines[max - 1].slice(0, -1) + "…"; }
  const total = (lines.length + room.length) * 16; let y = b.y + b.h / 2 - total / 2 + 8;
  g.fillStyle = "#111"; g.font = nameFont; for (const t of lines) { g.fillText(t, b.x + b.w / 2, y); y += 16; }
  g.fillStyle = "#333"; g.font = roomFont; for (const t of room) { g.fillText(t, b.x + b.w / 2, y); y += 16; }
}
g.textAlign = "left"; g.fillStyle = "#333"; g.font = "13px " + FONT;
L.notes.forEach((n, i) => g.fillText(n, 4, bottom + 16 + i * 26));
document.getElementById("save").onclick = () => c.toBlob((blob) => {
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = L.filename;
  document.body.appendChild(a); a.click(); a.remove();
});
document.getElementById("print").onclick = () => window.print();
})();
</script></body></html>"""


def printable_html(
    title: str, courses: Sequence[Course], schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE, subtitle: str = "",
    palette: Sequence[str] | None = None,
) -> str:
    """인쇄·보관용 HTML 문서(시간표 + 과목 목록). 브라우저로 열어 인쇄하거나 PDF로 저장한다."""
    rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in values) + "</tr>"
        for values in (
            (c.code, c.section, c.name, f"{c.credits:g}", c.category_raw or CATEGORY_LABELS[c.category], c.professor,
             format_slots(c.slots) or c.time_status.value, c.room)
            for c in courses
        )
    )
    credits = sum(c.credits for c in courses)
    head = "".join(f"<th>{h}</th>" for h in ("과목코드", "분반", "과목명", "학점", "이수구분", "교수", "강의시간", "강의실"))
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",sans-serif;margin:24px;color:#111;background:#fff}}
h1{{font-size:20px;margin:0 0 4px}} p.sub{{margin:0 0 12px;color:#555}}
table.list{{border-collapse:collapse;width:100%;margin-top:16px;font-size:13px}}
table.list th,table.list td{{border:1px solid #bbb;padding:4px 6px;text-align:left}} table.list th{{background:#e8eef7}}
button{{font:inherit;padding:6px 14px;margin-bottom:12px}}
@media print{{button{{display:none}} body{{margin:8mm}}}}
</style></head><body>
<button onclick="window.print()">인쇄</button>
<h1>{html.escape(title)}</h1><p class="sub">{html.escape(subtitle)} · 총 {credits:g}학점 · {len(courses)}과목</p>
{courses_timetable_html(courses, schedule, palette=palette)}
<table class="list"><tr>{head}</tr>{rows}</table>
</body></html>"""


# ---------------------------------------------------------------------------
# 내 시간표 편집·비교
# ---------------------------------------------------------------------------


def grade_text(course: Course) -> str:
    """대상학년 표시. 예: "2", "3,4", 정하지 않았으면 "전체"."""
    return ",".join(str(g) for g in sorted(course.grade)) or "전체"


CANDIDATE_COLUMNS = (
    "과목코드", "분반", "과목명", "학점", "이수구분", "학년", "강의시간", "교수", "강의실", "개설학과", "교양영역", "캠퍼스",
)


def candidate_frame(
    courses: Sequence[Course], kinds: Sequence[str] | None = None, lead: str = "종류"
) -> pd.DataFrame:
    """추가·교체 후보·개설강좌 표. kinds를 주면 맨 앞에 lead 이름의 칸으로 넣는다(교체 종류, 지정 상태 등)."""
    rows = []
    for index, c in enumerate(courses):
        row = {
            "과목코드": c.code, "분반": c.section, "과목명": c.name, "학점": c.credits,
            "이수구분": c.category_raw or CATEGORY_LABELS[c.category], "학년": grade_text(c),
            "강의시간": format_slots(c.slots) or c.time_status.value,
            "교수": c.professor, "강의실": c.room, "개설학과": c.dept, "교양영역": c.area, "캠퍼스": c.campus,
        }
        if kinds is not None:
            row = {lead: kinds[index], **row}
        rows.append(row)
    columns = ([lead] if kinds is not None else []) + list(CANDIDATE_COLUMNS)
    return pd.DataFrame(rows, columns=columns)


@dataclass(frozen=True)
class CourseFilter:
    """표에서 강좌를 거르는 조건(빈 값은 거르지 않음).

    학과·학년은 전공에만 적용한다(실제 데이터의 교양은 대상학년이 '전체'). 검색은 띄어 쓴 낱말이 모두
    과목명·교수·과목코드·개설학과·교양영역·강의시간·강의실 어딘가에 들어 있으면 통과한다. 강의시간은
    '월1-3'과 함께 칸마다 '월1 월2 월3'으로도 넣어 '월3'처럼 요일+교시로 찾을 수 있다.
    """

    departments: frozenset[str] = frozenset()
    grades: frozenset[int] = frozenset()
    categories: frozenset[Category] = frozenset()
    query: str = ""
    days: frozenset[int] = frozenset()  # 수업이 모두 이 요일 안에 있는 강좌(빈 시간대 찾기)
    periods: tuple[int, int] | None = None  # 수업이 모두 이 교시 범위 안에 있는 강좌
    credits: frozenset[float] = frozenset()
    include_online: bool = True  # 수업 칸이 없는 강좌(원격·시간 미정)

    @property
    def time_limited(self) -> bool:
        """요일·교시·학점·원격 조건 중 하나라도 걸려 있는지."""
        return bool(self.days or self.periods or self.credits or not self.include_online)

    def _fits_time(self, course: Course) -> bool:
        if not course.slots:
            return self.include_online
        if self.days and any(day not in self.days for day, _ in course.slots):
            return False
        if self.periods:
            low, high = self.periods
            return all(low <= period <= high for _, period in course.slots)
        return True

    def __call__(self, course: Course) -> bool:
        """조건을 통과하는지."""
        if self.categories and course.category not in self.categories:
            return False
        if course.category is Category.MAJOR:
            if self.departments and course.dept not in self.departments:
                return False
            if self.grades and course.grade and not course.grade & self.grades:
                return False
        if self.credits and course.credits not in self.credits:
            return False
        if not self._fits_time(course):
            return False
        terms = self.query.lower().split()
        if not terms:
            return True
        cells = " ".join(f"{config.DAYS[day]}{period}" for day, period in sorted(course.slots))
        text = " ".join((course.name, course.professor, course.code, course.dept, course.area,
                         format_slots(course.slots), cells, course.room)).lower()
        return all(term in text for term in terms)


def hidden_by_filter(courses: Iterable[Course], keep: CourseFilter) -> int:
    """검색어는 맞지만 학과·학년 조건 때문에 안 보이는 강좌 수(검색어가 없으면 0). 조건을 풀어 보라고 알릴 때 쓴다."""
    if not keep.query.strip() or not (keep.departments or keep.grades):
        return 0
    loose = replace(keep, departments=frozenset(), grades=frozenset())
    return sum(1 for c in courses if loose(c) and not keep(c))


def table_order(course: Course) -> tuple:
    """표 정렬: 전공 → 교양 → 그 밖, 과목명, 분반."""
    order = {Category.MAJOR: 0, Category.GENERAL: 1, Category.OTHER: 2}
    return (order[course.category], course.name, course.section)


def compare_frame(entries: Sequence[tuple[str, Sequence[Course]]], scorer: Scorer) -> pd.DataFrame:
    """시간표 비교 표(행: 항목, 열: 시간표)."""
    from timetable.freetime import free_blocks, free_days

    rows: dict[str, dict[str, object]] = {}
    for name, courses in entries:
        summary = {
            "총 학점": f"{sum(c.credits for c in courses):g}",
            "전공 학점": f"{sum(c.credits for c in courses if c.category is Category.MAJOR):g}",
            "교양 학점": f"{sum(c.credits for c in courses if c.category is Category.GENERAL):g}",
            "과목 수": str(len(courses)),
            "원격·시간 없음": str(sum(1 for c in courses if c.is_online)),
            "공강 요일(월~금)": ", ".join(config.DAYS[d] for d in free_days(free_blocks(courses))) or "없음",
        }
        breakdown = scorer.breakdown(tuple(courses))
        for item in breakdown.items:
            summary[item.label] = item.raw_text
        summary["선호도 점수"] = f"{breakdown.total:.2f} ({breakdown.percent:.0f}%)"
        for label, value in summary.items():
            rows.setdefault(label, {})[name] = value
    frame = pd.DataFrame.from_dict(rows, orient="index")
    frame.index.name = "항목"
    return frame.reset_index().astype(str)


def course_matrix(entries: Sequence[tuple[str, Sequence[Course]]]) -> pd.DataFrame:
    """과목 × 시간표 표. 칸에는 들어 있는 분반, 모든 시간표에 있으면 '공통' 표시."""
    names = [name for name, _ in entries]
    courses: dict[str, Course] = {}
    cells: dict[str, dict[str, str]] = {}
    for name, items in entries:
        for course in items:
            courses.setdefault(course.code, course)
            cells.setdefault(course.code, {})[name] = f"{course.section}반"
    rows = []
    for code, course in sorted(courses.items(), key=lambda kv: kv[1].name):
        row = {"과목": f"{course.name} ({code})", "학점": course.credits}
        row.update({name: cells[code].get(name, "") for name in names})
        row["공통"] = "✓" if len(cells[code]) == len(names) else ""
        rows.append(row)
    return pd.DataFrame(rows, columns=["과목", "학점", *names, "공통"])
