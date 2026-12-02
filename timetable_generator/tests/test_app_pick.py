"""Phase 8: 시간표 만들기 '개설강좌 표'의 지정(반드시 넣기·빼기·이미 들음·지정 해제)."""

from __future__ import annotations

from tests.course_factory import MON, TUE, WED, block, make_course
from timetable.app_pick import MARK_DONE, MARK_EXCLUDED, MARK_REQUIRED, apply_mark, mark_label, picked_pins

SID = "2026-2"
A1 = make_course("A100", "01", name="자료구조", slots=block(MON, 1, 3))
A2 = make_course("A100", "02", name="자료구조", slots=block(TUE, 1, 3))
A3 = make_course("A100", "03", name="자료구조", slots=block(WED, 1, 3))
B1 = make_course("B200", name="운영체제", slots=block(WED, 5, 6))
COURSES = [A1, A2, A3, B1]


def test_apply_mark_moves_between_lists() -> None:
    state: dict = {f"exc_{SID}": ["A100"], f"done_{SID}": ["B200"], f"pin_{SID}_B200": ["01"]}
    apply_mark(state, SID, MARK_REQUIRED, ["A100", "B200"], {"A100": ["01", "02"]})
    assert state[f"req_{SID}"] == ["A100", "B200"]
    assert state[f"exc_{SID}"] == [] and state[f"done_{SID}"] == []  # 다른 지정에서는 빠진다
    assert state[f"pin_{SID}_A100"] == ["01", "02"]
    assert f"pin_{SID}_B200" not in state  # 분반 일부만 고르지 않았으면 분반 지정을 푼다
    apply_mark(state, SID, MARK_DONE, ["A100"])
    assert state[f"req_{SID}"] == ["B200"] and state[f"done_{SID}"] == ["A100"]
    assert f"pin_{SID}_A100" not in state
    apply_mark(state, SID, MARK_EXCLUDED, ["A100"])
    assert state[f"exc_{SID}"] == ["A100"] and state[f"done_{SID}"] == []
    apply_mark(state, SID, None, ["A100", "B200"])  # 지정 해제
    assert state[f"req_{SID}"] == state[f"exc_{SID}"] == state[f"done_{SID}"] == []


def test_mark_label_and_pins() -> None:
    codes, pins = picked_pins([A1, A2, B1], COURSES)
    assert codes == ["A100", "B200"] and pins == {"A100": ["01", "02"]}  # B200은 분반이 하나뿐
    state: dict = {}
    apply_mark(state, SID, MARK_REQUIRED, codes, pins)
    assert [mark_label(state, SID, c, 3) for c in (A1, A2, A3)] == ["필수(이 분반)", "필수(이 분반)", "필수(다른 분반)"]
    assert mark_label(state, SID, B1, 1) == "필수"
    apply_mark(state, SID, MARK_DONE, ["B200"])
    assert mark_label(state, SID, B1, 1) == "들음"
    apply_mark(state, SID, MARK_EXCLUDED, ["B200"])
    assert mark_label(state, SID, B1, 1) == "제외"
    apply_mark(state, SID, None, ["B200"])
    assert mark_label(state, SID, B1, 1) == ""
    _, all_sections = picked_pins([A1, A2, A3], COURSES)
    assert all_sections == {}  # 모든 분반을 고르면 분반 지정 없음
