"""시험·과제 일정(D-day)과 캘린더(.ics) 내보내기."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable, Mapping, Sequence

import pandas as pd

from timetable import config
from timetable.config import DEFAULT_PERIOD_SCHEDULE, PeriodSchedule
from timetable.exporter import runs
from timetable.models import Course
from timetable.mytable import clean_text

WEEKDAY_NAMES = config.DAYS  # date.weekday(): 0=월


@dataclass
class Event:
    """시험·과제 일정 하나."""

    id: str
    kind: str
    title: str
    date: str  # YYYY-MM-DD
    time: str = ""  # HH:MM, 없으면 하루 일정
    course: str = ""  # 과목명(표시용)
    memo: str = ""
    done: bool = False

    @property
    def day(self) -> date:
        """날짜."""
        return date.fromisoformat(self.date)

    def to_dict(self) -> dict[str, Any]:
        """저장용 사전."""
        return asdict(self)


def _time_text(value: time | str | None) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, time):
        return value.strftime("%H:%M")
    parsed = datetime.strptime(str(value), "%H:%M")
    return parsed.strftime("%H:%M")


def new_event(
    kind: str, title: str, day: date, at: time | str | None = None, course: str = "", memo: str = ""
) -> Event:
    """새 일정.

    Raises:
        ValueError: 제목이 비었거나 종류·시각 형식이 틀릴 때.
    """
    title = clean_text(title)
    if not title:
        raise ValueError("제목을 입력해 주세요.")
    if kind not in config.EVENT_KINDS:
        raise ValueError(f"종류는 {', '.join(config.EVENT_KINDS)} 중 하나여야 합니다.")
    return Event(uuid.uuid4().hex[:12], kind, title, day.isoformat(), _time_text(at), clean_text(course),
                 clean_text(memo, config.TEXT_FIELD_MAX * 3))


def event_from_dict(data: Mapping[str, Any]) -> Event:
    """저장 파일 → 일정(형식 검사).

    Raises:
        ValueError: 날짜·시각 형식이 틀릴 때.
    """
    day = date.fromisoformat(str(data.get("date", "")))
    kind = data.get("kind") if data.get("kind") in config.EVENT_KINDS else config.EVENT_KINDS[-1]
    return Event(
        clean_text(data.get("id")) or uuid.uuid4().hex[:12], kind, clean_text(data.get("title")) or "(제목 없음)",
        day.isoformat(), _time_text(data.get("time") or None), clean_text(data.get("course")),
        clean_text(data.get("memo"), config.TEXT_FIELD_MAX * 3), bool(data.get("done")),
    )


def days_left(event: Event, today: date) -> int:
    """오늘부터 남은 날 수(지났으면 음수)."""
    return (event.day - today).days


def dday_label(days: int) -> str:
    """D-day 표시. 0 → "D-day", 3 → "D-3", -2 → "D+2"."""
    if days == 0:
        return "D-day"
    return f"D-{days}" if days > 0 else f"D+{-days}"


def sorted_events(
    events: Iterable[Event], today: date, show_done: bool = False, show_past: bool = False
) -> list[Event]:
    """보여 줄 일정(날짜·시각 순). 기본은 끝나지 않은 오늘 이후 일정만."""
    chosen = [
        e for e in events
        if (show_done or not e.done) and (show_past or days_left(e, today) >= 0)
    ]
    return sorted(chosen, key=lambda e: (e.date, e.time or "99:99", e.title))


def agenda_frame(events: Sequence[Event], today: date) -> pd.DataFrame:
    """일정 표."""
    rows = [
        {
            "D-day": dday_label(days_left(e, today)),
            "날짜": f"{e.date} ({WEEKDAY_NAMES[e.day.weekday()]})",
            "시각": e.time,
            "종류": e.kind,
            "제목": e.title,
            "과목": e.course,
            "메모": e.memo,
            "완료": e.done,
        }
        for e in events
    ]
    return pd.DataFrame(rows, columns=["D-day", "날짜", "시각", "종류", "제목", "과목", "메모", "완료"])


# ---------------------------------------------------------------------------
# 캘린더(.ics, RFC 5545)
# ---------------------------------------------------------------------------


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    """75바이트마다 줄을 접는다(UTF-8 글자를 자르지 않게)."""
    out, current = [], ""
    for char in line:
        limit = 75 if not out else 74  # 이어지는 줄은 앞의 공백 1바이트
        if len((current + char).encode("utf-8")) > limit:
            out.append(current)
            current = char
        else:
            current += char
    out.append(current)
    return [out[0], *(" " + part for part in out[1:])]


def _calendar(name: str, events: list[list[str]]) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{config.CALENDAR_PRODID}", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_escape(clean_text(name))}"]
    for event in events:
        lines += ["BEGIN:VEVENT", *event, "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(part for line in lines for part in _fold(line)) + "\r\n"


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def events_to_ics(events: Iterable[Event], name: str = "시험·과제") -> str:
    """일정을 캘린더 파일로. 시각이 없으면 하루 일정."""
    items = []
    for event in events:
        start = event.day
        if event.time:
            moment = datetime.combine(start, datetime.strptime(event.time, "%H:%M").time())
            when = [f"DTSTART:{moment:%Y%m%dT%H%M%S}"]
        else:
            when = [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{start + timedelta(days=1):%Y%m%d}"]
        summary = f"[{event.kind}] {event.title}" + (f" - {event.course}" if event.course else "")
        items.append(
            [f"UID:{event.id}@timetable-generator", f"DTSTAMP:{_stamp()}", *when, f"SUMMARY:{_escape(summary)}",
             *([f"DESCRIPTION:{_escape(event.memo)}"] if event.memo else [])]
        )
    return _calendar(name, items)


def default_semester_dates(semester_id: str, today: date) -> tuple[date, date]:
    """캘린더 내보내기 기본 학기 기간 [가정]: 1학기 3월 2일·2학기 9월 1일부터 SEMESTER_WEEKS주.

    학기 id가 "2026-2"처럼 생기지 않았으면(계절학기 등) 이번 주 월요일부터.
    """
    year, _, term = semester_id.partition("-")
    month_day = config.SEMESTER_START_DATES.get(term)
    if year.isdigit() and month_day:
        start = date(int(year), *month_day)
    else:
        start = today - timedelta(days=today.weekday())
    return start, start + timedelta(weeks=config.SEMESTER_WEEKS) - timedelta(days=1)


def timetable_to_ics(
    courses: Sequence[Course],
    start: date,
    end: date,
    name: str = "시간표",
    schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE,
) -> str:
    """시간표를 매주 반복 일정으로(학기 첫날~마지막 날). 수업 칸이 없는 강좌는 넣지 않는다.

    Raises:
        ValueError: 기간이 거꾸로일 때.
    """
    if end < start:
        raise ValueError("학기 마지막 날이 첫날보다 앞입니다.")
    items = []
    until = f"{end:%Y%m%d}T235959"
    for course in courses:
        by_day: dict[int, list[int]] = {}
        for day, period in course.slots:
            by_day.setdefault(day, []).append(period)
        for day, periods in sorted(by_day.items()):
            first_day = start + timedelta(days=(day - start.weekday()) % 7)
            if first_day > end:
                continue
            for first, last in runs(periods):
                begin = schedule.start_minutes(first, day)
                finish = schedule.end_minutes(last, day)
                dt_start = datetime.combine(first_day, time(begin // 60, begin % 60))
                dt_end = datetime.combine(first_day, time(finish // 60, finish % 60))
                detail = " · ".join(x for x in (course.professor, f"{course.code}-{course.section}") if x)
                items.append(
                    [f"UID:{course.code}-{course.section}-{day}-{first}@timetable-generator", f"DTSTAMP:{_stamp()}",
                     f"DTSTART:{dt_start:%Y%m%dT%H%M%S}", f"DTEND:{dt_end:%Y%m%dT%H%M%S}",
                     f"RRULE:FREQ=WEEKLY;UNTIL={until}", f"SUMMARY:{_escape(course.name)}",
                     *([f"LOCATION:{_escape(course.room)}"] if course.room else []),
                     *([f"DESCRIPTION:{_escape(detail)}"] if detail else [])]
                )
    return _calendar(name, items)
