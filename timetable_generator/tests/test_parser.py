"""Phase 2: 강의시간 파서와 Course 생성 테스트."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from tests.g1_fixture import G1_FIRST_DATA_ROW, G1_ROWS
from timetable import config
from timetable.config import PeriodSchedule
from timetable.loader import load_course_table
from timetable.mock_data import MockSection, generate_sections, write_variant_a, write_variant_b
from timetable.models import Course, TimeStatus, slots_to_mask
from timetable.parser import (
    TimeParseError,
    build_courses,
    format_slots,
    normalize_time_text,
    parse_time,
)

# 요일 인덱스
MON, TUE, WED, THU, FRI, SAT = range(6)


def slots_of(spec: dict[int, list[int]]) -> frozenset[tuple[int, int]]:
    """{요일: [교시…]} → 슬롯 집합."""
    return frozenset((d, p) for d, ps in spec.items() for p in ps)


# ---------------------------------------------------------------------------
# 패턴별 성공 케이스
# ---------------------------------------------------------------------------

VALID_CASES = [
    # 실제 포털(G1) 형식: 요일+교시 토큰 나열
    ("수1 수2 수3", {WED: [1, 2, 3]}),
    ("월8 월9 화2 화3", {MON: [8, 9], TUE: [2, 3]}),
    ("토0 토1 토2", {SAT: [0, 1, 2]}),  # 0교시
    ("수10 수11 수12 목0", {WED: [10, 11, 12], THU: [0]}),
    ("월14 월15", {MON: [14, 15]}),  # 최대 교시
    ("화1 화2 화6 수2 수3", {TUE: [1, 2, 6], WED: [2, 3]}),
    ("월1 월2 월3 / 월1 월2 월3", {MON: [1, 2, 3]}),  # 여러 행 병합 + 중복 제거
    # 교시 목록·범위
    ("월1,2,3 수4", {MON: [1, 2, 3], WED: [4]}),
    ("월1-3", {MON: [1, 2, 3]}),
    ("월1~3 수4", {MON: [1, 2, 3], WED: [4]}),
    ("월1-3교시", {MON: [1, 2, 3]}),
    ("월1교시~3교시", {MON: [1, 2, 3]}),
    ("월요일 1,2교시 수요일 3교시", {MON: [1, 2], WED: [3]}),
    ("월 1 2 3", {MON: [1, 2, 3]}),
    # 괄호 교시
    ("월(1,2)화(3)", {MON: [1, 2], TUE: [3]}),
    ("(월1,2)(수3)", {MON: [1, 2], WED: [3]}),
    # 요일 구분자
    ("화3,4/목3,4", {TUE: [3, 4], THU: [3, 4]}),
    ("화3,4, 목3,4", {TUE: [3, 4], THU: [3, 4]}),
    ("화3,4; 목5", {TUE: [3, 4], THU: [5]}),
    ("화3,4·목5", {TUE: [3, 4], THU: [5]}),
    # 강의실이 섞인 경우(괄호 안이 교시가 아니면 강의실)
    ("월1,2(공학관301)", {MON: [1, 2]}),
    ("월1,2(공학관301) 수3(공학관302)", {MON: [1, 2], WED: [3]}),
    ("화1,2(화학관201) 목3[수학관101]", {TUE: [1, 2], THU: [3]}),  # 강의실 이름 속 요일 글자
    # 시각 → 교시 (기본 교시표: 1교시 09:00, 50분 + 10분)
    ("월 09:00~10:50", {MON: [1, 2]}),
    ("월 09:00~10:50, 수 09:00~09:50", {MON: [1, 2], WED: [1]}),
    ("목 18:00-19:35", {THU: [10, 11]}),  # 야간 45분 수업: 10교시 18:00-18:45, 11교시 18:50-19:35
    ("목 18:00-19:50", {THU: [10, 11, 12]}),  # 12교시(19:40-20:25)와 10분 겹침
    ("화 10:30~11:45", {TUE: [2, 3]}),  # 경계와 어긋난 시각 → 겹치는 교시 모두
    ("금 08:00~08:50", {FRI: [0]}),
    # 야간 문자 교시
    ("목A,B", {THU: [10, 11]}),
    ("월B~C 수B", {MON: [11, 12], WED: [11]}),
    # 전각 문자·특수 대시
    ("월１，２　수３", {MON: [1, 2], WED: [3]}),
    ("월1～3", {MON: [1, 2, 3]}),
    ("월1–3", {MON: [1, 2, 3]}),
]


@pytest.mark.parametrize(("text", "expected"), VALID_CASES, ids=[c[0] for c in VALID_CASES])
def test_parse_valid(text: str, expected: dict[int, list[int]]) -> None:
    parsed = parse_time(text)
    assert parsed.status is TimeStatus.SCHEDULED
    assert parsed.slots == slots_of(expected)
    assert parsed.mask == slots_to_mask(parsed.slots)


# ---------------------------------------------------------------------------
# 실패 케이스: 행 전체 실패(부분 성공 없음) + 사유
# ---------------------------------------------------------------------------

INVALID_CASES = [
    ("월1,2 수", "교시가 없는 요일"),
    ("월 수3", "교시가 없는 요일"),
    ("화99", "지원 범위"),
    ("화16", "지원 범위"),
    ("X3,4", "해석할 수 없는 부분"),
    ("월요일 오후", "해석할 수 없는 부분"),
    ("목 25:00~26:00", "잘못된 시각"),
    ("월 10:60~11:00", "잘못된 시각"),
    ("월 11:00~10:00", "시작 시각이 끝 시각보다 늦음"),
    ("월 02:00~03:00", "교시표 범위 밖 시각"),
    ("금 3-1", "범위의 앞 교시가 뒤 교시보다 큼"),
    ("수@#", "해석할 수 없는 부분"),
    ("1,2,3", "요일 없이 교시가 나옴"),
    ("월1,2(공학관", "해석할 수 없는 부분"),
    ("월123", "해석할 수 없는 부분"),
    ("월1.5", "해석할 수 없는 부분"),
    ("월E", "해석할 수 없는 부분"),  # 정의되지 않은 야간 문자
]


@pytest.mark.parametrize(("text", "reason"), INVALID_CASES, ids=[c[0] for c in INVALID_CASES])
def test_parse_invalid(text: str, reason: str) -> None:
    with pytest.raises(TimeParseError) as info:
        parse_time(text)
    assert reason in info.value.reason


# ---------------------------------------------------------------------------
# 시간 없는 강좌, 강의실·원격 표시
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("", TimeStatus.EMPTY), ("   ", TimeStatus.EMPTY), (None, TimeStatus.EMPTY),
        ("원격", TimeStatus.ONLINE), ("온라인(비대면)", TimeStatus.ONLINE), ("사이버강의", TimeStatus.ONLINE),
        ("Online", TimeStatus.ONLINE),
        ("미정", TimeStatus.TBA), ("시간미정", TimeStatus.TBA), ("TBA", TimeStatus.TBA),
        ("추후공지", TimeStatus.TBA), ("담당교수와 협의", TimeStatus.TBA),
    ],
)
def test_no_time_statuses(text: str | None, status: TimeStatus) -> None:
    parsed = parse_time(text)  # type: ignore[arg-type]
    assert parsed.status is status
    assert parsed.slots == frozenset() and parsed.mask == 0


def test_rooms_are_split_out() -> None:
    parsed = parse_time("월1,2(공학관301) 수3(공학관302) 금4(공학관301)")
    assert parsed.rooms == ("공학관301", "공학관302")
    assert not parsed.remote_hint


def test_remote_annotation_with_time() -> None:
    parsed = parse_time("월1,2(원격)")
    assert parsed.slots == slots_of({MON: [1, 2]})
    assert parsed.remote_hint and parsed.rooms == ()


def test_custom_period_schedule() -> None:
    # 75분 수업 학교: 1교시 09:00, 2교시 10:30, 3교시 12:00 …
    schedule = PeriodSchedule(first_period_start="09:00", class_minutes=75, break_minutes=15, max_period=8)
    assert parse_time("월 10:30~11:45", schedule).slots == slots_of({MON: [2]})
    assert parse_time("월 09:00~11:45", schedule).slots == slots_of({MON: [1, 2]})
    with pytest.raises(TimeParseError, match="지원 범위"):
        parse_time("월9", schedule)


def test_normalize_time_text() -> None:
    assert normalize_time_text("월１，２\n수３") == "월1,2 수3"
    assert normalize_time_text("월1〜3") == "월1~3"


@pytest.mark.parametrize(
    ("slots", "text"),
    [
        (slots_of({MON: [1, 2, 3], WED: [4]}), "월1-3 수4"),
        (slots_of({TUE: [1, 2, 6], WED: [2, 3]}), "화1-2,6 수2-3"),
        (slots_of({SAT: [0, 1, 2]}), "토0-2"),
        (frozenset(), ""),
    ],
)
def test_format_slots(slots: frozenset[tuple[int, int]], text: str) -> None:
    assert format_slots(slots) == text


def test_format_roundtrip_for_valid_cases() -> None:
    for text, _ in VALID_CASES:
        slots = parse_time(text).slots
        assert parse_time(format_slots(slots)).slots == slots


# ---------------------------------------------------------------------------
# mock 정답 대조 (로더 → 파서 전체 경로)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "writer"),
    [(config.MOCK_SMALL_SIZE, write_variant_a), (config.MOCK_LARGE_SIZE, write_variant_b)],
)
def test_mock_ground_truth(
    tmp_path: Path, size: int, writer: Callable[[Sequence[MockSection], Path], None],
) -> None:
    sections = generate_sections(size)
    path = tmp_path / "mock.xlsx"
    writer(sections, path)
    result = build_courses(load_course_table(path).table)
    truth = {(s.code, s.section): s for s in sections}

    for course in result.courses:
        s = truth[course.key]
        assert s.expected_slots is not None, f"깨진 문자열이 통과함: {course.raw_time!r}"
        assert course.slots == s.expected_slots, course.raw_time
        assert course.is_online is s.expected_online
    failed = {(f.code, f.section) for f in result.failures}
    assert failed == {k for k, s in truth.items() if s.expected_slots is None}
    assert len(result.courses) + len(result.failures) == size


def test_failure_report_has_row_and_raw_text(tmp_path: Path) -> None:
    sections = generate_sections(config.MOCK_SMALL_SIZE)
    path = tmp_path / "small.xlsx"
    write_variant_a(sections, path)
    loaded = load_course_table(path)
    result = build_courses(loaded.table)
    frame = result.failures_frame()
    assert list(frame.columns) == ["source", "row", "code", "section", "name", "raw_time", "reason"]
    rows = {(r["code"], r["section"]): r["row"] for r in loaded.table.to_dict("records")}
    for failure in result.failures:
        assert failure.row == rows[(failure.code, failure.section)]  # 원본 엑셀 행 번호
        assert failure.raw_time and failure.reason
    assert result.status_counts()["파싱 실패"] == len(result.failures) > 0


# ---------------------------------------------------------------------------
# 실제 포털(G1) 구조 → Course
# ---------------------------------------------------------------------------


def test_g1_like_courses(g1_like_xlsx: Path) -> None:
    result = build_courses(load_course_table(g1_like_xlsx).table)
    assert result.failures == []
    courses = {c.key: c for c in result.courses}
    assert len(courses) == len(G1_ROWS) - 1  # 공동 강의 2행 → 1강좌

    early = courses[("0451001", "01")]
    assert early.slots == slots_of({SAT: [0, 1, 2]}) and early.day_night == "야간"
    assert early.time_mask & 1 << (SAT * config.PERIODS_PER_DAY)  # 토요일 0교시 비트

    online = courses[("2000001", "01")]  # 시간 없음 + 원격 Y
    assert online.time_status is TimeStatus.ONLINE and online.is_online and online.remote
    assert online.slots == frozenset() and online.time_mask == 0

    synchronous = courses[("2000002", "01")]  # 시간 있음 + 원격 Y → 시간 유지
    assert synchronous.time_status is TimeStatus.SCHEDULED and not synchronous.is_online
    assert synchronous.remote and synchronous.slots == slots_of({MON: [5, 6, 7]})

    fieldwork = courses[("0617999", "01")]  # 시간 없음 + 원격 N
    assert fieldwork.time_status is TimeStatus.EMPTY and fieldwork.is_online and not fieldwork.remote
    assert fieldwork.notes == "현장실습 참여 학생만 신청"

    team = courses[("0133139", "01")]
    assert team.professor == "다교수, 라교수" and team.slots == slots_of({TUE: [7, 8, 9]})
    assert team.source_row == G1_FIRST_DATA_ROW + 2

    late = courses[("0171099", "01")]
    assert late.slots == slots_of({THU: [13, 14]})
    big = courses[("0300001", "01")]
    assert big.credits == 6 and len(big.slots) == 12 and big.grade == {5}


def test_conflict_detection_on_parsed_courses(g1_like_xlsx: Path) -> None:
    courses = {c.key: c for c in build_courses(load_course_table(g1_like_xlsx).table).courses}
    a = courses[("0000125", "02")]  # 월2-4
    b = courses[("2000002", "01")]  # 월5-7
    c = courses[("0300001", "01")]  # 월1-8 화1-4
    assert not a.conflicts_with(b)
    assert a.conflicts_with(c) and b.conflicts_with(c)


# ---------------------------------------------------------------------------
# 실제 파일(선택): TIMETABLE_REAL_XLSX=경로 일 때만 실행
# ---------------------------------------------------------------------------

REAL_XLSX = os.environ.get("TIMETABLE_REAL_XLSX")


@pytest.mark.skipif(not REAL_XLSX, reason="TIMETABLE_REAL_XLSX 미설정")
def test_real_portal_file() -> None:
    loaded = load_course_table(Path(REAL_XLSX))  # type: ignore[arg-type]
    result = build_courses(loaded.table)
    assert result.failures == [], result.failures_frame().head().to_string()
    assert len(result.courses) == len(loaded.table)
    for course in result.scheduled:
        assert course.slots and course.time_mask == slots_to_mask(course.slots)


# ---------------------------------------------------------------------------
# 공식 교시표(2026-2 수강신청 안내문)와 토요일 야간 교시
# ---------------------------------------------------------------------------


def test_official_period_table() -> None:
    schedule = config.DEFAULT_PERIOD_SCHEDULE
    assert schedule.label(0) == "0교시 08:00-08:50"
    assert schedule.label(9) == "9교시 17:00-17:50"
    assert schedule.label(10) == "10교시 18:00-18:45"
    assert schedule.label(14) == "14교시 21:20-22:05"
    assert schedule.label(10, SAT) == "10교시 13:00-13:45"  # 토요일 야간 교시는 오후
    assert schedule.label(5, SAT) == "5교시 13:00-13:50"
    assert config.LUNCH_PERIODS == (4, 5)  # 12:00, 13:00


def test_overlapping_periods_on_saturday() -> None:
    schedule = config.DEFAULT_PERIOD_SCHEDULE
    assert schedule.overlapping(SAT, 10) == [5, 10]
    assert schedule.overlapping(SAT, 11) == [6, 11]  # 13:50-14:35: 5교시(13:50 끝)와는 안 겹침
    assert schedule.overlapping(SAT, 12) == [6, 7, 12]
    assert schedule.overlapping(MON, 10) == [10]  # 평일은 교시끼리 겹치지 않음
    assert parse_time("토 13:00~13:45").slots == slots_of({SAT: [5, 10]})  # 시각 표기는 보수적으로


def test_saturday_clash_masks_from_build_courses(g1_like_xlsx: Path) -> None:
    from tests.course_factory import make_course
    from timetable.models import slots_to_mask

    def course(code: str, slots: dict[int, list[int]]) -> Course:
        built = make_course(code, slots=slots_of(slots))
        clash = 0
        for day, period in built.slots:
            for q in config.DEFAULT_PERIOD_SCHEDULE.overlapping(day, period):
                clash |= slots_to_mask([(day, q)])
        return replace(built, conflict_mask=clash)

    day5, night10, night11 = course("D5", {SAT: [5]}), course("N10", {SAT: [10]}), course("N11", {SAT: [11]})
    assert day5.conflicts_with(night10) and night10.conflicts_with(day5)
    assert not day5.conflicts_with(night11) and not night11.conflicts_with(day5)
    weekday = course("W", {MON: [5]})
    assert not weekday.conflicts_with(course("W10", {MON: [10]}))
    # build_courses가 실제로 conflict_mask를 채운다
    built = build_courses(load_course_table(g1_like_xlsx).table).courses
    early = next(c for c in built if c.code == "0451001")  # 토0 토1 토2
    assert early.conflict_mask == early.time_mask  # 0~2교시는 다른 교시와 안 겹침
