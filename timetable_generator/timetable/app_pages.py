"""Streamlit 화면의 메뉴별 페이지: 내 시간표(편집·저장·출력·공유), 비교·공강, 시험·과제 D-day,
학점 계산기, 데이터 확인. app.py가 메뉴에 따라 부른다.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Callable, Sequence

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from timetable import config
from timetable.agenda import (
    agenda_frame,
    days_left,
    dday_label,
    default_semester_dates,
    events_to_ics,
    new_event,
    sorted_events,
    timetable_to_ics,
)
from timetable.catalog import CatalogData, Semester, SemesterStore
from timetable.exporter import export_combinations
from timetable.freetime import common_free_blocks, free_blocks, free_frame, free_summary
from timetable.gpa import (
    GRADE_CHOICES,
    GradeRecord,
    gpa_stats,
    needed_average,
    records_frame,
    records_from_frame,
    semester_frame,
)
from timetable.models import Category, Course
from timetable.mytable import (
    KIND_SECTION,
    SavedTimetable,
    SharedTimetable,
    add_courses,
    addable_courses,
    check_additions,
    course_to_dict,
    credit_summary,
    decode_share,
    default_timetable_name,
    encode_share,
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
from timetable.parser import TimeParseError, format_slots, parse_time
from timetable.scorer import Scorer
from timetable.solver import Combination
from timetable.userdata import Planner, UserDataStore
from timetable.views import (
    CourseFilter,
    candidate_frame,
    canvas_height,
    canvas_layout,
    combination_courses_frame,
    compare_frame,
    course_matrix,
    courses_frame,
    courses_timetable_html,
    hidden_by_filter,
    printable_html,
    table_order,
    timetable_canvas_html,
    timetable_warnings,
)
from timetable.widgets import course_filter_widgets, init_state, search_kwargs, selection_default_kwargs

if TYPE_CHECKING:  # 졸업 요건 모듈은 그 메뉴를 열 때만 읽는다(타입 표시에만 씀)
    from timetable.curriculum import AuditResult, Curriculum, CurriculumCourse, Requirement
    from timetable.profile import MyInfo

MENU_KEY = "menu"
PAGE_GENERATOR = "시간표 만들기"
PAGE_EDITOR = "내 시간표"
PAGE_COMPARE = "비교·공강"
PAGE_AGENDA = "시험·과제 D-day"
PAGE_GPA = "학점 계산기"
PAGE_GRADUATION = "졸업 요건"
PAGE_DATA = "데이터 확인"
PAGES = (PAGE_GENERATOR, PAGE_EDITOR, PAGE_COMPARE, PAGE_AGENDA, PAGE_GPA, PAGE_GRADUATION, PAGE_DATA)
SHARED_KEY = "shared_timetables"
SEARCH_KEY = "search"
KIND_NAMES = {Category.MAJOR: "전공", Category.GENERAL: "교양", Category.OTHER: "기타"}
_FILE_UNSAFE = re.compile(r'[\\/:*?"<>|\s]+')
_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~$])")


@dataclass
class AppContext:
    """페이지가 쓰는 데이터."""

    store: SemesterStore
    userdata: UserDataStore
    semester: Semester | None = None
    data: CatalogData | None = None
    planner: Planner | None = None
    courses: tuple[Course, ...] = ()  # 학기 강좌 + 직접 추가한 강좌
    catalog: dict[tuple[str, str], Course] | None = None
    palette: tuple[str, ...] = config.COURSE_COLORS  # 시간표 색 테마

    @property
    def sid(self) -> str:
        """학기 id(학기가 없으면 "")."""
        return self.semester.id if self.semester else ""


def md(text: object) -> str:
    """마크다운으로 보여 줄 글자의 특수 문자를 이스케이프한다(공유받은 이름 등 남이 쓴 글자에 쓴다)."""
    return _MD_SPECIAL.sub(r"\\\1", str(text))


def file_stem(text: str) -> str:
    """내려받는 파일 이름에 쓸 글자."""
    return _FILE_UNSAFE.sub("_", text).strip("_") or "timetable"


def embed_html(markup: str, height: int) -> None:
    """스크립트가 도는 HTML을 끼워 넣는다(최신 Streamlit은 st.iframe, 예전 버전은 components.html).

    넣는 값(과목명 등)은 views.timetable_canvas_html이 JSON으로 이스케이프해 스크립트 밖으로 나가지 못한다.
    """
    if hasattr(st, "iframe"):
        st.iframe(markup, height=height)
    else:
        components.html(markup, height=height, scrolling=True)


def selected_rows(event: Any) -> list[int]:
    """st.dataframe 선택 결과에서 행 번호(버전에 따라 속성·사전 모두)."""
    selection = getattr(event, "selection", None)
    if selection is None and isinstance(event, dict):
        selection = event.get("selection")
    rows = getattr(selection, "rows", None)
    if rows is None and isinstance(selection, dict):
        rows = selection.get("rows")
    return list(rows or [])


def course_label(course: Course) -> str:
    """선택 목록 라벨."""
    when = format_slots(course.slots) or course.time_status.value
    return f"{course.name} {course.section}반 · {when} · {course.credits:g}학점"


# ---------------------------------------------------------------------------
# 편집 중인 시간표(학기마다 하나, 세션에 보관)
# ---------------------------------------------------------------------------


def _draft_key(sid: str) -> str:
    return f"draft_{sid}"


def get_draft(sid: str, existing_names: Sequence[str] = ()) -> dict:
    """편집 중인 시간표: 이름, 연결된 저장 시간표 id, 강좌 스냅숏, 되돌리기 기록, 버전."""
    key = _draft_key(sid)
    if key not in st.session_state:
        st.session_state[key] = {
            "name": default_timetable_name(existing_names), "saved_id": None, "courses": [], "history": [], "version": 0,
        }
    return st.session_state[key]


def set_draft_courses(
    sid: str, snapshots: list[dict], *, name: str | None = None, saved_id: str | None | bool = False,
    record: bool = True,
) -> None:
    """편집 중인 시간표의 강좌를 바꾼다(되돌리기 기록에 이전 상태를 남김)."""
    draft = get_draft(sid)
    if record:
        draft["history"] = (draft["history"] + [draft["courses"]])[-config.EDIT_HISTORY_MAX:]
    else:
        draft["history"] = []
    draft["courses"] = snapshots
    if name is not None:
        draft["name"] = name
    if saved_id is not False:
        draft["saved_id"] = saved_id
    draft["version"] += 1


def open_in_editor(sid: str, snapshots: list[dict], name: str, saved_id: str | None = None) -> None:
    """(버튼 콜백) 시간표를 편집 화면으로 가져가고 메뉴를 바꾼다."""
    set_draft_courses(sid, snapshots, name=name, saved_id=saved_id, record=True)
    st.session_state[MENU_KEY] = PAGE_EDITOR


def save_new_timetable(root: str, sid: str, snapshots: list[dict], name: str) -> None:
    """(버튼 콜백) 시간표를 '내 시간표'로 저장한다."""
    from pathlib import Path

    store = UserDataStore(Path(root))
    planner = store.planner(sid)
    names = [t.name for t in planner.timetables]
    final = _unique_name(name, names)
    timetable = SavedTimetable.new(final, [])
    timetable.courses = list(snapshots)
    store.save_timetable(sid, timetable)
    st.session_state["toast"] = f"'{final}'(으)로 저장했습니다. '내 시간표' 메뉴에서 열 수 있습니다."


def _unique_name(name: str, others: Sequence[str]) -> str:
    if name not in others:
        return name
    number = 2
    while f"{name} ({number})" in others:
        number += 1
    return f"{name} ({number})"


# ---------------------------------------------------------------------------
# 내 시간표
# ---------------------------------------------------------------------------


def editor_page(ctx: AppContext) -> None:
    """편집 중인 시간표: 보기, 과목 추가·교체·빼기, 직접 추가, 저장·출력·공유."""
    st.header("내 시간표")
    if ctx.semester is None or ctx.planner is None or ctx.catalog is None:
        st.info("먼저 왼쪽에서 학기 데이터를 고르거나 올려 주세요.")
        return
    sid = ctx.sid
    saved = ctx.planner.timetables
    draft = get_draft(sid, [t.name for t in saved])
    courses, notes = resolve_courses(draft["courses"], ctx.catalog)

    _open_controls(ctx, draft)
    name = st.text_input("시간표 이름", value=draft["name"], max_chars=config.TEXT_FIELD_MAX,
                         key=f"draft_name_{sid}_{draft['version']}")
    draft["name"] = name.strip() or draft["name"]
    for note in notes:
        st.warning(md(note))

    summary = credit_summary(courses)
    cols = st.columns(5)
    cols[0].metric("총 학점", f"{summary.total:g}")
    cols[1].metric("전공", f"{summary.major:g}")
    cols[2].metric("교양", f"{summary.general:g}")
    cols[3].metric("기타", f"{summary.other:g}")
    cols[4].metric("과목 수", f"{summary.count}")
    if summary.unscheduled:
        cols[4].caption(f"원격·시간 없음 {summary.unscheduled}과목 포함")
    for warning in timetable_warnings(courses):
        st.warning(md(warning))
    _upcoming_events(ctx)

    show_free = st.toggle("공강(빈 시간) 표시", value=False, key=f"show_free_{sid}")
    blocks = free_blocks(courses) if show_free else []
    st.html(courses_timetable_html(courses, highlight=[s for b in blocks for s in b.slots], palette=ctx.palette))
    if show_free:
        for line in free_summary(blocks) or ["월~금 1~9교시에 빈 시간이 없습니다."]:
            st.caption(md(line))  # '6~9교시(14:00~17:50)'의 ~가 취소선이 되지 않게
    if not courses:
        st.info("아직 과목이 없습니다. 아래 '넣을 수 있는 과목'에서 고르거나, '시간표 만들기' 결과에서 '편집하기'를 누르세요.")

    _draft_actions(ctx, draft, courses)
    _remove_section(ctx, draft, courses)
    keep = _add_section(ctx, draft, courses)
    _swap_section(ctx, draft, courses, keep)
    _custom_course_section(ctx, draft, courses)
    if courses:
        _output_section(ctx, draft, courses)


def _open_controls(ctx: AppContext, draft: dict) -> None:
    sid = ctx.sid
    saved = ctx.planner.timetables
    left, middle, right = st.columns([3, 1, 1])
    if saved:
        options = {t.id: t.name for t in saved}
        current = draft["saved_id"] if draft["saved_id"] in options else next(iter(options))
        chosen = left.selectbox("저장한 시간표", list(options), index=list(options).index(current),
                                format_func=options.get, key=f"open_choice_{sid}")
        if middle.button("열기", key=f"open_{sid}"):
            timetable = ctx.planner.timetable(chosen)
            set_draft_courses(sid, timetable.courses, name=timetable.name, saved_id=timetable.id, record=False)
            st.rerun()
    else:
        left.caption("저장한 시간표가 아직 없습니다. 편집한 뒤 '저장'을 누르면 여기에서 다시 열 수 있습니다.")
    if right.button("새 시간표", key=f"new_{sid}"):
        set_draft_courses(sid, [], name=default_timetable_name([t.name for t in saved]), saved_id=None, record=False)
        st.rerun()


def _upcoming_events(ctx: AppContext) -> None:
    today = date.today()
    soon = [e for e in sorted_events(ctx.planner.events, today) if days_left(e, today) <= config.DDAY_SOON_DAYS]
    for event in soon:
        when = f"{event.day.month}/{event.day.day}" + (f" {event.time}" if event.time else "")
        st.info(md(f"{dday_label(days_left(event, today))} · [{event.kind}] {event.title}"
                   + (f" ({event.course})" if event.course else "") + f" · {when}"))


def _draft_actions(ctx: AppContext, draft: dict, courses: list[Course]) -> None:
    sid = ctx.sid
    saved = ctx.planner.timetables
    current = ctx.planner.timetable(draft["saved_id"]) if draft["saved_id"] else None
    changed = current is None or current.name != draft["name"] or [
        (c.get("code"), c.get("section")) for c in current.courses
    ] != [c.key for c in courses]
    cols = st.columns(5)
    if cols[0].button("되돌리기", disabled=not draft["history"], key=f"undo_{sid}"):
        draft["courses"] = draft["history"].pop()
        draft["version"] += 1
        st.rerun()
    if cols[1].button("모두 비우기", disabled=not courses, key=f"clear_{sid}"):
        set_draft_courses(sid, [])
        st.rerun()
    if cols[2].button("저장" + (" *" if changed and courses else ""), type="primary", disabled=not courses, key=f"save_{sid}"):
        others = [t.name for t in saved if t.id != draft["saved_id"]]
        name = _unique_name(draft["name"], others)
        timetable = current.with_courses(courses, name) if current else SavedTimetable.new(name, courses)
        ctx.userdata.save_timetable(sid, timetable)
        draft.update(saved_id=timetable.id, name=name)
        draft["version"] += 1
        st.session_state["toast"] = f"'{name}'을(를) 저장했습니다."
        st.rerun()
    if cols[3].button("다른 이름으로 저장", disabled=not courses, key=f"save_as_{sid}"):
        name = _unique_name(draft["name"], [t.name for t in saved])
        timetable = SavedTimetable.new(name, courses)
        ctx.userdata.save_timetable(sid, timetable)
        draft.update(saved_id=timetable.id, name=name)
        draft["version"] += 1
        st.session_state["toast"] = f"'{name}'(으)로 저장했습니다."
        st.rerun()
    if current is not None:
        with cols[4].popover("삭제"):
            st.write(f"'{md(current.name)}'을(를) 지울까요?")
            if st.button("정말 삭제", key=f"delete_tt_{sid}"):
                ctx.userdata.delete_timetable(sid, current.id)
                draft.update(saved_id=None)
                draft["version"] += 1
                st.rerun()
    if changed and courses:
        st.caption("* 저장하지 않은 변경이 있습니다." if current else "* 아직 저장하지 않은 시간표입니다.")


def _remove_section(ctx: AppContext, draft: dict, courses: list[Course]) -> None:
    if not courses:
        return
    st.subheader("들어 있는 과목")
    event = st.dataframe(
        combination_courses_frame(Combination(tuple(courses), 0.0)), hide_index=True, on_select="rerun",
        selection_mode="multi-row", key=f"current_table_{ctx.sid}_{draft['version']}",
    )
    picked = [courses[i] for i in selected_rows(event) if i < len(courses)]
    if st.button(f"선택한 과목 빼기 ({len(picked)}개)", disabled=not picked, key=f"remove_{ctx.sid}"):
        set_draft_courses(ctx.sid, [course_to_dict(c) for c in remove_courses(courses, [c.key for c in picked])])
        st.rerun()


def _credit_cap(sid: str) -> float:
    """내 시간표의 학점 상한 칸(처음 값은 '시간표 만들기'의 학점 범위 위쪽)."""
    default_max = float(st.session_state.get("credits", (0, config.REG_MAX_CREDITS))[1])
    init_state(f"add_max_{sid}", default_max)
    left, _ = st.columns([1, 3])
    value = left.number_input("학점 상한", 1.0, float(config.REG_MAX_WITH_CARRYOVER), step=config.CREDIT_STEP, key=f"add_max_{sid}",
                              help="이 학점을 넘는 강좌는 후보에서 빼고, 담은 과목을 더할 때도 이 상한을 지킵니다.")
    return float(value)


def _bump(key: str) -> None:
    st.session_state[key] = st.session_state.get(key, 0) + 1


def _picks_changed(sid: str, picks: list[str], *, table: bool) -> None:
    """담은 과목을 바꾼다. 표에서 바꾼 것이 아니면 표를 새로 그려 체크 표시를 맞춘다."""
    st.session_state[f"picks_{sid}"] = picks
    if not table:
        _bump(f"picks_table_ver_{sid}")


def _add_section(ctx: AppContext, draft: dict, courses: list[Course]) -> CourseFilter:
    """넣을 수 있는 과목 표, 담은 과목, 추가 전 검사. 반환: 고른 필터(교체 후보에도 쓴다)."""
    sid = ctx.sid
    st.subheader("넣을 수 있는 과목")
    st.caption("지금 시간표와 시간이 겹치지 않고, 같은 과목이 없고, 학점 상한 안에 들어가는 강좌입니다. 체크한 강좌는 "
               "'담은 과목'에 모이고 검색어를 바꿔도 남습니다. 다 고른 뒤 추가하세요.")
    keep = course_filter_widgets(ctx.courses, sid, "add", departments=list(st.session_state.get(f"dept_{sid}") or []),
                                 grades=list(st.session_state.get("grades") or []))
    max_credits = _credit_cap(sid)
    addable = addable_courses(courses, ctx.courses, max_credits)
    candidates = sorted((c for c in addable if keep(c)), key=table_order)
    shown = candidates[: config.EDITOR_CANDIDATE_ROWS]
    more = f" (앞 {len(shown)}개만 보입니다. 검색으로 좁히세요)" if len(candidates) > len(shown) else ""
    hidden = hidden_by_filter(addable, keep)
    hint = f" · 학과·학년 조건을 빼면 {hidden}개가 더 있습니다(위 칸을 비워 보세요)" if hidden else ""
    st.caption(f"후보 {len(candidates):,}개{more}{hint}")
    total = sum(c.credits for c in courses)
    if not candidates and total >= max_credits:
        st.info(f"지금 {total:g}학점으로 학점 상한({max_credits:g}학점)이 찼습니다. 상한을 올리거나 아래 "
                "'바꿀 수 있는 과목'에서 바꿔 보세요.")

    by_key = {pick_key(c): c for c in ctx.courses}
    picks = [k for k in st.session_state.get(f"picks_{sid}", []) if k in by_key]
    shown_keys = [pick_key(c) for c in shown]
    default_rows = [i for i, key in enumerate(shown_keys) if key in picks]
    fingerprint = zlib.crc32("|".join(shown_keys).encode("utf-8"))
    table_key = f"add_table_{sid}_{draft['version']}_{fingerprint}_{st.session_state.get(f'picks_table_ver_{sid}', 0)}"
    event = st.dataframe(candidate_frame(shown), hide_index=True, on_select="rerun", selection_mode="multi-row",
                         key=table_key, **selection_default_kwargs(default_rows))
    rows = selected_rows(event)
    previous = st.session_state.setdefault(f"picks_prev_{sid}", {})
    if table_key not in previous:  # 새로 그린 표: 처음 체크 상태를 기억해 두고 바뀐 것만 반영한다
        applied = default_rows if selection_default_kwargs(default_rows) else []
        previous.clear()
        previous[table_key] = rows or applied
    elif previous[table_key] != rows:
        picks = update_picks(picks, shown_keys, previous[table_key], rows)
        previous[table_key] = rows
        _picks_changed(sid, picks, table=True)

    # 칸 키에 담은 목록을 넣어, 어디서 바뀌든(표·칩·추가·비우기) 칸을 새로 만들어 예전 칸 값이 목록을 덮지 않게 한다.
    view_key = f"picks_view_{sid}_{zlib.crc32('|'.join(picks).encode('utf-8'))}"
    kept = st.multiselect(
        "담은 과목", picks, default=picks, format_func=lambda k: course_label(by_key[k]), key=view_key,
        help="표에서 체크한 강좌가 모입니다. × 로 뺄 수 있습니다.",
        **search_kwargs(placeholder="표에서 체크한 강좌가 여기에 모입니다"),
    )
    if kept != picks:
        _picks_changed(sid, list(kept), table=False)
        st.rerun()
    check = check_additions(courses, [by_key[k] for k in picks], max_credits)
    for course, reason in check.skipped:
        st.warning(md(f"{course.name} {course.section}반: {reason}"))
    if picks:
        added = sum(c.credits for c in check.ok)
        st.caption(f"담은 과목 {len(picks)}개 중 {len(check.ok)}개({added:g}학점)를 넣을 수 있습니다 → 넣으면 총 "
                   f"{check.total:g}학점 (상한 {max_credits:g}학점)")
    left, right, _ = st.columns([2, 1, 2])
    label = f"담은 과목 추가 ({len(check.ok)}개)" if check.clean else f"문제없는 {len(check.ok)}개만 추가"
    if left.button(label, type="primary", disabled=not check.ok, key=f"add_{sid}"):
        set_draft_courses(sid, [course_to_dict(c) for c in add_courses(courses, check.ok)])
        _picks_changed(sid, [], table=False)
        st.rerun()
    if right.button("담은 과목 비우기", disabled=not picks, key=f"picks_clear_{sid}"):
        _picks_changed(sid, [], table=False)
        st.rerun()
    return keep


def _swap_section(ctx: AppContext, draft: dict, courses: list[Course], keep: Callable[[Course], bool]) -> None:
    if not courses:
        return
    sid = ctx.sid
    st.subheader("바꿀 수 있는 과목")
    by_key = {c.key: c for c in courses}
    left, right = st.columns([3, 2])
    target_key = left.selectbox("바꿀 과목", list(by_key), format_func=lambda k: course_label(by_key[k]),
                                key=f"swap_target_{sid}_{draft['version']}")
    init_state(f"swap_same_{sid}", True)
    same_kind = right.checkbox("다른 과목은 같은 이수구분만", key=f"swap_same_{sid}")
    target = by_key[target_key]
    st.caption("다른 과목은 위 '넣을 수 있는 과목'의 학과·학년·이수구분·검색 조건도 따릅니다. 같은 과목의 다른 분반은 항상 보여 줍니다.")
    max_credits = float(st.session_state.get(f"add_max_{sid}", config.REG_MAX_CREDITS))
    options = [
        o for o in swap_options(courses, target, ctx.courses, max_credits)
        if o.kind == KIND_SECTION or (keep(o.course) and (not same_kind or o.course.category is target.category))
    ]
    shown = options[: config.EDITOR_CANDIDATE_ROWS]
    sections = sum(1 for o in options if o.kind == KIND_SECTION)
    st.caption(f"'{target.name}' 대신 넣을 수 있는 강좌: 다른 분반 {sections}개, 다른 과목 {len(options) - sections:,}개")
    event = st.dataframe(
        candidate_frame([o.course for o in shown], [o.kind for o in shown]), hide_index=True, on_select="rerun",
        selection_mode="single-row",
        key=f"swap_table_{sid}_{draft['version']}_{zlib.crc32(repr([o.course.key for o in shown]).encode('utf-8'))}",
    )
    rows = selected_rows(event)
    picked = shown[rows[0]] if rows and rows[0] < len(shown) else None
    label = f"'{picked.course.name} {picked.course.section}반'으로 바꾸기" if picked else "바꿀 강좌를 표에서 고르세요"
    if st.button(label, disabled=picked is None, key=f"swap_{sid}"):
        try:
            updated = swap_course(courses, target.key, picked.course)
        except ValueError as error:
            st.error(md(error))
        else:
            set_draft_courses(sid, [course_to_dict(c) for c in updated])
            st.rerun()


def _grid_frame() -> pd.DataFrame:
    periods = range(config.MIN_PERIOD, config.CUSTOM_GRID_LAST_PERIOD + 1)
    frame = pd.DataFrame({"교시": [config.DEFAULT_PERIOD_SCHEDULE.label(p) for p in periods]})
    for day in config.DAYS[: config.SATURDAY_INDEX + 1]:
        frame[day] = False
    return frame


def _grid_slots(frame: pd.DataFrame) -> set[tuple[int, int]]:
    slots = set()
    periods = list(range(config.MIN_PERIOD, config.CUSTOM_GRID_LAST_PERIOD + 1))
    for day_index, day in enumerate(config.DAYS[: config.SATURDAY_INDEX + 1]):
        if day not in frame:
            continue
        for row, value in enumerate(frame[day].tolist()):
            if bool(value) and row < len(periods):
                slots.add((day_index, periods[row]))
    return slots


def _custom_course_section(ctx: AppContext, draft: dict, courses: list[Course]) -> None:
    sid = ctx.sid
    with st.expander("엑셀에 없는 강의 직접 추가"):
        with st.form(f"custom_form_{sid}", clear_on_submit=True):
            name = st.text_input("과목명 *", max_chars=config.TEXT_FIELD_MAX)
            a, b, c = st.columns(3)
            credits = a.number_input("학점", 0.0, config.CUSTOM_MAX_CREDITS, config.CUSTOM_DEFAULT_CREDITS, config.CREDIT_STEP)
            category = b.selectbox("이수구분", config.CUSTOM_CATEGORY_CHOICES)
            professor = c.text_input("담당교수", max_chars=config.TEXT_FIELD_MAX)
            room = st.text_input("강의실", max_chars=config.TEXT_FIELD_MAX)
            st.caption("수업 시간: 표에서 칸을 체크하거나 아래에 직접 적으세요(둘 다 쓰면 합칩니다).")
            grid = st.data_editor(_grid_frame(), hide_index=True, disabled=["교시"], key=f"custom_grid_{sid}")
            time_text = st.text_input("강의시간 직접 입력 (예: 월1-3 수5, 화3,4)", max_chars=config.TEXT_FIELD_MAX)
            remote = st.checkbox("원격 수업(정해진 시간 없음)")
            add_now = st.checkbox("지금 편집 중인 시간표에 바로 넣기", value=True)
            submitted = st.form_submit_button("직접 추가")
        if submitted:
            _submit_custom_course(ctx, draft, courses, name, credits, category, professor, room, grid, time_text,
                                  remote, add_now)
        custom = ctx.planner.custom_courses
        if custom:
            st.markdown("**직접 추가한 강좌**")
            for course in custom:
                left, right = st.columns([5, 1])
                left.write(md(f"{course.code} · {course_label(course)} · {course.category_raw} · {course.room or '-'} · "
                              f"{course.professor or '-'}"))
                if right.button("지우기", key=f"del_custom_{sid}_{course.code}"):
                    ctx.userdata.delete_custom_course(sid, course.code)
                    st.rerun()


def _submit_custom_course(
    ctx: AppContext, draft: dict, courses: list[Course], name: str, credits: float, category: str, professor: str,
    room: str, grid: pd.DataFrame, time_text: str, remote: bool, add_now: bool,
) -> None:
    slots = _grid_slots(grid)
    if time_text.strip():
        try:
            parsed = parse_time(time_text)
        except TimeParseError as error:
            st.error(md(f"강의시간을 읽지 못했습니다: {error}"))
            return
        slots |= set(parsed.slots)
        rooms = ", ".join(parsed.rooms)
        room = room or rooms
    if not slots and not remote:
        st.error("수업 시간을 고르거나 '원격 수업'을 체크해 주세요.")
        return
    code = next_custom_code([c.code for c in ctx.courses])
    try:
        course = make_custom_course(code, name, credits, category, slots, room, professor, remote)
    except ValueError as error:
        st.error(md(error))
        return
    ctx.userdata.add_custom_course(ctx.sid, course)
    message = f"'{course.name}'({course.code})을(를) 추가했습니다."
    if add_now:
        try:
            set_draft_courses(ctx.sid, [course_to_dict(c) for c in add_courses(courses, [course])])
        except ValueError as error:
            message += f" 시간표에는 넣지 못했습니다: {error}"
    st.session_state["toast"] = message
    st.rerun()


def _output_section(ctx: AppContext, draft: dict, courses: list[Course]) -> None:
    sid = ctx.sid
    st.subheader("저장·출력·공유")
    title = f"{ctx.semester.label} · {draft['name']}"
    stem = file_stem(f"{ctx.semester.id}_{draft['name']}")
    layout = canvas_layout(courses, title, palette=ctx.palette)
    embed_html(timetable_canvas_html(layout, f"{stem}.png"), canvas_height(layout))
    scorer = Scorer()
    ordered = tuple(sorted(courses, key=lambda c: c.code))
    combo = Combination(ordered, scorer(ordered), breakdown=scorer.breakdown(ordered))
    cols = st.columns(3)
    cols[0].download_button(
        "엑셀 (.xlsx)", export_combinations([combo], labels=[draft["name"]], title=title, palette=ctx.palette),
        file_name=f"{stem}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"xlsx_{sid}",
    )
    cols[1].download_button(
        "인쇄용 페이지 (.html)",
        printable_html(title, courses, subtitle=ctx.semester.label, palette=ctx.palette).encode("utf-8"),
        file_name=f"{stem}.html", mime="text/html", key=f"html_{sid}",
    )
    cols[2].download_button(
        "공유 파일 (.json)", share_file_bytes(draft["name"], ctx.semester.label, courses), file_name=f"{stem}.json",
        mime="application/json", key=f"share_file_{sid}",
    )
    with st.expander("캘린더(.ics)로 내보내기 — 휴대폰·구글 캘린더에 매주 수업 넣기"):
        start, end = default_semester_dates(sid, date.today())
        a, b = st.columns(2)
        first = a.date_input("학기 첫날", start, key=f"ics_start_{sid}")
        last = b.date_input("학기 마지막 날", end, key=f"ics_end_{sid}")
        try:
            ics = timetable_to_ics(courses, first, last, name=title)
        except ValueError as error:
            st.error(str(error))
        else:
            st.download_button("캘린더 파일 받기", ics.encode("utf-8"), file_name=f"{stem}.ics", mime="text/calendar",
                               key=f"ics_{sid}")
            st.caption("기본 기간은 [가정] 1학기 3월 2일·2학기 9월 1일부터 15주입니다. 학사일정에 맞게 고쳐 주세요.")
    with st.expander("공유 코드·링크"):
        code = encode_share(draft["name"], ctx.semester.label, courses)
        st.caption("친구에게 이 코드(또는 공유 파일)를 보내면 '비교·공강' 메뉴에서 불러와 시간표를 비교하고 같이 비는 시간을 찾을 수 있습니다.")
        st.code(code, language=None)
        link = share_link(code)
        if link:
            st.markdown(f"[공유 링크 열기]({link})")
            st.caption("이 앱을 웹에 올려 두었다면 링크를 보내도 됩니다. 내 컴퓨터에서만 실행 중이면 코드나 파일을 보내세요.")


def share_link(code: str) -> str:
    """현재 접속 주소로 만든 공유 링크(알 수 없으면 "")."""
    context = getattr(st, "context", None)
    headers = getattr(context, "headers", None) if context is not None else None
    host = headers.get("Host") if headers else None
    if not host or not re.fullmatch(r"[A-Za-z0-9.\-]+(:\d+)?", host):
        return ""
    scheme = "http" if host.split(":")[0] in ("localhost", "127.0.0.1") else "https"
    return f"{scheme}://{host}/?{config.SHARE_QUERY_PARAM}={code}"


# ---------------------------------------------------------------------------
# 공유받은 시간표
# ---------------------------------------------------------------------------


def add_shared(shared: SharedTimetable) -> str:
    """공유받은 시간표를 세션에 넣는다. 반환: 붙인 이름."""
    items = st.session_state.setdefault(SHARED_KEY, [])
    snapshots = [course_to_dict(c) for c in shared.courses]
    for item in items:
        if item["courses"] == snapshots:
            return item["name"]
    name = _unique_name(shared.name, [item["name"] for item in items])
    items.append({"name": name, "semester": shared.semester, "courses": snapshots})
    return name


def read_share_link() -> None:
    """주소에 ?share=코드가 있으면 공유받은 시간표로 넣고 '비교·공강' 화면을 연다(한 번만)."""
    try:
        code = st.query_params.get(config.SHARE_QUERY_PARAM)
    except Exception:  # noqa: BLE001 - 오래된 버전 방어
        return
    if not code:
        return
    try:
        name = add_shared(decode_share(code))
    except ValueError as error:
        st.session_state["toast"] = f"공유 링크를 읽지 못했습니다: {error}"
    else:
        st.session_state["toast"] = f"공유받은 시간표 '{name}'을(를) 불러왔습니다."
        st.session_state[MENU_KEY] = PAGE_COMPARE
    del st.query_params[config.SHARE_QUERY_PARAM]


def _shared_import_section(ctx: AppContext) -> None:
    with st.expander("공유받은 시간표 불러오기 (코드·링크·파일)", expanded=not st.session_state.get(SHARED_KEY)):
        with st.form("share_import", clear_on_submit=True):
            code = st.text_area("공유 코드 또는 링크", height=80)
            upload = st.file_uploader("공유 파일 (.json)", type=["json"])
            submitted = st.form_submit_button("불러오기")
        if submitted:
            try:
                shared = decode_share(upload.getvalue() if upload is not None else code)
            except ValueError as error:
                st.error(md(error))
            else:
                st.success(f"'{md(add_shared(shared))}'을(를) 불러왔습니다.")
        items = st.session_state.get(SHARED_KEY, [])
        for index, item in enumerate(items):
            left, middle, right = st.columns([4, 2, 1])
            credits = sum(c.get("credits", 0) for c in item["courses"])
            left.write(f"**{md(item['name'])}** · {md(item['semester'] or '학기 정보 없음')} · "
                       f"{len(item['courses'])}과목 {credits:g}학점")
            if ctx.semester is not None and middle.button("내 시간표로 저장", key=f"save_shared_{index}"):
                save_new_timetable(str(ctx.userdata.root), ctx.sid, item["courses"], item["name"])
                st.rerun()
            if right.button("빼기", key=f"drop_shared_{index}"):
                items.pop(index)
                st.rerun()


# ---------------------------------------------------------------------------
# 비교·공강
# ---------------------------------------------------------------------------


def _compare_sources(ctx: AppContext) -> dict[str, list[Course]]:
    sources: dict[str, list[Course]] = {}
    catalog = ctx.catalog or {}

    def put(label: str, courses: list[Course]) -> None:
        sources[_unique_name(label, list(sources))] = courses

    if ctx.semester is not None and ctx.planner is not None:
        draft = st.session_state.get(_draft_key(ctx.sid))
        if draft and draft["courses"]:
            put(f"편집 중 · {draft['name']}", resolve_courses(draft["courses"], catalog)[0])
        for timetable in ctx.planner.timetables:
            put(f"저장 · {timetable.name}", resolve_courses(timetable.courses, catalog)[0])
        search = st.session_state.get(SEARCH_KEY)
        if search and search.get("semester") == ctx.sid:
            for rank, combo in enumerate(search["result"].combinations[: config.COMPARE_RESULT_RANKS], start=1):
                put(f"결과 {rank}위", list(combo.courses))
    for item in st.session_state.get(SHARED_KEY, []):
        put(f"공유 · {item['name']}", resolve_courses(item["courses"], {})[0])
    return sources


def compare_page(ctx: AppContext) -> None:
    """여러 시간표 비교와 공강(빈 시간) 찾기."""
    st.header("시간표 비교 · 공강 찾기")
    _shared_import_section(ctx)
    sources = _compare_sources(ctx)
    if not sources:
        st.info("비교할 시간표가 없습니다. '내 시간표'에서 저장하거나, '시간표 만들기'를 실행하거나, 공유받은 시간표를 불러오세요.")
        return
    labels = list(sources)
    previous = st.session_state.get("compare_choice")
    st.session_state["compare_choice"] = (
        labels[: config.COMPARE_DEFAULT] if previous is None else [v for v in previous if v in labels][: config.COMPARE_MAX]
    )
    chosen = st.multiselect(
        f"비교할 시간표 (최대 {config.COMPARE_MAX}개)", labels, max_selections=config.COMPARE_MAX, key="compare_choice",
        **search_kwargs(placeholder="비교할 시간표 고르기"),
    )
    if not chosen:
        st.info("시간표를 하나 이상 고르세요.")
        return
    entries = [(label, sources[label]) for label in chosen]
    compare_tab, free_tab = st.tabs(["비교", "공강 찾기"])
    with compare_tab:
        st.dataframe(compare_frame(entries, Scorer()), hide_index=True)
        st.markdown("**과목 비교** (칸: 들어 있는 분반)")
        st.dataframe(course_matrix(entries), hide_index=True)
        for start in range(0, len(entries), 2):
            cols = st.columns(2)
            for col, (label, courses) in zip(cols, entries[start:start + 2]):
                with col:
                    st.markdown(f"**{md(label)}** · {sum(c.credits for c in courses):g}학점")
                    st.html(courses_timetable_html(courses, compact=True, palette=ctx.palette))
    with free_tab:
        _free_time_view(entries, ctx.palette)


def _free_time_view(entries: list[tuple[str, list[Course]]], palette: tuple[str, ...] | None = None) -> None:
    a, b = st.columns(2)
    saturday = a.checkbox("토요일 포함", value=False, key="free_sat")
    first, last = b.slider("교시 범위", config.MIN_PERIOD, config.CUSTOM_GRID_LAST_PERIOD,
                           (config.FREE_DEFAULT_FIRST, config.FREE_DEFAULT_LAST), key="free_range")
    days = list(range(config.SATURDAY_INDEX + 1 if saturday else config.FREE_DEFAULT_DAYS))
    periods = list(range(first, last + 1))
    if len(entries) == 1:
        label, courses = entries[0]
        blocks = free_blocks(courses, days, first, last)
        st.markdown(f"**{md(label)}의 빈 시간**")
        st.html(courses_timetable_html(courses, highlight=[s for x in blocks for s in x.slots], days=days, periods=periods,
                                       palette=palette))
    else:
        blocks = common_free_blocks([courses for _, courses in entries], days, first, last)
        st.markdown(f"**모두 비는 시간** ({md(', '.join(label for label, _ in entries))})")
        st.html(courses_timetable_html([], highlight=[s for x in blocks for s in x.slots], days=days, periods=periods))
    if blocks:
        st.dataframe(free_frame(blocks), hide_index=True)
    else:
        st.info("고른 범위에 함께 비는 시간이 없습니다.")
    with st.expander("시간표별 빈 시간 요약"):
        for label, courses in entries:
            st.markdown(f"**{md(label)}**")
            for line in free_summary(free_blocks(courses, days, first, last)) or ["빈 시간 없음"]:
                st.caption(md(line))


# ---------------------------------------------------------------------------
# 시험·과제 D-day
# ---------------------------------------------------------------------------


def agenda_page(ctx: AppContext) -> None:
    """시험·과제 일정과 D-day."""
    st.header("시험·과제 D-day")
    if ctx.semester is None or ctx.planner is None:
        st.info("먼저 왼쪽에서 학기를 고르세요. 일정은 학기마다 따로 보관합니다.")
        return
    sid = ctx.sid
    today = date.today()
    events = list(ctx.planner.events)
    course_names = sorted({c.name for t in ctx.planner.timetables for c in resolve_courses(t.courses, ctx.catalog)[0]}
                          | {c.name for c in resolve_courses(get_draft(sid)["courses"], ctx.catalog)[0]})
    with st.form(f"event_form_{sid}", clear_on_submit=True):
        a, b, c = st.columns([1, 3, 2])
        kind = a.selectbox("종류", config.EVENT_KINDS)
        title = b.text_input("제목 *", max_chars=config.TEXT_FIELD_MAX, placeholder="예: 중간고사, 3장 레포트")
        course = c.selectbox("과목", ["(없음)", *course_names])
        d, e, f = st.columns([2, 1, 3])
        day = d.date_input("날짜", today + timedelta(days=config.EVENT_DEFAULT_DAYS_AHEAD))
        at = e.text_input("시각 (선택)", placeholder="14:00", max_chars=5)
        memo = f.text_input("메모", max_chars=config.TEXT_FIELD_MAX)
        submitted = st.form_submit_button("일정 추가")
    if submitted:
        try:
            event = new_event(kind, title, day, at.strip() or None, "" if course == "(없음)" else course, memo)
        except ValueError as error:
            st.error(md(f"추가하지 못했습니다: {error}"))
        else:
            ctx.userdata.save_events(sid, [*events, event])
            st.session_state["toast"] = f"{dday_label(days_left(event, today))} · {event.title} 일정을 추가했습니다."
            st.rerun()

    left, right = st.columns(2)
    show_done = left.checkbox("완료한 일정도 보기", key=f"show_done_{sid}")
    show_past = right.checkbox("지난 일정도 보기", key=f"show_past_{sid}")
    visible = sorted_events(events, today, show_done, show_past)
    if not visible:
        st.info("보여 줄 일정이 없습니다. 위에서 시험·과제를 추가하세요.")
    else:
        version = st.session_state.get(f"event_version_{sid}", 0)
        frame = agenda_frame(visible, today)
        frame["삭제"] = False
        edited = st.data_editor(
            frame, hide_index=True, key=f"event_table_{sid}_{version}",
            disabled=[c for c in frame.columns if c not in ("완료", "삭제")],
            column_config={"완료": st.column_config.CheckboxColumn(), "삭제": st.column_config.CheckboxColumn()},
        )
        if st.button("변경 저장 (완료·삭제)", key=f"event_save_{sid}"):
            by_id = {e.id: e for e in events}
            for event, (_, row) in zip(visible, edited.iterrows()):
                if bool(row["삭제"]):
                    by_id.pop(event.id, None)
                elif event.id in by_id:
                    by_id[event.id].done = bool(row["완료"])
            ctx.userdata.save_events(sid, list(by_id.values()))
            st.session_state[f"event_version_{sid}"] = version + 1
            st.rerun()
    if events:
        st.download_button("일정을 캘린더(.ics)로 받기", events_to_ics(events, f"{ctx.semester.label} 시험·과제").encode("utf-8"),
                           file_name=file_stem(f"{sid}_일정") + ".ics", mime="text/calendar", key=f"events_ics_{sid}")


# ---------------------------------------------------------------------------
# 학점 계산기
# ---------------------------------------------------------------------------


def gpa_page(ctx: AppContext) -> None:
    """평점(학점) 계산기: 학기별·전체 평점평균, 취득 학점, 목표 평점."""
    st.header("학점 계산기")
    st.caption(
        f"[가정] 4.5 만점(A+ 4.5, A0 4.0 … D0 1.0, F 0). P·S는 학점만 인정하고 평점에서 뺍니다. NP·U는 학점이 없습니다. "
        f"재이수 과목은 {config.RETAKE_MAX_GRADE}까지만 인정하고, 예전 성적 줄은 '계산 포함'을 끄세요. 성적을 비워 두면 '예정'으로 셉니다."
    )
    version = st.session_state.get("gpa_version", 0)
    if "gpa_base" not in st.session_state or st.session_state.get("gpa_root") != str(ctx.userdata.root):
        records, problems = ctx.userdata.gpa_records()
        st.session_state["gpa_base"] = records
        st.session_state["gpa_root"] = str(ctx.userdata.root)
        for problem in problems:
            st.warning(problem)
    base: list[GradeRecord] = st.session_state["gpa_base"]
    edited = st.data_editor(
        records_frame(base), num_rows="dynamic", hide_index=True, key=f"gpa_editor_{version}",
        column_config={
            "학기": st.column_config.TextColumn(help="예: 2025-1"),
            "과목명": st.column_config.TextColumn(),
            "과목코드": st.column_config.TextColumn(help="개설강좌의 7자리 과목코드. 있으면 졸업 영역을 정확히 찾습니다."),
            "학점": st.column_config.NumberColumn(min_value=0.0, max_value=config.COURSE_MAX_CREDITS, step=config.CREDIT_STEP),
            "성적": st.column_config.SelectboxColumn(options=list(GRADE_CHOICES)),
            "구분": st.column_config.SelectboxColumn(options=list(config.GPA_KINDS)),
            "졸업 영역": st.column_config.SelectboxColumn(
                options=["", *config.GRADUATION_AREAS], help="비워 두면 '졸업 요건' 메뉴에서 교육과정표로 자동 분류합니다.",
            ),
            "재이수": st.column_config.CheckboxColumn(),
            "계산 포함": st.column_config.CheckboxColumn(),
        },
    )
    records, problems = records_from_frame(edited)
    for problem in problems:
        st.warning(problem)
    if not problems and [r.to_dict() for r in records] != [r.to_dict() for r in base]:
        # 저장한 뒤 표를 새 기준으로 다시 만든다(편집 기록이 옛 기준에 다시 붙지 않게).
        ctx.userdata.save_gpa_records(records)
        st.session_state["gpa_base"] = records
        st.session_state["gpa_version"] = version + 1
        st.session_state["toast"] = "성적 기록을 저장했습니다."
        st.rerun()

    stats = gpa_stats(records)
    cols = st.columns(4)
    cols[0].metric("전체 평점평균", "-" if stats.gpa is None else f"{stats.gpa:.2f} / {config.GPA_MAX:g}")
    cols[1].metric("전공 평점평균", "-" if stats.major_gpa is None else f"{stats.major_gpa:.2f}")
    cols[2].metric("취득 학점", f"{stats.earned:g}")
    cols[3].metric("예정 학점", f"{stats.planned:g}")
    if records:
        st.dataframe(semester_frame(records), hide_index=True)

    with st.expander("내 시간표의 과목 불러오기"):
        sources = _gpa_sources(ctx)
        if not sources:
            st.caption("불러올 시간표가 없습니다(학기를 고르고 '내 시간표'를 저장하면 여기에 나옵니다).")
        else:
            a, b = st.columns(2)
            label = a.selectbox("시간표", list(sources), key="gpa_source")
            semester = b.text_input("학기 칸에 넣을 값", value=ctx.sid or "", key="gpa_semester")
            if st.button("과목 불러오기", key="gpa_import"):
                new = [
                    GradeRecord(semester, c.name, c.credits, "", KIND_NAMES[c.category], code=c.code)
                    for c in sources[label]
                ]
                st.session_state["gpa_base"] = [*records, *new]
                st.session_state["gpa_version"] = version + 1
                ctx.userdata.save_gpa_records([*records, *new])
                st.rerun()

    with st.expander("목표 평점 계산"):
        a, b = st.columns(2)
        target = a.number_input(
            "목표 평점평균", 0.0, config.GPA_MAX, min(config.GPA_MAX, round(stats.gpa or config.GPA_TARGET_DEFAULT, 2)),
            config.GPA_TARGET_STEP,
        )
        remaining = b.number_input(
            "앞으로 평점을 받을 학점", 0.0, config.GPA_REMAINING_MAX, config.GPA_REMAINING_DEFAULT, config.GPA_REMAINING_STEP,
        )
        need = needed_average(stats, target, remaining)
        if need is None:
            st.caption("앞으로 들을 학점을 입력하세요.")
        elif need > config.GPA_MAX:
            st.warning(f"남은 {remaining:g}학점을 모두 A+로 받아도 {target:.2f}에 닿지 못합니다(필요한 평균 {need:.2f}).")
        else:
            st.success(f"남은 {remaining:g}학점에서 평균 {need:.2f} 이상을 받으면 목표 {target:.2f}에 닿습니다.")


def _gpa_sources(ctx: AppContext) -> dict[str, list[Course]]:
    sources: dict[str, list[Course]] = {}
    if ctx.semester is None or ctx.planner is None:
        return sources
    draft = st.session_state.get(_draft_key(ctx.sid))
    if draft and draft["courses"]:
        sources[f"편집 중 · {draft['name']}"] = resolve_courses(draft["courses"], ctx.catalog)[0]
    for timetable in ctx.planner.timetables:
        sources[_unique_name(f"저장 · {timetable.name}", list(sources))] = resolve_courses(timetable.courses, ctx.catalog)[0]
    return sources


# ---------------------------------------------------------------------------
# 졸업 요건
# ---------------------------------------------------------------------------


def _curriculum_table(
    ctx: AppContext, curriculum: Curriculum, records: list[GradeRecord], result: AuditResult,
    catalog_by_code: dict[str, Course],
) -> None:
    """교육과정표(들음 표시). 들은 과목을 체크하고 학기·성적을 골라 학점 계산기 기록으로 넣는다."""
    from timetable.curriculum import AREA_LABELS, norm_name, records_for_courses

    taken_codes = {r.code for r, _ in result.assigned if r.code}
    taken_names = {norm_name(r.name) for r, _ in result.assigned if r.name}

    def taken(course: CurriculumCourse) -> bool:  # 'A Ⅰ or Ⅱ'처럼 고를 수 있는 이름도 맞춘다
        return bool(course.code and course.code in taken_codes) or bool(taken_names & set(course.alternatives))

    ordered = sorted(curriculum.courses, key=lambda c: (c.year or 9, c.term or 9, c.area))
    frame = pd.DataFrame([
        {"들음": "✓" if taken(c) else "", "권장": c.when,
         "영역": AREA_LABELS.get(c.area, c.area), "과목": c.name, "과목코드": c.code, "학점": c.credits,
         "필수": "필수" if c.required else "", "트랙·비고": " ".join(x for x in (c.track, c.note) if x)}
        for c in ordered
    ])
    version = st.session_state.get("curriculum_table_ver", 0)
    event = st.dataframe(frame, hide_index=True, on_select="rerun", selection_mode="multi-row",
                         key=f"curriculum_table_{curriculum.dept}_{curriculum.year}_{version}")
    picked = [ordered[i] for i in selected_rows(event) if i < len(ordered)]
    st.caption("들은 과목을 체크하고 학기·성적을 고른 뒤 넣으세요(성적을 비우면 '예정'으로 들어가니 학점 계산기에서 채워 주세요). "
               "이미 학점 계산기에 있는 과목은 건너뜁니다.")
    a, b, c = st.columns([2, 1, 2])
    semester = a.text_input("학기 칸에 넣을 값", key="curriculum_semester", placeholder="예: 2024-1")
    grade = b.selectbox("성적", GRADE_CHOICES, format_func=lambda g: g or "(비움·예정)", key="curriculum_grade")
    if c.button(f"체크한 과목을 학점 계산기에 넣기 ({len(picked)})", type="primary", disabled=not picked,
                key="curriculum_add"):
        new, notes = records_for_courses(picked, semester.strip(), grade, records, catalog_by_code)
        if new:
            ctx.userdata.save_gpa_records([*records, *new])
            st.session_state.pop("gpa_base", None)  # 학점 계산기 화면이 다시 읽게
            st.session_state["gpa_version"] = st.session_state.get("gpa_version", 0) + 1
        st.session_state["curriculum_table_ver"] = version + 1
        st.session_state["toast"] = f"학점 계산기에 {len(new)}과목을 넣었습니다." + (f" ({notes[0]} 등)" if notes else "")
        st.rerun()


def require_offered(sid: str, codes: list[str]) -> None:
    """(버튼 콜백) 과목들을 '시간표 만들기'의 반드시 넣을 과목에 더하고 그 메뉴로 간다."""
    key = f"req_{sid}"
    current = list(st.session_state.get(key) or [])
    st.session_state[key] = current + [c for c in codes if c not in current]
    st.session_state[MENU_KEY] = PAGE_GENERATOR
    st.session_state["toast"] = f"미이수 필수 과목 {len(codes)}개를 '반드시 넣을 과목'에 넣었습니다."


def _choose_requirement(ctx: AppContext) -> Requirement:
    """입학년도·학과(전공)·구분 고르기. 처음 값은 저장한 졸업 요건 → 내 정보의 입학년도·'시간표 만들기' 학과 순."""
    from timetable.curriculum import find_requirement, requirement_years, requirements_for
    from timetable.profile import requirement_names_for

    saved = find_requirement(ctx.userdata.profile())
    info = ctx.userdata.my_info()
    years = requirement_years()
    preferred = info.admission_year if info.admission_year in years else (saved.year if saved else None)
    start = years.index(preferred) if preferred in years else 0
    a, b, c = st.columns([1, 3, 2])
    year = a.selectbox("입학년도", years, index=start, key="grad_year",
                       help="'시간표 만들기'의 입학년도와 같은 값입니다(바꾸면 함께 바뀝니다).")
    options = requirements_for(year)
    names = list(dict.fromkeys(r.name for r in options))
    departments = st.session_state.get(f"dept_{ctx.sid}") or list(info.departments)
    matched = requirement_names_for(departments, names)
    if saved and saved.name in names:
        default_name = saved.name
    else:
        default_name = matched[0] if matched else names[0]
    name = b.selectbox("학과(전공)", names, index=names.index(default_name), key=f"grad_name_{year}",
                       **search_kwargs("selectbox"))
    variants = [r for r in options if r.name == name]
    labels = [r.variant or "(구분 없음)" for r in variants]
    default_variant = labels.index(saved.variant or "(구분 없음)") if saved and saved.name == name and (saved.variant or "(구분 없음)") in labels else 0
    chosen = c.selectbox("구분", labels, index=default_variant, key=f"grad_variant_{year}_{name}")
    requirement = variants[labels.index(chosen)]
    if requirement.key != ctx.userdata.profile():
        ctx.userdata.set_profile(requirement.key)
    if year != years[start] and info.admission_year != year:  # 사용자가 입학년도를 바꿨을 때만 내 정보에 반영
        _sync_admission_year(ctx, info, year)
    return requirement


def _sync_admission_year(ctx: AppContext, info: MyInfo, year: int) -> None:
    """졸업 요건에서 바꾼 입학년도를 내 정보와 '시간표 만들기'의 입학년도·학년 칸에 반영한다."""
    from dataclasses import replace

    from timetable.profile import grade_for, max_grade_of

    ctx.userdata.set_my_info(replace(info, admission_year=year))
    st.session_state["admission_year"] = year
    if ctx.semester is not None:
        departments = st.session_state.get(f"dept_{ctx.sid}") or list(info.departments)
        grade = grade_for(year, ctx.sid, max_grade_of(ctx.courses, departments))
        if grade is not None:
            st.session_state["grades"] = [grade]


def graduation_page(ctx: AppContext) -> None:
    """졸업 요건 대비 이수 현황: 영역별 필요·이수·예정 학점, 미이수 필수 과목, 이번 학기 개설 여부."""
    from timetable.curriculum import AREA_LABELS, audit, load_curriculum, with_overrides

    st.header("졸업 요건")
    st.caption(
        "국립공주대학교 「2026학년도 적용 교육과정 편람」의 단과대학(학과)별 졸업소요학점 구성표(2021~2026학년도 입학자)와 "
        "학과 전공과목표·교양 교과목 목록을 자동으로 뽑아 계산합니다. 졸업 사정은 학교 통합정보시스템이 기준이니 참고용으로 쓰세요."
    )
    base = _choose_requirement(ctx)
    overrides = ctx.userdata.requirement_overrides(base.key)
    requirement = with_overrides(base, overrides)
    for note in base.notes:
        st.warning(md(f"편람 원문 확인 필요: {note} (p{base.page})"))
    curriculum = load_curriculum(requirement)
    if curriculum is None:
        st.info("이 학과(전공)의 전공과목표가 편람에 없어 전공 과목 영역은 성적 기록의 '졸업 영역'에서 직접 고르세요.")
    else:
        for note in curriculum.notes:
            st.info(md(note))
        st.caption(md(f"교육과정표 출처: {curriculum.source}"))

    records, problems = ctx.userdata.gpa_records()
    for problem in problems:
        st.warning(problem)
    planned: list[Course] = []
    if ctx.semester is not None:
        use_draft = st.checkbox("편집 중인 '내 시간표'를 이번 학기 예정으로 넣기", value=True, key="grad_use_draft")
        if use_draft:
            draft = st.session_state.get(_draft_key(ctx.sid))
            if draft:
                recorded = {r.code for r in records if r.code} | {r.name for r in records}
                planned = [c for c in resolve_courses(draft["courses"], ctx.catalog or {})[0]
                           if c.code not in recorded and c.name not in recorded]
    catalog_by_code = {c.code: c for c in ctx.courses}
    result = audit(records, requirement, curriculum, catalog_by_code, planned)

    cols = st.columns(4)
    cols[0].metric("졸업 학점", f"{result.graduation_earned:g} / {result.graduation_low}")
    cols[1].metric("남은 학점", f"{result.remaining:g}")
    cols[2].metric("수강 예정", f"{result.graduation_planned:g}")
    cols[3].metric("미이수 필수 과목", f"{len(result.missing_required)}")
    if not records:
        st.info("'학점 계산기'에 들은 과목과 성적을 넣으면 여기서 영역별로 셉니다. '내 시간표의 과목 불러오기'로 시작할 수 있습니다.")

    table = pd.DataFrame([
        {
            "영역": ("  " if not row.total else "") + row.label,
            "필요 학점": "-" if row.low is None else (f"{row.low}" if row.high == row.low else f"{row.low}~{row.high or ''}"),
            "이수": row.earned, "예정": row.planned,
            "진행": round(100 * min(1.0, row.earned / row.low)) if row.low else (100 if row.low == 0 else None),
            "상태": row.status,
        }
        for row in result.rows
    ])
    st.dataframe(table, hide_index=True, height=(len(table) + 1) * config.TABLE_ROW_PX + config.TABLE_PAD_PX, column_config={
        "진행": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d%%"),
    })

    st.subheader("아직 듣지 않은 필수 과목")
    if not result.missing_required:
        st.caption("교육과정표의 필수 과목을 모두 들었거나 수강 예정입니다." if curriculum else "교육과정표가 없어 확인할 수 없습니다.")
    else:
        offered = {}
        for course in result.missing_required:
            sections = [c for c in ctx.courses if (course.code and c.code == course.code)]
            offered[course] = sections
        st.dataframe(pd.DataFrame([
            {"과목": course.name or "(이름 없음)", "과목코드": course.code, "영역": AREA_LABELS.get(course.area, course.area),
             "권장 학년-학기": course.when, "학점": course.credits,
             "이번 학기 개설": f"{len(sections)}개 분반" if sections else ("-" if ctx.semester else "학기 데이터 없음")}
            for course, sections in offered.items()
        ]), hide_index=True)
        codes = sorted({c.code for c, sections in offered.items() if sections})
        if ctx.semester is not None and codes:
            st.button(
                f"이번 학기에 열리는 {len(codes)}과목을 '시간표 만들기'의 반드시 넣을 과목으로", type="primary",
                on_click=require_offered, args=(ctx.sid, codes), key="grad_require",
            )

    with st.expander("과목별 영역 분류 보기 (자동 분류는 '학점 계산기'의 졸업 영역 칸에서 고칠 수 있습니다)"):
        st.dataframe(pd.DataFrame([
            {"학기": record.semester, "과목명": record.name, "학점": record.credits, "성적": record.grade or "예정",
             "영역": AREA_LABELS.get(guess.area if guess else record.area, ""),
             "분류 방법": ("직접 고름" if guess is None else guess.reason + (" (추정)" if guess.estimated else ""))}
            for record, guess in result.assigned
        ], columns=["학기", "과목명", "학점", "성적", "영역", "분류 방법"]), hide_index=True)

    if curriculum is not None:
        with st.expander(f"{curriculum.year}학년도 교육과정표 보기 · 들은 과목 체크해서 학점 계산기에 넣기 "
                         f"({len(curriculum.courses)}과목)"):
            _curriculum_table(ctx, curriculum, records, result, catalog_by_code)

    with st.expander("졸업 요건 값 고치기 (편람 원문과 다를 때)"):
        frame = pd.DataFrame([
            {"영역": key, "최소": value[0], "최대": value[1]} for key, value in requirement.values.items()
        ], columns=["영역", "최소", "최대"])
        edited = st.data_editor(frame, hide_index=True, disabled=["영역"], key=f"grad_values_{base.key}",
                                column_config={"최소": st.column_config.NumberColumn(min_value=0, max_value=config.REQUIREMENT_VALUE_MAX, step=1),
                                               "최대": st.column_config.NumberColumn(min_value=0, max_value=config.REQUIREMENT_VALUE_MAX, step=1,
                                                                                     help="비우면 '이상'")})
        a, b = st.columns(2)
        if a.button("고친 값 저장", key="grad_save_overrides"):
            new = {}
            for row in edited.to_dict("records"):
                low = None if pd.isna(row["최소"]) else int(row["최소"])
                high = None if pd.isna(row["최대"]) else int(row["최대"])
                if low is not None and list(base.values.get(row["영역"], (None, None))) != [low, high]:
                    new[row["영역"]] = [low, high]
            ctx.userdata.set_requirement_overrides(base.key, new)
            st.rerun()
        if overrides and b.button("편람 값으로 되돌리기", key="grad_reset_overrides"):
            ctx.userdata.set_requirement_overrides(base.key, {})
            st.rerun()


# ---------------------------------------------------------------------------
# 데이터 확인
# ---------------------------------------------------------------------------


def data_page(ctx: AppContext) -> None:
    """원격·시간 없는 강좌, 파싱 실패, 읽은 데이터, 직접 추가한 강좌."""
    st.header("데이터 확인")
    if ctx.data is None:
        st.info("먼저 왼쪽에서 학기 데이터를 고르거나 올려 주세요.")
        return
    data = ctx.data
    tabs = st.tabs(["원격·시간 없는 강좌", "파싱 실패 리포트", "읽은 데이터", "직접 추가한 강좌"])
    with tabs[0]:
        search = st.session_state.get(SEARCH_KEY)
        pool = (
            [c for g in search["filtered"].groups for c in g.sections if c.is_online]
            if search and search.get("semester") == ctx.sid else [c for c in ctx.courses if c.is_online]
        )
        st.caption("수업 칸이 없는 강좌입니다. 시간 충돌 검사에서 빠지고, 한 시간표에 넣을 수 있는 수는 조건의 '원격·시간 없는 강좌 최대 수'로 정합니다.")
        st.dataframe(courses_frame(pool), hide_index=True)
    with tabs[1]:
        failures = data.build.failures_frame()
        st.markdown(f"**강의시간을 해석하지 못한 강좌 {len(failures)}개** (탐색 후보에서 빠짐)")
        st.dataframe(failures, hide_index=True)
        issues = data.issues_frame()
        problems = issues[issues["level"].isin(["error", "warning"])]
        st.markdown(f"**읽는 중 제외·수정된 행 {len(problems)}개**")
        st.dataframe(problems, hide_index=True)
    with tabs[2]:
        for report in data.reports:
            st.markdown(f"**{report.name}** · {report.format or report.role} · {report.rows:,}행")
            for table in report.tables:
                state = "사용" if table.used else "건너뜀"
                st.caption(f"{table.name} {table.title} — {state} {table.rows}행 {table.note}")
        st.dataframe(
            data.table.drop(columns=["extra", "merged_rows"], errors="ignore").astype(str).head(config.PREVIEW_ROWS),
            hide_index=True,
        )
    with tabs[3]:
        custom = ctx.planner.custom_courses if ctx.planner else []
        if custom:
            st.dataframe(courses_frame(custom), hide_index=True)
        else:
            st.caption("직접 추가한 강좌가 없습니다. '내 시간표' 메뉴의 '엑셀에 없는 강의 직접 추가'에서 넣을 수 있습니다.")
