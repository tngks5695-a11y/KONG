"""Phase 6: 내 시간표(스냅숏, 직접 추가, 되살리기, 추가·교체 후보, 공유 코드) 테스트."""

from __future__ import annotations

import base64
import json
import zlib
from dataclasses import replace

import pytest

from tests.course_factory import FRI, MON, SAT, TUE, WED, block, make_course
from timetable import config
from timetable.models import Category, TimeStatus
from timetable.mytable import (
    KIND_COURSE,
    KIND_SECTION,
    SavedTimetable,
    add_courses,
    addable_courses,
    check_additions,
    clean_text,
    course_from_dict,
    course_to_dict,
    credit_summary,
    decode_share,
    default_timetable_name,
    encode_share,
    find_conflicts,
    is_custom,
    make_custom_course,
    next_custom_code,
    pick_key,
    remove_courses,
    resolve_courses,
    share_file_bytes,
    swap_course,
    swap_options,
    update_picks,
)
from timetable.parser import format_slots

DS1 = replace(make_course("A100", "01", name="자료구조", slots=block(MON, 1, 3)), room="공101", professor="가교수")
DS2 = make_course("A100", "02", name="자료구조", slots=block(TUE, 1, 3))
OS = make_course("B200", name="운영체제", slots=block(MON, 2, 3))  # DS1과 겹침
DB = make_course("C300", name="데이터베이스", slots=block(WED, 5, 6))
ART = make_course("G100", name="미술의이해", category=Category.GENERAL, slots=block(FRI, 1, 2))
REMOTE = make_course("G900", name="원격교양", category=Category.GENERAL)
OCU1 = make_course("O1", name="(타)생활법률", category=Category.GENERAL)
OCU2 = make_course("O2", name="(타)경제학", category=Category.GENERAL)
CATALOG = [DS1, DS2, OS, DB, ART, REMOTE, OCU1, OCU2]


# ---------------------------------------------------------------------------
# 스냅숏
# ---------------------------------------------------------------------------


def test_snapshot_round_trip() -> None:
    restored = course_from_dict(json.loads(json.dumps(course_to_dict(DS1))))
    assert restored.key == DS1.key and restored.slots == DS1.slots and restored.time_mask == DS1.time_mask
    assert (restored.name, restored.room, restored.professor, restored.category) == ("자료구조", "공101", "가교수", Category.MAJOR)
    remote = course_from_dict(course_to_dict(REMOTE))
    assert remote.time_status is TimeStatus.ONLINE and remote.is_online and remote.remote


def test_snapshot_keeps_saturday_clash() -> None:
    night = make_course("N1", slots={(SAT, 10)})
    restored = course_from_dict(course_to_dict(night))
    day_class = make_course("D1", slots={(SAT, 5)})
    assert restored.conflicts_with(day_class) or day_class.conflicts_with(restored)


@pytest.mark.parametrize(
    "change",
    [
        {"name": ""},
        {"code": None},
        {"slots": [[9, 1]]},
        {"slots": [[0, 99]]},
        {"slots": [["월", 1]]},
        {"slots": "월1"},
        {"credits": "3"},
        {"credits": True},
        {"credits": config.COURSE_MAX_CREDITS + 1},
    ],
)
def test_snapshot_validation(change: dict) -> None:
    with pytest.raises(ValueError):
        course_from_dict({**course_to_dict(DS1), **change})


def test_snapshot_cleans_text_and_unknown_values() -> None:
    data = {**course_to_dict(DS1), "name": "자료\x00구조\n" + "가" * 500, "status": "???", "category": "?",
            "category_raw": "전공필수", "grade": [2, "x", 99, True]}
    course = course_from_dict(data)
    assert course.name.startswith("자료 구조") and len(course.name) == config.TEXT_FIELD_MAX
    assert course.category is Category.MAJOR  # 원문 이수구분으로 다시 판별
    assert course.grade == frozenset({2})
    assert clean_text(["리스트"]) == "" and clean_text(3.5) == "3.5"


# ---------------------------------------------------------------------------
# 직접 추가
# ---------------------------------------------------------------------------


def test_custom_course() -> None:
    course = make_custom_course("직접001", "토익 스터디", 2, "교양선택", {(FRI, 7), (FRI, 8)}, room="도서관", professor="-")
    assert is_custom(course) and course.section == config.CUSTOM_SECTION
    assert course.category is Category.GENERAL and course.raw_time == "금7-8"
    assert course.time_status is TimeStatus.SCHEDULED and not course.is_online
    remote = make_custom_course("직접002", "온라인 강의", 3, "전공선택", [], remote=True)
    assert remote.time_status is TimeStatus.ONLINE and remote.category is Category.MAJOR
    assert make_custom_course("직접003", "현장 활동", 1, "기타", []).time_status is TimeStatus.EMPTY
    with pytest.raises(ValueError, match="과목명"):
        make_custom_course("직접004", "  ", 3, "전공선택", [])
    with pytest.raises(ValueError):
        make_custom_course("직접005", "x", config.CUSTOM_MAX_CREDITS + 1, "전공선택", [])


def test_next_custom_code() -> None:
    assert next_custom_code(["A100"]) == "직접001"
    assert next_custom_code(["직접001", "직접003"]) == "직접002"
    assert next_custom_code([f"직접{i:03d}" for i in range(1, 6)]) == "직접006"


def test_default_timetable_name() -> None:
    assert default_timetable_name([]) == "시간표 A"
    assert default_timetable_name(["시간표 A", "시간표 B"]) == "시간표 C"


# ---------------------------------------------------------------------------
# 저장한 시간표 되살리기
# ---------------------------------------------------------------------------


def test_resolve_uses_current_data_and_reports_changes() -> None:
    saved = SavedTimetable.new("내 시간표", [DS1, DB, REMOTE])
    moved = replace(DB, slots=frozenset(block(WED, 7, 8)), time_mask=make_course("x", slots=block(WED, 7, 8)).time_mask)
    catalog = {c.key: c for c in [DS1, moved]}
    courses, notes = resolve_courses(saved.courses, catalog)
    assert [c.key for c in courses] == [DS1.key, DB.key, REMOTE.key]
    assert courses[1] is moved
    assert any("강의시간이 바뀌었습니다 (수5-6 → 수7-8)" in n for n in notes)
    assert any("원격교양" in n and "지금 학기 데이터에 없어" in n for n in notes)


def test_resolve_reports_room_change_and_skips_broken() -> None:
    renamed = replace(DS1, room="공202")
    snapshots = [course_to_dict(DS1), {"code": "X"}, course_to_dict(DS1)]
    courses, notes = resolve_courses(snapshots, {DS1.key: renamed})
    assert courses == [renamed]  # 같은 강좌가 두 번 있어도 한 번만
    assert any("강의실이 바뀌었습니다" in n for n in notes) and any("읽지 못한 과목" in n for n in notes)


def test_saved_timetable_dict_round_trip() -> None:
    saved = SavedTimetable.new("시간표 A", [DS1])
    again = SavedTimetable.from_dict(json.loads(json.dumps(saved.to_dict())))
    assert again == saved
    renamed = saved.with_courses([DS1, DB], "시간표 B")
    assert renamed.id == saved.id and renamed.name == "시간표 B" and len(renamed.courses) == 2


# ---------------------------------------------------------------------------
# 추가·교체·빼기
# ---------------------------------------------------------------------------


def test_addable_courses() -> None:
    current = [DS1]
    found = {c.key for c in addable_courses(current, CATALOG)}
    assert DS2.key not in found  # 같은 과목(분반 바꾸기는 교체에서)
    assert OS.key not in found  # 시간 겹침
    assert {DB.key, ART.key, REMOTE.key, OCU1.key, OCU2.key} <= found
    limited = {c.key for c in addable_courses(current, CATALOG, max_credits=5)}
    assert limited == set()  # 3학점 + 3학점 > 5
    with_ocu = {c.key for c in addable_courses([DS1, OCU1], CATALOG)}
    assert OCU2.key not in with_ocu  # 타대학은 학기당 1과목


def test_swap_options_put_sections_first() -> None:
    options = swap_options([DS1, DB], DS1, CATALOG)
    assert options[0].kind == KIND_SECTION and options[0].course.key == DS2.key
    kinds = {o.course.key: o.kind for o in options}
    assert kinds[OS.key] == KIND_COURSE  # DS1을 빼면 월2-3이 비어 들어갈 수 있다
    assert DS1.key not in kinds and DB.key not in kinds


def test_add_remove_swap() -> None:
    courses = add_courses([DS1], [DB, ART])
    assert [c.key for c in courses] == [DS1.key, DB.key, ART.key]
    assert add_courses(courses, [DB]) == courses  # 이미 있으면 그대로
    with pytest.raises(ValueError, match="운영체제은\\(는\\) 자료구조\\(월1-3\\)와\\(과\\) 겹칩니다"):
        add_courses(courses, [OS])
    swapped = swap_course(courses, DS1.key, DS2)
    assert DS2 in swapped and DS1 not in swapped
    assert remove_courses(swapped, [DB.key, ART.key]) == [DS2]
    assert find_conflicts([DS1, DB], OS) == [DS1]
    assert find_conflicts([DS1], DS2) == [DS1]  # 같은 과목


def test_same_course_message_says_section() -> None:
    """같은 과목의 다른 분반을 넣으려 하면 '시간이 겹친다'가 아니라 분반이 둘이라고 알려 준다."""
    with pytest.raises(ValueError, match="자료구조 02반: 같은 과목의 01반이 이미 있습니다"):
        add_courses([DS1], [DS2])


def test_check_additions_reports_each_problem() -> None:
    """여러 과목을 한꺼번에 넣기 전 검사: 고른 것끼리 같은 과목·시간 겹침, 학점 상한, 타대학 1과목."""
    cheap = make_course("H1", name="체육", credits=1, slots=block(SAT, 1, 1))
    check = check_additions([DB], [DS1, DS2, OS, OCU1, OCU2, ART, cheap, DB], max_credits=13)
    assert [c.key for c in check.ok] == [DS1.key, OCU1.key, ART.key, cheap.key]
    reasons = {c.key: reason for c, reason in check.skipped}
    assert "같은 과목의 01반과 겹칩니다(함께 고른 분반" in reasons[DS2.key]
    assert "자료구조(월1-3)와(과) 시간이 겹칩니다" in reasons[OS.key]
    assert "타대학(OCU)" in reasons[OCU2.key]
    assert reasons[DB.key] == "이미 시간표에 있습니다."
    assert check.total == 13 and not check.clean

    capped = check_additions([DB], [ART, DS1], max_credits=7)
    assert [c.key for c in capped.ok] == [ART.key]
    assert "학점 상한 7학점을 넘습니다(지금까지 6학점 + 3학점)" in capped.skipped[0][1]

    in_table = check_additions([DS1], [DS2])
    assert "시간표에 있는 분반" in in_table.skipped[0][1]
    assert check_additions([DS1], [DB]).clean


def test_update_picks_keeps_picks_across_tables() -> None:
    """담은 과목: 표에서 바뀐 체크만 반영하고, 지금 표에 없는 담은 과목은 그대로 둔다."""
    first = ["A|01", "B|01", "C|01"]
    picks = update_picks([], first, previous=[], current=[0, 2])
    assert picks == ["A|01", "C|01"]
    second = ["D|01", "E|01"]  # 검색어를 바꿔 다른 표
    picks = update_picks(picks, second, previous=[], current=[1])
    assert picks == ["A|01", "C|01", "E|01"]
    picks = update_picks(picks, first, previous=[0, 2], current=[2])  # 처음 표로 돌아와 A를 해제
    assert picks == ["C|01", "E|01"]
    assert update_picks(picks, first, previous=[2], current=[2, 9]) == picks  # 범위 밖 행 번호는 무시
    assert pick_key(DS1) == "A100|01"


def test_credit_summary() -> None:
    summary = credit_summary([DS1, ART, REMOTE, make_course("E1", category=Category.OTHER, credits=2, slots=block(TUE, 7, 7))])
    assert (summary.total, summary.major, summary.general, summary.other) == (11, 3, 6, 2)
    assert (summary.count, summary.unscheduled) == (4, 1)


# ---------------------------------------------------------------------------
# 공유 코드
# ---------------------------------------------------------------------------


def test_share_round_trip_code_link_and_file() -> None:
    courses = [DS1, ART, REMOTE]
    code = encode_share("내 시간표", "2026학년도 2학기", courses)
    assert set(code) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    for data in (code, f"  {code[:20]}\n{code[20:]}  ", f"http://localhost:8501/?share={code}", f"?share={code}",
                 share_file_bytes("내 시간표", "2026학년도 2학기", courses),
                 share_file_bytes("내 시간표", "2026학년도 2학기", courses).decode("utf-8")):
        shared = decode_share(data)
        assert shared.name == "내 시간표" and shared.semester == "2026학년도 2학기"
        assert [c.key for c in shared.courses] == [c.key for c in courses]
        assert [format_slots(c.slots) for c in shared.courses] == ["월1-3", "금1-2", ""]
    payload = json.loads(share_file_bytes("x", "y", [DS1]))
    assert "notes" not in payload["courses"][0] and "dept" not in payload["courses"][0]  # 보이는 정보만


def _code(payload: object) -> str:
    raw = json.dumps(payload).encode("utf-8")
    return base64.urlsafe_b64encode(zlib.compress(raw)).decode("ascii")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ("", "붙여 넣어"),
        ("!!!not-base64!!!", "형식"),
        (_code([1, 2]), "버전"),
        (_code({"v": 99, "courses": []}), "버전"),
        (_code({"v": 1, "courses": "x"}), "강좌 목록"),
        (_code({"v": 1, "courses": [course_to_dict(DS1)] * (config.SHARE_MAX_COURSES + 1)}), "강좌 목록"),
        (_code({"v": 1, "courses": [{**course_to_dict(DS1), "slots": [[0, 99]]}]}), "범위"),
        ("A" * (config.SHARE_MAX_CODE_LENGTH + 1), "너무 깁니다"),
        ("http://x/?other=1", "형식"),
        ("http://x/?share=", "찾지 못했습니다"),
    ],
)
def test_share_rejects_bad_input(data: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        decode_share(data)


def test_share_rejects_decompression_bomb() -> None:
    bomb = base64.urlsafe_b64encode(zlib.compress(b"{" + b" " * (config.SHARE_MAX_JSON_BYTES * 5) + b"}", 9)).decode()
    assert len(bomb) < config.SHARE_MAX_CODE_LENGTH  # 코드는 짧지만 풀면 큼
    with pytest.raises(ValueError, match="너무 큽니다"):
        decode_share(bomb)
    with pytest.raises(ValueError, match="너무 큽니다"):
        decode_share(b" " * (config.SHARE_MAX_JSON_BYTES + 1))
