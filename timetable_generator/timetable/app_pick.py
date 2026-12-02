"""'시간표 만들기'의 개설강좌 표: 학과·학년·이수구분·검색으로 거른 강좌를 체크해서
반드시 넣을 과목·뺄 과목·이미 들은 과목으로 보내거나 지정을 푼다(왼쪽 '과목 지정' 칸과 같은 값을 쓴다).
"""

from __future__ import annotations

import zlib
from typing import MutableMapping, Sequence

import streamlit as st

from timetable import config
from timetable.app_pages import AppContext, selected_rows
from timetable.models import Course
from timetable.views import candidate_frame, hidden_by_filter, table_order
from timetable.widgets import course_filter_widgets

MARK_REQUIRED = "필수"
MARK_EXCLUDED = "제외"
MARK_DONE = "들음"
#: 지정 → 왼쪽 '과목 지정' 칸 키 앞부분(뒤에 _학기 id).
MARK_PREFIXES = {MARK_REQUIRED: "req", MARK_EXCLUDED: "exc", MARK_DONE: "done"}
TABLE_PREFIX = "cat"


def apply_mark(
    state: MutableMapping, sid: str, mark: str | None, codes: Sequence[str], pins: dict[str, list[str]] | None = None
) -> None:
    """과목들을 한 지정(필수·제외·들음)으로 옮긴다. 다른 지정에서는 빼고, mark가 None이면 모든 지정에서 뺀다.

    pins: 반드시 넣을 과목 중 분반 일부만 고른 과목 → 그 분반들('분반' 칸 값). 없으면 분반 지정을 푼다(모든 분반).
    """
    pins = pins or {}
    lists = {name: list(state.get(f"{prefix}_{sid}") or []) for name, prefix in MARK_PREFIXES.items()}
    for code in codes:
        for name, values in lists.items():
            if name != mark and code in values:
                values.remove(code)
        if mark is not None and code not in lists[mark]:
            lists[mark].append(code)
        pin_key = f"pin_{sid}_{code}"
        if mark == MARK_REQUIRED and code in pins:
            state[pin_key] = list(pins[code])
        elif pin_key in state:
            del state[pin_key]
    for name, prefix in MARK_PREFIXES.items():
        state[f"{prefix}_{sid}"] = lists[name]


def mark_label(state: MutableMapping, sid: str, course: Course, section_count: int) -> str:
    """표의 '지정' 칸: 필수(분반 지정이면 이 분반·다른 분반)·제외·들음·빈칸."""
    if course.code in (state.get(f"req_{sid}") or []):
        pinned = state.get(f"pin_{sid}_{course.code}") or []
        if pinned and len(pinned) < section_count:
            return f"{MARK_REQUIRED}(이 분반)" if course.section in pinned else f"{MARK_REQUIRED}(다른 분반)"
        return MARK_REQUIRED
    if course.code in (state.get(f"exc_{sid}") or []):
        return MARK_EXCLUDED
    if course.code in (state.get(f"done_{sid}") or []):
        return MARK_DONE
    return ""


def _mark(sid: str, mark: str | None, codes: list[str], pins: dict[str, list[str]], message: str) -> None:
    """(버튼 콜백) 지정을 바꾸고 표 체크를 지운다."""
    apply_mark(st.session_state, sid, mark, codes, pins)
    st.session_state[f"cat_ver_{sid}"] = st.session_state.get(f"cat_ver_{sid}", 0) + 1
    st.session_state["toast"] = message


def picked_pins(picked: Sequence[Course], courses: Sequence[Course]) -> tuple[list[str], dict[str, list[str]]]:
    """체크한 강좌 → (과목코드 목록, 분반 일부만 고른 과목의 분반)."""
    codes = list(dict.fromkeys(c.code for c in picked))
    pins: dict[str, list[str]] = {}
    for code in codes:
        chosen = sorted({c.section for c in picked if c.code == code})
        every = {c.section for c in courses if c.code == code}
        if len(chosen) < len(every):
            pins[code] = chosen
    return codes, pins


def catalog_section(ctx: AppContext, expanded: bool) -> None:
    """개설강좌 표에서 체크해 과목 지정."""
    sid = ctx.sid
    courses = list(ctx.courses)
    with st.expander("개설강좌 표에서 과목 고르기 (체크해서 반드시 넣기·빼기·이미 들음)", expanded=expanded):
        st.caption(
            "학과·학년·이수구분·검색으로 좁힌 뒤 표에서 체크하고 아래 버튼을 누르세요. 왼쪽 '과목 지정' 칸에 바로 들어가고 "
            "× 로 뺄 수 있습니다. 같은 과목의 분반 일부만 체크하고 '반드시 넣기'를 누르면 그 분반으로 지정합니다."
        )
        keep = course_filter_widgets(
            courses, sid, TABLE_PREFIX, departments=list(st.session_state.get(f"dept_{sid}") or []),
            grades=list(st.session_state.get("grades") or []),
        )
        rows = sorted((c for c in courses if keep(c)), key=table_order)
        shown = rows[: config.CATALOG_TABLE_ROWS]
        more = f" (앞 {len(shown)}개만 보입니다. 검색으로 좁히세요)" if len(rows) > len(shown) else ""
        hidden = hidden_by_filter(courses, keep)
        hint = f" · 학과·학년 조건을 빼면 {hidden}개가 더 있습니다(위 칸을 비워 보세요)" if hidden else ""
        st.caption(f"강좌 {len(rows):,}개{more}{hint}")
        counts: dict[str, int] = {}
        for course in courses:
            counts[course.code] = counts.get(course.code, 0) + 1
        marks = [mark_label(st.session_state, sid, c, counts[c.code]) for c in shown]
        fingerprint = zlib.crc32("|".join(f"{c.code}-{c.section}" for c in shown).encode("utf-8"))
        event = st.dataframe(
            candidate_frame(shown, marks, lead="지정"), hide_index=True, on_select="rerun", selection_mode="multi-row",
            key=f"cat_table_{sid}_{st.session_state.get(f'cat_ver_{sid}', 0)}_{fingerprint}",
        )
        picked = [shown[i] for i in selected_rows(event) if i < len(shown)]
        codes, pins = picked_pins(picked, courses)
        n = len(codes)
        cols = st.columns(4)
        cols[0].button(f"반드시 넣기 ({n})", type="primary", disabled=not codes, key=f"cat_req_{sid}", on_click=_mark,
                       args=(sid, MARK_REQUIRED, codes, pins, f"{n}과목을 '반드시 넣을 과목'에 넣었습니다."))
        cols[1].button(f"빼기 ({n})", disabled=not codes, key=f"cat_exc_{sid}", on_click=_mark,
                       args=(sid, MARK_EXCLUDED, codes, {}, f"{n}과목을 '뺄 과목'에 넣었습니다."))
        cols[2].button(f"이미 들음 ({n})", disabled=not codes, key=f"cat_done_{sid}", on_click=_mark,
                       args=(sid, MARK_DONE, codes, {}, f"{n}과목을 '이미 들은 과목'에 넣었습니다."))
        cols[3].button(f"지정 해제 ({n})", disabled=not codes, key=f"cat_clear_{sid}", on_click=_mark,
                       args=(sid, None, codes, {}, f"{n}과목의 지정을 풀었습니다."))
