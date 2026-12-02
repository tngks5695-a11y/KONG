"""강의시간 문자열 파서와 Course 생성.

지원 표기 (요일 구분자는 공백·쉼표·슬래시·세미콜론 무엇이든 됨):

- 실제 포털(G1) 형식: ``"수1 수2 수3"``, ``"월8 월9 화2 화3"``, ``"토0 토1 토2"``(0교시)
- 교시 목록/범위: ``"월1,2,3 수4"``, ``"월1-3"``, ``"월1~3교시"``, ``"화3,4, 목3,4"``, ``"화3,4/목3,4"``
- 괄호 교시: ``"월(1,2)화(3)"``
- 강의실 포함: ``"월1,2(공학관301) 수3"`` → 괄호 안이 교시가 아니면 강의실로 분리
- 시각: ``"월 09:00~10:50"`` → 그 요일의 교시표(config.PeriodSchedule)로 환산. 교시 경계와
  어긋나면 조금이라도 겹치는 교시를 모두 차지한 것으로 본다(보수적).
- 야간 문자 교시: ``"목A,B"`` (config.NIGHT_PERIOD_LABELS)
- 요일/교시 접미사: ``"월요일 1,2교시"``
- 시간 없음: 빈 값 → EMPTY, ``"원격"``·``"온라인(비대면)"`` → ONLINE, ``"미정"``·``"TBA"`` → TBA

일부만 읽히는 문자열(예: ``"월1,2 수"``)은 행 전체를 실패로 처리한다. 일부만 반영하면
실제로는 겹치는 시간표가 겹치지 않는 것처럼 나올 수 있기 때문이다.

명령행: ``python -m timetable.parser 파일.xlsx`` → 파싱 결과 요약과 실패 리포트 출력.
"""

from __future__ import annotations

import argparse
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import pandas as pd

from timetable import config
from timetable.config import DEFAULT_PERIOD_SCHEDULE, PeriodSchedule
from timetable.models import Category, Course, Slot, TimeStatus, slot_bit, slots_to_mask

_DAY_CHARS = "".join(config.DAYS)
_NIGHT_LETTERS = "".join(config.NIGHT_PERIOD_LABELS)
_PERIOD_ATOM = rf"\d{{1,2}}|[{_NIGHT_LETTERS}{_NIGHT_LETTERS.lower()}]"
_SUFFIX = re.escape(config.PERIOD_SUFFIX)
_RANGE_SEP = r"[~\-]"

#: 토큰 정규식. 위에서부터 시도한다(시각 → 요일 → 범위 → 교시 → 단어 → 기타 문자).
_TOKEN = re.compile(
    "|".join(
        (
            r"(?P<sep>[\s,/;·+&]+)",
            rf"(?P<clock>(?P<h1>\d{{1,2}}):(?P<m1>\d{{2}})\s*{_RANGE_SEP}\s*(?P<h2>\d{{1,2}}):(?P<m2>\d{{2}}))",
            rf"(?P<day>[{_DAY_CHARS}])(?:{re.escape(config.DAY_SUFFIX)})?(?![가-힣])",
            rf"(?P<range>(?P<lo>{_PERIOD_ATOM})\s*(?:{_SUFFIX})?\s*{_RANGE_SEP}\s*(?P<hi>{_PERIOD_ATOM}))"
            rf"(?:{_SUFFIX})?(?![0-9A-Za-z])",
            rf"(?P<period>{_PERIOD_ATOM})(?:{_SUFFIX})?(?![0-9A-Za-z])",
            r"(?P<word>[가-힣A-Za-z][가-힣A-Za-z0-9\-]*)",
            r"(?P<other>.)",
        )
    )
)
_TOKEN_KINDS = ("sep", "clock", "day", "range", "period", "word", "other")

#: 괄호(소/대/중) 한 쌍. 안쪽 괄호부터 처리한다.
_BRACKET = re.compile(r"[\(\[\{]([^\(\)\[\]\{\}]*)[\)\]\}]")
#: 괄호 안이 교시 목록인지: 숫자·구분자·범위기호·야간문자·"교시"만 있음.
_PERIOD_LIST = re.compile(
    rf"^(?:[\s\d,~\-:/·]|[{_NIGHT_LETTERS}{_NIGHT_LETTERS.lower()}](?![A-Za-z])|{_SUFFIX})+$"
)
#: 괄호 안에 "요일+교시"가 있으면 시간표 일부로 본다. 예: "(월1,2)".
_HAS_DAY_PERIOD = re.compile(rf"[{_DAY_CHARS}](?:{re.escape(config.DAY_SUFFIX)})?\s*\d")
_HAS_DIGIT = re.compile(r"\d")
_DASH_TABLE = str.maketrans({"–": "-", "—": "-", "−": "-", "‐": "-", "〜": "~", "∼": "~"})

MAX_HOUR = 24
MINUTES_PER_HOUR = config.MINUTES_PER_HOUR


class TimeParseError(ValueError):
    """강의시간 문자열을 해석하지 못함. ``reason``은 사유, ``fragment``는 문제 부분."""

    def __init__(self, reason: str, fragment: str = "") -> None:
        super().__init__(f"{reason}: {fragment!r}" if fragment else reason)
        self.reason = reason
        self.fragment = fragment


@dataclass(frozen=True)
class ParsedTime:
    """``parse_time`` 결과."""

    slots: frozenset[Slot]
    status: TimeStatus
    rooms: tuple[str, ...] = ()
    remote_hint: bool = False  # "원격" 문구가 있었는지

    @property
    def mask(self) -> int:
        """slots의 비트마스크."""
        return slots_to_mask(self.slots)


# ---------------------------------------------------------------------------
# 문자열 단위 파싱
# ---------------------------------------------------------------------------


def normalize_time_text(text: str) -> str:
    """전각→반각(NFKC), 여러 가지 대시·물결표 통일, 연속 공백 정리."""
    s = unicodedata.normalize("NFKC", text or "").translate(_DASH_TABLE)
    return " ".join(s.split())


def _contains_any(text: str, keywords: Iterable[str]) -> bool:
    low = text.lower()
    return any(k in low for k in keywords)


def _keyword_status(text: str) -> TimeStatus | None:
    """숫자가 없고 원격/미정 표현만 있는 문자열의 상태. 해당 없으면 None."""
    if _HAS_DIGIT.search(text):
        return None
    if _contains_any(text, config.TIME_ONLINE_KEYWORDS):
        return TimeStatus.ONLINE
    if _contains_any(text, config.TIME_TBA_KEYWORDS):
        return TimeStatus.TBA
    return None


def _split_brackets(text: str) -> tuple[str, list[str], bool]:
    """괄호를 풀어 교시 목록은 본문에 남기고, 나머지는 강의실로 분리한다.

    Returns:
        (괄호를 처리한 문자열, 강의실 목록, 원격 문구 여부)
    """
    rooms: list[str] = []
    remote = False

    def replace(match: re.Match[str]) -> str:
        nonlocal remote
        inner = match.group(1).strip()
        if not inner:
            return " "
        if _PERIOD_LIST.match(inner) or _HAS_DAY_PERIOD.search(inner):
            return f" {inner} "
        if _contains_any(inner, config.TIME_ONLINE_KEYWORDS):
            remote = True
        elif inner not in rooms:
            rooms.append(inner)
        return " "

    previous = None
    while previous != text:
        previous, text = text, _BRACKET.sub(replace, text)
    return text, rooms, remote


def _period_value(token: str, schedule: PeriodSchedule) -> int:
    """교시 토큰("3", "A")을 교시 번호로. 범위 밖이면 TimeParseError."""
    value = int(token) if token.isdigit() else config.NIGHT_PERIOD_LABELS[token.upper()]
    if not schedule.min_period <= value <= schedule.max_period:
        raise TimeParseError(
            f"지원 범위({schedule.min_period}~{schedule.max_period}교시) 밖 교시", token
        )
    return value


def _clock_periods(match: re.Match[str], schedule: PeriodSchedule, day: int | None) -> list[int]:
    """"HH:MM~HH:MM"을 그 요일 교시표에서 겹치는 교시 목록으로."""
    h1, m1, h2, m2 = (int(match.group(g)) for g in ("h1", "m1", "h2", "m2"))
    fragment = match.group("clock")
    if max(h1, h2) > MAX_HOUR or max(m1, m2) >= MINUTES_PER_HOUR:
        raise TimeParseError("잘못된 시각", fragment)
    start, end = h1 * MINUTES_PER_HOUR + m1, h2 * MINUTES_PER_HOUR + m2
    if start >= end:
        raise TimeParseError("시작 시각이 끝 시각보다 늦음", fragment)
    periods = schedule.periods_overlapping(start, end, day)
    if not periods:
        raise TimeParseError("교시표 범위 밖 시각", fragment)
    return periods


def parse_time(text: str, schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE) -> ParsedTime:
    """강의시간 문자열 하나를 해석한다.

    Raises:
        TimeParseError: 해석할 수 없는 부분이 하나라도 있으면(부분 성공 없음).
    """
    normalized = normalize_time_text(text)
    if not normalized:
        return ParsedTime(frozenset(), TimeStatus.EMPTY)
    status = _keyword_status(normalized)
    if status is not None:
        return ParsedTime(frozenset(), status, remote_hint=status is TimeStatus.ONLINE)

    body, rooms, remote = _split_brackets(normalized)
    slots: set[Slot] = set()
    day: int | None = None
    day_text = ""
    day_has_periods = True

    def add(periods: Iterable[int], fragment: str) -> None:
        nonlocal day_has_periods
        if day is None:
            raise TimeParseError("요일 없이 교시가 나옴", fragment)
        slots.update((day, p) for p in periods)
        day_has_periods = True

    for match in _TOKEN.finditer(body):
        kind = next(k for k in _TOKEN_KINDS if match.group(k) is not None)
        fragment = match.group(kind)
        if kind == "sep":
            continue
        if kind == "day":
            if not day_has_periods:
                raise TimeParseError("교시가 없는 요일", day_text)
            day, day_text, day_has_periods = config.DAYS.index(fragment), fragment, False
        elif kind == "clock":
            add(_clock_periods(match, schedule, day), fragment)
        elif kind == "range":
            low = _period_value(match.group("lo"), schedule)
            high = _period_value(match.group("hi"), schedule)
            if low > high:
                raise TimeParseError("범위의 앞 교시가 뒤 교시보다 큼", fragment)
            add(range(low, high + 1), fragment)
        elif kind == "period":
            add([_period_value(fragment, schedule)], fragment)
        elif kind == "word" and fragment == config.PERIOD_SUFFIX:
            continue
        elif kind == "word" and _contains_any(fragment, config.TIME_ONLINE_KEYWORDS):
            remote = True
        else:
            raise TimeParseError("해석할 수 없는 부분", fragment)
    if not day_has_periods:
        raise TimeParseError("교시가 없는 요일", day_text)
    if not slots:
        raise TimeParseError("요일·교시를 찾지 못함", normalized)
    return ParsedTime(frozenset(slots), TimeStatus.SCHEDULED, tuple(rooms), remote)


def format_slots(slots: Iterable[Slot]) -> str:
    """슬롯 집합을 사람이 읽는 짧은 문자열로. 예: {(0,1),(0,2),(0,3),(2,4)} → "월1-3 수4"."""
    by_day: dict[int, list[int]] = {}
    for day, period in sorted(slots):
        by_day.setdefault(day, []).append(period)
    parts = []
    for day, periods in by_day.items():
        runs: list[str] = []
        start = prev = periods[0]
        for p in [*periods[1:], None]:
            if p is not None and p == prev + 1:
                prev = p
                continue
            runs.append(f"{start}" if start == prev else f"{start}-{prev}")
            if p is not None:
                start = prev = p
        parts.append(f"{config.DAYS[day]}{','.join(runs)}")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# 로더 테이블 → Course
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ParseFailure:
    """강의시간을 해석하지 못한 강좌(리포트용). 탐색 후보에서는 빠진다."""

    row: int
    code: str
    section: str
    name: str
    raw_time: str
    reason: str
    source: str = ""


@dataclass
class CourseBuildResult:
    """``build_courses`` 결과."""

    courses: list[Course] = field(default_factory=list)
    failures: list[ParseFailure] = field(default_factory=list)

    @property
    def scheduled(self) -> list[Course]:
        """수업 칸이 있는 강좌."""
        return [c for c in self.courses if not c.is_online]

    @property
    def unscheduled(self) -> list[Course]:
        """수업 칸이 없는 강좌(원격·미정·시간 없음). 결과에 따로 표시한다."""
        return [c for c in self.courses if c.is_online]

    def status_counts(self) -> Counter[str]:
        """강의시간 상태별 강좌 수(+ 파싱 실패 수)."""
        counts = Counter(c.time_status.value for c in self.courses)
        if self.failures:
            counts["파싱 실패"] = len(self.failures)
        return counts

    def failures_frame(self) -> pd.DataFrame:
        """파싱 실패 리포트 표(행 번호, 코드, 분반, 과목명, 원본 문자열, 사유)."""
        columns = ["source", "row", "code", "section", "name", "raw_time", "reason"]
        return pd.DataFrame([vars(f) for f in self.failures], columns=columns)


def build_courses(
    table: pd.DataFrame, schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE
) -> CourseBuildResult:
    """로더의 정규화 테이블(loader.TABLE_COLUMNS)을 Course 리스트로 바꾼다.

    - 파싱 실패 행은 Course를 만들지 않고 ``failures``에 행 번호·원본 문자열·사유를 남긴다.
    - 원격 표시(Y/N 컬럼, 수업방식, 강의시간 문구) 중 하나라도 있으면 ``remote=True``.
      시간 칸이 비었는데 원격 표시가 있으면 상태를 ONLINE으로 본다.
    - 시간이 지정된 원격 강의는 slots를 유지한다(충돌 검사 대상).
    """
    result = CourseBuildResult()
    clash_cache: dict[Slot, int] = {}

    def clash_mask(slots: frozenset[Slot]) -> int:
        mask = 0
        for slot in slots:
            if slot not in clash_cache:
                day, period = slot
                clash_cache[slot] = sum(1 << slot_bit(day, q) for q in schedule.overlapping(day, period))
            mask |= clash_cache[slot]
        return mask

    for rec in table.to_dict("records"):
        try:
            parsed = parse_time(rec["raw_time"], schedule)
        except TimeParseError as error:
            result.failures.append(
                ParseFailure(
                    rec["row"], rec["code"], rec["section"], rec["name"], rec["raw_time"], str(error),
                    rec.get("source", ""),
                )
            )
            continue
        remote = bool(rec["online_flag"] or rec["online_by_delivery"] or parsed.remote_hint)
        status = parsed.status
        if not parsed.slots and remote:
            status = TimeStatus.ONLINE
        result.courses.append(
            Course(
                code=rec["code"],
                section=rec["section"],
                name=rec["name"],
                credits=float(rec["credits"]),
                category=Category(rec["category"]),
                category_raw=rec["category_raw"],
                dept=rec["dept"],
                grade=rec["grade"],
                professor=rec["professor"],
                slots=parsed.slots,
                time_mask=parsed.mask,
                is_online=status is not TimeStatus.SCHEDULED,
                raw_time=rec["raw_time"],
                room=rec["room"] or ", ".join(parsed.rooms),
                source_row=rec["row"],
                grade_raw=rec["grade_raw"],
                time_status=status,
                remote=remote or status is TimeStatus.ONLINE,
                campus=rec["campus"],
                day_night=rec["day_night"],
                curriculum=rec["curriculum"],
                notes=rec["notes"],
                conflict_mask=clash_mask(parsed.slots),
                source=rec.get("source", ""),
            )
        )
    return result


# ---------------------------------------------------------------------------
# 명령행
# ---------------------------------------------------------------------------


def summarize(result: CourseBuildResult, top: int = 20) -> str:
    """파싱 결과 요약 텍스트."""
    periods = Counter(p for c in result.courses for _, p in c.slots)
    days = Counter(config.DAYS[d] for c in result.courses for d, _ in c.slots)
    lines = [
        f"[파싱] 강좌 {len(result.courses) + len(result.failures)}개 → {dict(result.status_counts())}",
        f"  요일별 수업 칸: {dict(sorted(days.items(), key=lambda kv: config.DAYS.index(kv[0])))}",
        f"  교시별 수업 칸: {dict(sorted(periods.items()))}",
        f"  원격 표시 강좌: {sum(1 for c in result.courses if c.remote)}"
        f" (그중 시간 지정 {sum(1 for c in result.courses if c.remote and not c.is_online)})",
    ]
    if result.failures:
        lines += ["", f"[파싱 실패 {len(result.failures)}건] (상위 {top})"]
        frame = result.failures_frame().head(top)
        lines.append(frame.to_string(index=False))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    """명령행 진입점: 엑셀을 읽어 강의시간을 파싱하고 요약·실패 리포트를 출력한다."""
    from timetable.loader import load_course_table  # 순환 import 방지

    cli = argparse.ArgumentParser(description="강의시간 파싱 점검")
    cli.add_argument("path", type=Path)
    cli.add_argument("--sheet", default=None)
    cli.add_argument("--top", type=int, default=20)
    args = cli.parse_args(argv)
    loaded = load_course_table(args.path, sheet=args.sheet)
    print(summarize(build_courses(loaded.table), args.top))


if __name__ == "__main__":
    main()
