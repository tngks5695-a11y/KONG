"""Phase 6: 공강 추출, 시험·과제 D-day와 캘린더, 학점(평점) 계산기, 사용자 데이터 보관 테스트."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, time
from pathlib import Path

import pandas as pd
import pytest

from tests.course_factory import FRI, MON, SAT, TUE, WED, block, make_course
from timetable import config
from timetable.agenda import (
    Event,
    agenda_frame,
    days_left,
    dday_label,
    default_semester_dates,
    event_from_dict,
    events_to_ics,
    new_event,
    sorted_events,
    timetable_to_ics,
)
from timetable.freetime import (
    KIND_AFTER,
    KIND_BEFORE,
    KIND_BETWEEN,
    KIND_FULL,
    FreeBlock,
    block_time,
    common_free_blocks,
    free_blocks,
    free_days,
    free_frame,
    free_summary,
)
from timetable.gpa import (
    GradeRecord,
    gpa_stats,
    grade_points,
    needed_average,
    record_from_dict,
    records_frame,
    records_from_frame,
    semester_frame,
)
from timetable.models import Category
from timetable.mytable import SavedTimetable, clash_mask_for, make_custom_course
from timetable.userdata import UserDataStore, valid_link

MORNING = make_course("A100", name="자료구조", slots=block(MON, 1, 2))
AFTERNOON = make_course("B200", name="운영체제", slots=block(MON, 6, 7))
TUESDAY = make_course("C300", name="데이터베이스", slots=block(TUE, 3, 4))
REMOTE = make_course("G900", name="원격교양", category=Category.GENERAL)


# ---------------------------------------------------------------------------
# 공강 추출
# ---------------------------------------------------------------------------


def test_free_blocks_kinds() -> None:
    blocks = free_blocks([MORNING, AFTERNOON, TUESDAY, REMOTE], days=range(3), first=1, last=9)
    assert blocks == [
        FreeBlock(MON, 3, 5, KIND_BETWEEN),
        FreeBlock(MON, 8, 9, KIND_AFTER),
        FreeBlock(TUE, 1, 2, KIND_BEFORE),
        FreeBlock(TUE, 5, 9, KIND_AFTER),
        FreeBlock(WED, 1, 9, KIND_FULL),
    ]
    assert free_days(blocks) == [WED]
    assert block_time(blocks[0]) == "11:00~13:50"
    assert free_summary(blocks)[2] == "수: 하루 종일 (09:00~17:50)"
    frame = free_frame(blocks)
    assert list(frame.columns) == ["요일", "교시", "시각", "길이(교시)", "종류"]
    assert frame.iloc[0].tolist() == ["월", "3~5교시", "11:00~13:50", 3, KIND_BETWEEN]


def test_saturday_night_class_makes_daytime_busy() -> None:
    night = make_course("N1", slots={(SAT, 10)})  # 토 10교시 13:00~ → 토 5교시(13:00~)와 겹침
    night = replace(night, conflict_mask=clash_mask_for(night.slots))  # build_courses와 같은 충돌 마스크
    blocks = free_blocks([night], days=[SAT], first=4, last=6)
    assert [(b.start, b.end) for b in blocks] == [(4, 4), (6, 6)]


def test_common_free_time() -> None:
    blocks = common_free_blocks([[MORNING], [AFTERNOON]], days=[MON], first=1, last=9)
    assert [(b.start, b.end) for b in blocks] == [(3, 5), (8, 9)]
    assert free_blocks([], days=[FRI]) == [FreeBlock(FRI, config.FREE_DEFAULT_FIRST, config.FREE_DEFAULT_LAST, KIND_FULL)]
    with pytest.raises(ValueError):
        free_blocks([], first=5, last=2)


# ---------------------------------------------------------------------------
# D-day
# ---------------------------------------------------------------------------

TODAY = date(2026, 12, 2)


def test_dday_labels() -> None:
    assert [dday_label(n) for n in (0, 1, 3, -2)] == ["D-day", "D-1", "D-3", "D+2"]
    event = new_event("시험", "중간고사", date(2026, 12, 9), time(14, 0), "자료구조", "공학관 101")
    assert days_left(event, TODAY) == 7 and event.time == "14:00"


def test_new_event_validation() -> None:
    with pytest.raises(ValueError, match="제목"):
        new_event("시험", "  ", TODAY)
    with pytest.raises(ValueError, match="종류"):
        new_event("잔치", "x", TODAY)
    with pytest.raises(ValueError):
        new_event("과제", "x", TODAY, "25:99")
    assert new_event("과제", "x", TODAY, "9:05").time == "09:05"


def test_sorted_events_and_frame() -> None:
    done = Event("1", "과제", "끝난 과제", "2026-12-05", done=True)
    past = Event("2", "시험", "지난 시험", "2026-11-30")
    later = Event("3", "시험", "기말", "2026-12-16", "10:00")
    soon = Event("4", "과제", "레포트", "2026-12-04")
    soon_untimed = Event("5", "퀴즈", "퀴즈", "2026-12-16")
    events = [done, past, later, soon, soon_untimed]
    assert [e.id for e in sorted_events(events, TODAY)] == ["4", "3", "5"]  # 시각 있는 일정이 같은 날 먼저
    assert [e.id for e in sorted_events(events, TODAY, show_done=True, show_past=True)] == ["2", "4", "1", "3", "5"]
    frame = agenda_frame(sorted_events(events, TODAY), TODAY)
    assert frame.iloc[0].tolist()[:5] == ["D-2", "2026-12-04 (금)", "", "과제", "레포트"]


def test_event_from_dict() -> None:
    event = event_from_dict({"id": "x", "kind": "??", "title": "", "date": "2026-12-09", "time": "", "done": 1})
    assert (event.kind, event.title, event.done) == (config.EVENT_KINDS[-1], "(제목 없음)", True)
    with pytest.raises(ValueError):
        event_from_dict({"date": "어제"})


def _unfold(ics: str) -> list[str]:
    return ics.replace("\r\n ", "").split("\r\n")


def test_events_to_ics() -> None:
    events = [Event("a", "시험", "중간, 고사; 1차", "2026-12-09", "14:00", "자료구조", "범위: 1~5장\n지참: 계산기"),
              Event("b", "과제", "레포트", "2026-12-10")]
    ics = events_to_ics(events, "시험·과제")
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert all(len(line.encode("utf-8")) <= 75 for line in ics.split("\r\n"))
    lines = _unfold(ics)
    assert "DTSTART:20261209T140000" in lines
    assert "SUMMARY:[시험] 중간\\, 고사\\; 1차 - 자료구조" in lines
    assert "DESCRIPTION:범위: 1~5장\\n지참: 계산기" in lines
    assert "DTSTART;VALUE=DATE:20261210" in lines and "DTEND;VALUE=DATE:20261211" in lines


def test_timetable_to_ics() -> None:
    course = make_course("A100", name="자료구조", slots=block(MON, 1, 3) | {(WED, 5)})
    ics = timetable_to_ics([course, REMOTE], date(2026, 9, 1), date(2026, 12, 14))
    lines = _unfold(ics)
    starts = [line for line in lines if line.startswith("DTSTART")]
    assert starts == ["DTSTART:20260907T090000", "DTSTART:20260902T130000"]  # 첫 월요일·첫 수요일
    assert "DTEND:20260907T115000" in lines
    assert lines.count("RRULE:FREQ=WEEKLY;UNTIL=20261214T235959") == 2
    assert sum(1 for line in lines if line == "BEGIN:VEVENT") == 2  # 원격 강좌는 넣지 않음
    with pytest.raises(ValueError):
        timetable_to_ics([course], date(2026, 12, 1), date(2026, 9, 1))


def test_default_semester_dates() -> None:
    assert default_semester_dates("2026-2", TODAY) == (date(2026, 9, 1), date(2026, 12, 14))
    assert default_semester_dates("2027-1", TODAY) == (date(2027, 3, 2), date(2027, 6, 14))
    start, end = default_semester_dates("예시-mock", TODAY)
    assert start == date(2026, 11, 30) and (end - start).days == config.SEMESTER_WEEKS * 7 - 1


# ---------------------------------------------------------------------------
# 학점(평점) 계산기
# ---------------------------------------------------------------------------


def test_gpa_stats() -> None:
    records = [
        GradeRecord("2025-1", "자료구조", 3, "A+"),
        GradeRecord("2025-1", "글쓰기", 2, "B0", kind="교양"),
        GradeRecord("2025-2", "운영체제", 3, "A+", retake=True),  # 재이수: A0(4.0)까지
        GradeRecord("2025-2", "사회봉사", 1, "S"),
        GradeRecord("2025-2", "물리", 3, "F", kind="교양"),
        GradeRecord("2025-2", "체육", 1, "NP", kind="기타"),
        GradeRecord("2025-1", "옛 성적", 3, "D0", include=False),
        GradeRecord("2026-1", "예정", 3, ""),
    ]
    stats = gpa_stats(records)
    assert stats.gpa == pytest.approx((3 * 4.5 + 2 * 3.0 + 3 * 4.0 + 3 * 0) / 11)
    assert stats.major_gpa == pytest.approx((3 * 4.5 + 3 * 4.0) / 6)
    assert (stats.attempted, stats.earned, stats.planned) == (13, 9, 3)
    assert grade_points(GradeRecord("", "", 3, "P")) is None
    frame = semester_frame(records)
    assert frame["학기"].tolist() == ["2025-1", "2025-2", "2026-1", "전체"]
    assert frame.iloc[0]["평점평균"] == pytest.approx(round((13.5 + 6) / 5, 2))
    assert pd.isna(frame.iloc[2]["평점평균"]) and frame.iloc[2]["예정 학점"] == 3


def test_needed_average() -> None:
    stats = gpa_stats([GradeRecord("1", "a", 10, "B0")])  # 3.0으로 10학점
    assert needed_average(stats, 3.5, 10) == pytest.approx(4.0)
    assert needed_average(stats, 3.0, 10) == pytest.approx(3.0)
    assert needed_average(stats, 4.5, 2) > config.GPA_MAX  # 닿을 수 없음
    assert needed_average(stats, 3.5, 0) is None


def test_records_frame_round_trip() -> None:
    records = [GradeRecord("2025-1", "자료구조", 3, "A0", "전공", False, True)]
    frame = records_frame(records)
    blank = pd.DataFrame([{"학기": None, "과목명": None, "학점": None, "성적": None, "구분": None, "재이수": None, "계산 포함": None}])
    bad = pd.DataFrame([{"학기": "x", "과목명": "이상한 줄", "학점": "많이", "성적": "A0", "구분": "전공", "재이수": False, "계산 포함": True}])
    again, problems = records_from_frame(pd.concat([frame, blank, bad], ignore_index=True))
    assert again == records
    assert len(problems) == 1 and problems[0].startswith("3번째 줄")
    assert record_from_dict({"credits": 3, "grade": "Z", "kind": "?"}).grade == ""


# ---------------------------------------------------------------------------
# 사용자 데이터 보관
# ---------------------------------------------------------------------------


def test_links(tmp_path: Path) -> None:
    store = UserDataStore(tmp_path)
    assert store.links() == list(config.DEFAULT_LINKS)
    problems = store.set_links([("수강신청", "https://sugang.example.ac.kr"), ("나쁜", "javascript:alert(1)"), ("", "")])
    assert len(problems) == 1 and "나쁜" in problems[0]
    assert store.links() == [("수강신청", "https://sugang.example.ac.kr")]
    assert not valid_link("https://a b") and valid_link("http://localhost:8501")


def test_planner_round_trip(tmp_path: Path) -> None:
    store = UserDataStore(tmp_path)
    sid = "2026-2"
    custom = make_custom_course("직접001", "스터디", 0, "기타", block(FRI, 7, 8))
    store.add_custom_course(sid, custom)
    store.add_custom_course(sid, make_custom_course("직접001", "스터디(수정)", 1, "기타", []))  # 같은 코드는 바꾼다
    first = SavedTimetable.new("A", [MORNING])
    second = SavedTimetable.new("B", [AFTERNOON])
    store.save_timetable(sid, first)
    store.save_timetable(sid, second)
    store.save_timetable(sid, first.with_courses([MORNING, TUESDAY], "A2"))  # 자리는 그대로
    store.save_events(sid, [new_event("시험", "중간고사", date(2026, 10, 20))])

    planner = UserDataStore(tmp_path).planner(sid)
    assert [c.name for c in planner.custom_courses] == ["스터디(수정)"]
    assert [t.name for t in planner.timetables] == ["A2", "B"]
    assert len(planner.timetable(first.id).courses) == 2
    assert [e.title for e in planner.events] == ["중간고사"]
    store.delete_timetable(sid, second.id)
    store.delete_custom_course(sid, "직접001")
    planner = store.planner(sid)
    assert [t.name for t in planner.timetables] == ["A2"] and planner.custom_courses == []


def test_gpa_records_storage(tmp_path: Path) -> None:
    store = UserDataStore(tmp_path)
    assert store.gpa_records() == ([], [])
    records = [GradeRecord("2025-1", "자료구조", 3, "A0")]
    store.save_gpa_records(records)
    assert store.gpa_records() == (records, [])
    data = json.loads((tmp_path / config.GPA_FILE).read_text(encoding="utf-8"))
    data["records"].append({"credits": "많이"})
    (tmp_path / config.GPA_FILE).write_text(json.dumps(data), encoding="utf-8")
    loaded, problems = store.gpa_records()
    assert loaded == records and len(problems) == 1


def test_broken_files_are_kept_aside(tmp_path: Path) -> None:
    store = UserDataStore(tmp_path)
    path = tmp_path / config.SEMESTERS_DIR / "2026-2" / config.PLANNER_FILE
    path.parent.mkdir(parents=True)
    path.write_text("{깨진 json", encoding="utf-8")
    assert store.planner("2026-2").timetables == []
    assert not path.exists()
    assert len(list(path.parent.glob(f"{config.PLANNER_FILE}.broken-*"))) == 1
    planner_data = {"custom_courses": [{"code": "x"}], "events": [{"date": "?"}], "timetables": ["x", {"name": "A"}]}
    path.write_text(json.dumps(planner_data), encoding="utf-8")
    planner = store.planner("2026-2")
    assert len(planner.problems) == 2 and [t.name for t in planner.timetables] == ["A"]
