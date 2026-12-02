"""수강신청 시간표 자동 생성기 — Streamlit 화면.

실행: ``streamlit run timetable/app.py`` (프로젝트 폴더에서)

학기마다 개설강좌 파일(엑셀·CSV·Word·한글)을 올리면 학기별로 보관하고, 고른 학기의 데이터로
조건에 맞는 시간표를 만든다. 메뉴: 시간표 만들기 · 내 시간표(편집·저장·출력·공유) · 비교·공강 ·
시험·과제 D-day · 학점 계산기 · 데이터 확인. 보관 위치는 ~/.timetable_generator
(환경 변수 TIMETABLE_HOME로 변경).
"""

from __future__ import annotations

import json
import sys
from typing import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import date
from pathlib import Path

import streamlit as st
from streamlit.delta_generator import DeltaGenerator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from timetable import __version__, config  # noqa: E402
from timetable.app_pages import (  # noqa: E402
    MENU_KEY,
    PAGE_AGENDA,
    PAGE_COMPARE,
    PAGE_DATA,
    PAGE_EDITOR,
    PAGE_GENERATOR,
    PAGE_GPA,
    PAGE_GRADUATION,
    PAGES,
    SEARCH_KEY,
    AppContext,
    agenda_page,
    compare_page,
    data_page,
    editor_page,
    gpa_page,
    graduation_page,
    md,
    open_in_editor,
    read_share_link,
    save_new_timetable,
)
from timetable.app_pick import MARK_DONE, apply_mark, catalog_section  # noqa: E402
from timetable.catalog import (  # noqa: E402
    ROLE_AREAS,
    ROLE_COURSES,
    CatalogData,
    FileInspection,
    FileReport,
    SemesterStore,
    default_data_home,
    ensure_demo_semester,
    inspect_file,
    semester_from_label,
)
from timetable.curriculum import find_requirement  # noqa: E402
from timetable.exporter import export_combinations  # noqa: E402
from timetable.filters import FilterOptions, apply_filters  # noqa: E402
from timetable.importers import SUPPORTED_EXTENSIONS, hwp_reader_available  # noqa: E402
from timetable.loader import auto_map_columns  # noqa: E402
from timetable.models import Course  # noqa: E402
from timetable.parser import TimeParseError, format_slots, parse_time  # noqa: E402
from timetable.mytable import course_to_dict  # noqa: E402
from timetable.profile import (  # noqa: E402
    MyInfo,
    admission_years,
    completed_codes,
    default_grades,
    grade_for,
    max_grade_of,
    offered_for_requirement,
)
from timetable.scorer import ScoreOptions, Scorer  # noqa: E402
from timetable.solver import Combination, SearchProgress, SolverOptions, solve  # noqa: E402
from timetable.userdata import UserDataStore  # noqa: E402
from timetable.views import (  # noqa: E402
    alternatives_frame,
    combination_courses_frame,
    combination_matches,
    course_options,
    courses_timetable_html,
    credit_warnings,
    department_options,
    period_label,
    results_frame,
    section_options,
    semester_signature,
    timetable_html,
)
from timetable.widgets import FILTER_KEY_PARTS, GRADE_CHOICES, init_state, search_kwargs, supports  # noqa: E402

MOCK_PATH = PROJECT_ROOT / "data" / config.MOCK_SMALL_FILENAME
NONE_COLUMN = "(없음)"
MERGE_MODES = {
    "layout": "시간표 모양이 같으면 묶기 (교양만 다른 경우)",
    "sections": "분반만 다른 조합 묶기",
    "none": "묶지 않음",
}
CONSECUTIVE_MODES = {
    config.CONSECUTIVE_MINIMIZE: "서로 다른 수업이 붙는 횟수 줄이기",
    config.CONSECUTIVE_MAX_RUN: "연속 수업을 N교시까지만 허용",
}
NIGHT_MODES = {"auto": "자동(학과에 맞춤)", "yes": "포함", "no": "제외"}
WEEKDAYS = list(range(len(config.DAYS) - 1))  # 월~토
ALL_PERIODS = list(range(config.MIN_PERIOD, config.MAX_PERIOD + 1))
DEFAULT_MIN_MAJOR = 9.0
WEIGHT_MAX = 5.0
WEIGHT_STEP = 0.5
CREDIT_STEP = 0.5
MAX_TOP_K = 100
MAX_TIMEOUT = 120
CREDIT_FIELD_MAX = 24.0  # 전공 최소 학점·교양 최대 학점 칸의 최댓값
MAX_ONLINE_LIMIT = 10  # '원격·시간 없는 강좌 최대 수' 칸의 최댓값
MAX_COURSES_LIMIT = 12  # '최대 과목 수' 칸의 최댓값
MAX_RUN_LIMIT = 8  # '허용 연속 교시 N' 칸의 최댓값
CAMPUS_MODES = ("자동", "직접 선택")
EXPORT_DEFAULT_COUNT = 5
GUIDE_DEPTS_SHOWN = 2  # 단계 안내에 이름을 보여 줄 학과 수(나머지는 '외 n개')


@st.cache_resource(show_spinner=False)
def get_store(root: str) -> SemesterStore:
    """보관함(앱 전체에서 하나)."""
    return SemesterStore(Path(root))


@st.cache_resource(show_spinner="학기 데이터를 읽는 중…", max_entries=8)
def get_catalog(root: str, semester_id: str, signature: tuple) -> CatalogData:  # noqa: ARG001
    """학기 데이터를 읽어 합친다. signature가 바뀌면(파일·매핑 변경) 다시 읽는다."""
    return get_store(root).load(semester_id)


# ---------------------------------------------------------------------------
# 사이드바: 학기 데이터
# ---------------------------------------------------------------------------


def semester_section(store: SemesterStore, root: str) -> str | None:
    """학기 선택·추가. 반환: 선택한 학기 id."""
    st.sidebar.header("1. 학기 데이터")
    semesters = store.list()
    labels = {s.id: f"{s.label} · 파일 {len(s.files)}개" for s in semesters}
    current = st.session_state.get("semester_id")
    if semesters:
        ids = list(labels)
        index = ids.index(current) if current in ids else 0
        current = st.sidebar.selectbox("학기 선택", ids, index=index, format_func=labels.get)
        st.session_state["semester_id"] = current
    else:
        st.sidebar.info("아직 올린 학기가 없습니다. 아래에서 개설강좌 파일을 올리거나 예시 데이터로 시작하세요.")
        if st.sidebar.button("예시 데이터(mock)로 둘러보기"):
            st.session_state["semester_id"] = ensure_demo_semester(store, MOCK_PATH).id
            st.rerun()
        current = None
    upload_section(store, current, expanded=not semesters)
    if current:
        files_section(store, root, current)
    return current


def upload_section(store: SemesterStore, current: str | None, expanded: bool) -> None:
    """새 학기 추가 / 기존 학기에 파일 추가."""
    with st.sidebar.expander("새 학기 추가 · 파일 추가", expanded=expanded):
        st.caption(
            "학교 개설강좌 엑셀, 학과 시간표(Word·한글 표), 교양 편성표를 올리면 형식을 알아서 판별합니다. "
            "같은 학기에 파일을 더 올리면 같은 과목코드·분반은 새 파일 내용으로 바뀝니다."
        )
        if not hwp_reader_available():
            st.caption("한글 .hwp는 HWPX(.hwpx)나 Word(.docx)로 저장해서 올려 주세요.")
        uploader_key = f"uploader_{st.session_state.get('upload_round', 0)}"
        uploads = st.file_uploader(
            "파일 선택", type=list(SUPPORTED_EXTENSIONS), accept_multiple_files=True, key=uploader_key
        )
        if not uploads:
            return
        inspections = []
        for upload in uploads:
            data = upload.getvalue()
            overrides = st.session_state.get("pending_overrides", {}).get(upload.name)
            inspection = inspect_file(data, upload.name, overrides)
            inspections.append((upload, data, inspection))
            describe_inspection(inspection, data, upload.name)
        detected = next((i.semester for _, _, i in inspections if i.semester), None)
        current_label = store.get(current).label if current else ""
        default_label = detected.label if detected else current_label
        label = st.text_input("학기 이름", value=default_label, help="예: 2026학년도 2학기. 이미 있는 학기면 그 학기에 추가됩니다.")
        ready = [(u, d, i) for u, d, i in inspections if i.ok]
        if st.button(f"추가하고 적용 ({len(ready)}개 파일)", type="primary", disabled=not ready or not label.strip()):
            name = semester_from_label(label)
            semester = store.ensure(name)
            for upload, data, inspection in ready:
                overrides = st.session_state.get("pending_overrides", {}).get(upload.name) or {}
                store.add_file(semester.id, upload.name, data, inspection.role, overrides)
            st.session_state["semester_id"] = semester.id
            st.session_state["upload_round"] = st.session_state.get("upload_round", 0) + 1
            st.session_state.pop("pending_overrides", None)
            st.session_state.pop("search", None)
            st.rerun()


def describe_inspection(inspection: FileInspection, data: bytes, filename: str) -> None:  # noqa: ARG001
    """올린 파일을 읽어 본 결과를 보여 준다. 매핑을 못 찾았으면 직접 고르게 한다."""
    if inspection.role == ROLE_COURSES:
        result = inspection.result
        used = [t for t in result.tables if t.used]
        st.success(f"{filename}: 개설강좌 {len(result.table):,}개 ({result.format}, 표·시트 {len(used)}개)")
        for table in used:
            if table.note:
                st.caption(f"· {table.name}: {table.note}")
    elif inspection.role == ROLE_AREAS:
        st.success(f"{filename}: 교양 편성표 (교양영역 {len(inspection.areas):,}과목)")
    else:
        st.error(f"{filename}: {inspection.error}")
        if inspection.headers:
            mapping_fixer(filename, inspection.headers)


def mapping_fixer(filename: str, headers: list[str]) -> None:
    """필수 컬럼을 직접 고르게 한다(자동 매핑을 출발점으로)."""
    auto = auto_map_columns(headers)
    st.caption("필수 칸을 직접 골라 주세요.")
    overrides = {}
    for field_name in config.REQUIRED_FIELDS:
        options = [NONE_COLUMN, *headers]
        default = auto[field_name].column or NONE_COLUMN
        choice = st.selectbox(
            config.FIELD_LABELS[field_name], options, index=options.index(default),
            key=f"fix_{filename}_{field_name}",
        )
        overrides[field_name] = None if choice == NONE_COLUMN else choice
    if st.button("이 매핑으로 다시 읽기", key=f"fix_apply_{filename}"):
        pending = st.session_state.setdefault("pending_overrides", {})
        pending[filename] = {k: v for k, v in overrides.items() if v}
        st.rerun()


def files_section(store: SemesterStore, root: str, semester_id: str) -> None:
    """선택한 학기의 파일과 컬럼 매핑 확인·수정."""
    semester = store.get(semester_id)
    data = get_catalog(root, semester_id, semester_signature(semester))
    with st.sidebar.expander(f"올린 파일 · 컬럼 매핑 ({len(semester.files)}개)"):
        for report in data.reports:
            role = "교양 편성표" if report.role == ROLE_AREAS else "개설강좌"
            st.markdown(f"**{report.name}** · {role}")
            if report.error:
                st.error(report.error)
            elif report.role == ROLE_AREAS:
                st.caption(f"교양영역 {report.rows:,}과목")
            else:
                replaced = f", 앞 파일 강좌 {report.replaced_earlier}개 대체" if report.replaced_earlier else ""
                st.caption(f"{report.format} · 강좌 {report.rows:,}개{replaced}")
                if report.mapping is not None:
                    mapping_editor(store, semester_id, report)
            if st.button("이 파일 빼기", key=f"remove_{report.name}"):
                store.remove_file(semester_id, report.name)
                st.session_state.pop("search", None)
                st.rerun()
            st.divider()
        if st.checkbox("이 학기 삭제", key=f"delete_check_{semester_id}"):
            if st.button("정말 삭제", type="secondary"):
                store.delete(semester_id)
                st.session_state.pop("semester_id", None)
                st.session_state.pop("search", None)
                st.rerun()


def mapping_editor(store: SemesterStore, semester_id: str, report: FileReport) -> None:
    """자동 매핑 결과를 보여 주고 고칠 수 있게 한다."""
    mapping = report.mapping
    with st.popover("컬럼 매핑 보기·수정"):
        options = [NONE_COLUMN, *mapping.columns]
        chosen = {}
        for field_name in config.STANDARD_FIELDS:
            current = mapping.column_for(field_name) or NONE_COLUMN
            mark = " *" if field_name in config.REQUIRED_FIELDS else ""
            choice = st.selectbox(
                f"{config.FIELD_LABELS[field_name]}{mark}", options,
                index=options.index(current) if current in options else 0,
                key=f"map_{semester_id}_{report.name}_{field_name}",
            )
            chosen[field_name] = None if choice == NONE_COLUMN else choice
        if st.button("매핑 저장", key=f"map_save_{semester_id}_{report.name}"):
            store.set_overrides(semester_id, report.name, chosen)
            st.session_state.pop("search", None)
            st.rerun()


# ---------------------------------------------------------------------------
# 사이드바: 조건
# ---------------------------------------------------------------------------


def condition_defaults() -> dict:
    """'시간표 만들기' 조건 위젯의 기본값(키 → 값). 위젯에 기본값을 넘기지 않고 세션에 둔다.

    메뉴를 옮기면 Streamlit이 보이지 않는 위젯 값을 지우므로, keep_widget_state가 매번 다시 적어 둔다.
    위젯에 기본값까지 넘기면 '기본값과 세션 값이 함께 있다'는 경고가 뜨므로 기본값은 여기에만 둔다.
    """
    defaults = {
        "grades": [], "credits": (float(config.DEFAULT_MIN_CREDITS), float(config.DEFAULT_MAX_CREDITS)),
        "min_major": DEFAULT_MIN_MAJOR, "free_days": [], "avoid": [], "campus_mode": "자동", "night": "auto",
        "inc_general": True, "inc_other": False, "inc_remote": True, "inc_notime": False,
        "max_online": config.DEFAULT_MAX_ONLINE_COURSES, "max_general": 0.0, "max_courses": 0,
        "cons_mode": config.DEFAULT_CONSECUTIVE_MODE, "max_run": config.DEFAULT_MAX_CONSECUTIVE,
        "lunch": list(config.LUNCH_PERIODS), "early": list(config.EARLY_PERIODS), "top_k": config.DEFAULT_TOP_K,
        "timeout": int(config.DEFAULT_TIMEOUT_SEC), "merge": "layout", "result_query": "", "blocked_text": "",
    }
    defaults.update({f"w_{key}": float(config.DEFAULT_SCORE_WEIGHTS[key]) for key in config.SCORE_KEYS})
    return defaults


# ---------------------------------------------------------------------------
# 조건 저장: 새로고침하거나 앱을 다시 열어도 그대로(학과·학년·입학년도는 내 정보로 따로 저장)
# ---------------------------------------------------------------------------

#: 학기마다 저장하는 과목 목록 칸(반드시 넣을·뺄·이미 들은 과목) 키 앞부분.
SAVED_LIST_PREFIXES = ("req", "exc", "done")


def _number(low: float, high: float, integral: bool = False) -> Callable[[object], bool]:
    """low~high 사이 숫자인지(참·거짓은 숫자로 보지 않음, integral이면 정수만)."""
    def check(value: object) -> bool:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            return False
        return not integral or float(value).is_integer()
    return check


def _members(options: Iterable[object]) -> Callable[[object], bool]:
    """options 안의 값만 든 목록인지."""
    allowed = set(options)
    return lambda value: isinstance(value, list) and all(isinstance(v, (int, str)) and v in allowed for v in value)


def _one_of(options: Iterable[str]) -> Callable[[object], bool]:
    """options 중 하나인지."""
    allowed = set(options)
    return lambda value: isinstance(value, str) and value in allowed


def _is_flag(value: object) -> bool:
    return isinstance(value, bool)


def _is_short_text(value: object) -> bool:
    return isinstance(value, str) and len(value) <= config.TEXT_FIELD_MAX


def _is_credit_range(value: object) -> bool:
    check = _number(1.0, float(config.REG_MAX_WITH_CARRYOVER))
    return (isinstance(value, (list, tuple)) and len(value) == len(("최소", "최대"))
            and all(check(v) for v in value) and value[0] <= value[1])


def saved_condition_rules() -> dict[str, Callable[[object], bool]]:
    """다시 열어도 남겨 둘 조건과 저장값 검사. 저장 파일을 고쳐도 위젯이 받는 범위 밖 값은 버린다.

    학과·학년·입학년도는 내 정보(profile)로 따로 저장하고, 결과 찾기 글자는 남기지 않는다.
    """
    rules: dict[str, Callable[[object], bool]] = {
        "credits": _is_credit_range, "min_major": _number(0.0, CREDIT_FIELD_MAX), "free_days": _members(WEEKDAYS),
        "avoid": _members(ALL_PERIODS), "blocked_text": _is_short_text, "campus_mode": _one_of(CAMPUS_MODES),
        "night": _one_of(NIGHT_MODES), "inc_general": _is_flag, "inc_other": _is_flag, "inc_remote": _is_flag,
        "inc_notime": _is_flag, "max_online": _number(0, MAX_ONLINE_LIMIT, integral=True),
        "max_general": _number(0.0, CREDIT_FIELD_MAX), "max_courses": _number(0, MAX_COURSES_LIMIT, integral=True),
        "cons_mode": _one_of(CONSECUTIVE_MODES), "max_run": _number(1, MAX_RUN_LIMIT, integral=True),
        "lunch": _members(ALL_PERIODS), "early": _members(ALL_PERIODS), "top_k": _number(1, MAX_TOP_K, integral=True),
        "timeout": _number(1, MAX_TIMEOUT, integral=True), "merge": _one_of(MERGE_MODES),
    }
    rules.update({f"w_{key}": _number(0.0, WEIGHT_MAX) for key in config.SCORE_KEYS})
    return rules


def _as_widget_value(value: object, default: object) -> object:
    """저장값(JSON)을 위젯이 쓰는 형식으로: 학점 범위는 실수 튜플, 숫자는 기본값과 같은 정수·실수."""
    if isinstance(default, tuple):
        return tuple(float(v) for v in value)  # type: ignore[union-attr]
    if isinstance(default, bool) or not isinstance(default, (int, float)):
        return list(value) if isinstance(value, list) else value
    return float(value) if isinstance(default, float) else int(value)  # type: ignore[arg-type]


def restore_conditions(saved: Mapping[str, object], sid: str) -> None:
    """(세션 처음) 저장해 둔 조건과 이 학기 과목 목록을 위젯 값으로 채운다. 검사에 맞지 않는 값은 버린다."""
    defaults = condition_defaults()
    values = saved.get("values")
    if isinstance(values, dict):
        for key, rule in saved_condition_rules().items():
            if key not in st.session_state and key in values and rule(values[key]):
                st.session_state[key] = _as_widget_value(values[key], defaults[key])
    semesters = saved.get("semesters")
    lists = semesters.get(sid) if isinstance(semesters, dict) else None
    if isinstance(lists, dict):
        for prefix in SAVED_LIST_PREFIXES:
            codes = lists.get(prefix)
            key = f"{prefix}_{sid}"
            if key not in st.session_state and isinstance(codes, list) and all(isinstance(c, str) for c in codes):
                st.session_state[key] = codes[: config.SAVED_CODES_MAX]  # 지금 학기에 없는 과목은 init_state가 거른다


def remember_all_conditions(userdata: UserDataStore, saved: Mapping[str, object], sid: str) -> None:
    """지금 조건이 저장한 것과 다르면 저장한다(바뀐 때만 파일을 쓴다)."""
    values = {key: list(st.session_state[key]) if isinstance(st.session_state[key], tuple) else st.session_state[key]
              for key in saved_condition_rules() if key in st.session_state}
    semesters = dict(saved.get("semesters") or {}) if isinstance(saved.get("semesters"), dict) else {}
    semesters[sid] = {prefix: list(st.session_state.get(f"{prefix}_{sid}") or []) for prefix in SAVED_LIST_PREFIXES}
    updated = {"values": values, "semesters": semesters}
    if updated != saved:
        userdata.set_conditions(updated)


def reset_conditions(userdata: UserDataStore, sid: str) -> None:
    """(버튼 콜백) 조건을 기본값으로 되돌리고 저장한 조건도 지운다(학과·학년·입학년도는 그대로)."""
    defaults = condition_defaults()
    for key in saved_condition_rules():
        st.session_state[key] = defaults[key]
    for prefix in SAVED_LIST_PREFIXES:
        st.session_state[f"{prefix}_{sid}"] = []
    for key in [k for k in st.session_state if str(k).startswith(f"pin_{sid}_")]:
        del st.session_state[key]
    userdata.set_conditions({})
    st.session_state["toast"] = "조건을 기본값으로 되돌렸습니다(학과·학년·입학년도는 그대로)."


#: 학기마다 따로 두는 조건 위젯 키 앞부분(뒤에 학기 id).
SEMESTER_KEY_PREFIXES = ("dept_", "req_", "pin_", "exc_", "done_", "camp_", "areas_")
#: 메뉴를 옮겨도 남겨 둘 표 칸 키 앞부분: 내 시간표 '넣을 수 있는 과목'(add)·시간표 만들기 '개설강좌 표'(cat)의
#: 학과·학년·이수구분·검색, 내 시간표 학점 상한, 교체 후보의 이수구분 체크.
TABLE_KEY_PREFIXES = tuple(f"{table}{part}" for table in ("add", "cat") for part in FILTER_KEY_PARTS) + (
    "add_max_", "swap_same_",
)
#: 메뉴를 옮겨도 남겨 둘 그 밖의 위젯 키(기본값이 저장된 내 정보에서 오는 것).
OTHER_KEPT_KEYS = ("admission_year", "theme")


def keep_widget_state() -> None:
    """보이지 않는 메뉴의 조건 값이 지워지지 않게 다시 적어 둔다(Streamlit 권장 방법)."""
    keys = set(condition_defaults()) | set(OTHER_KEPT_KEYS)
    for key in list(st.session_state.keys()):
        if key in keys or key.startswith(SEMESTER_KEY_PREFIXES + TABLE_KEY_PREFIXES):
            st.session_state[key] = st.session_state[key]


def default_departments(info: MyInfo, depts: list[str], requirement_key: str) -> list[str]:
    """학과 칸의 처음 값: 저장한 내 학과 → '졸업 요건'에서 고른 학과(전공)에 맞는 개설학과 → 비움."""
    saved = [d for d in info.departments if d in depts]
    if saved:
        return saved
    requirement = find_requirement(requirement_key)
    return offered_for_requirement(requirement, depts) if requirement else []


def on_admission_change(userdata: UserDataStore, sid: str, max_grade: int) -> None:
    """(콜백) 입학년도를 저장하고 학년을 그 기준으로 맞춘다."""
    year = st.session_state.get("admission_year")
    userdata.set_my_info(replace(userdata.my_info(), admission_year=year))
    grade = grade_for(year, sid, max_grade)
    if grade is not None:
        st.session_state["grades"] = [grade]


def remember_conditions(userdata: UserDataStore, info: MyInfo, sid: str, departments: list[str], grades: list[int]) -> None:
    """고른 학과·학년이 저장한 내 정보와 다르면 저장한다(새로고침해도 남게)."""
    updated = replace(info, departments=tuple(departments), grades=tuple(sorted(grades)), grades_semester=sid)
    if updated != info:
        userdata.set_my_info(updated)


def add_completed(sid: str, codes: list[str]) -> None:
    """(콜백) 과목들을 '이미 들은 과목'에 넣는다(반드시 넣을·뺄 과목에서는 뺀다)."""
    apply_mark(st.session_state, sid, MARK_DONE, codes)
    st.session_state["toast"] = f"학점 계산기에서 {len(codes)}과목을 '이미 들은 과목'에 넣었습니다."


def _completed_import(userdata: UserDataStore, sid: str, courses: list[Course], completed: list[str]) -> None:
    records, _ = userdata.gpa_records()
    found = completed_codes(records, courses)
    missing = [code for code in found if code not in completed]
    if missing:
        # 키를 'done_'으로 시작하지 않게 한다(keep_widget_state가 그 앞부분을 다시 적는데 버튼 값은 적을 수 없음).
        st.button(f"학점 계산기에서 학점을 딴 과목 불러오기 ({len(missing)}과목)", key=f"import_completed_{sid}",
                  on_click=add_completed, args=(sid, missing),
                  help="학점 계산기 기록 중 성적이 있고 F·NP가 아닌 과목을, 과목코드(없으면 과목명)로 이번 학기 강좌와 맞춥니다.")
    elif found:
        st.caption("학점 계산기에서 학점을 딴 이번 학기 과목은 모두 들어 있습니다.")


def conditions_section(data: CatalogData, courses: list, userdata: UserDataStore) -> dict:
    """탐색 조건 위젯. 반환: 조건 값 사전. courses는 학기 강좌 + 직접 추가한 강좌.

    학과·학년·입학년도는 내 정보(settings.json)에 저장해 새로고침하거나 다시 열어도 그대로 나온다.
    """
    sid = data.semester.id
    stored = userdata.my_info()
    info = stored
    requirement = find_requirement(userdata.profile())
    if info.admission_year is None and requirement is not None:  # 처음 값으로 '졸업 요건'에서 고른 입학년도를 쓴다
        info = replace(info, admission_year=requirement.year)
    depts = department_options(courses)
    if f"dept_{sid}" not in st.session_state:
        st.session_state[f"dept_{sid}"] = default_departments(info, depts, userdata.profile())
    init_state(f"dept_{sid}", [], depts)
    if "admission_year" not in st.session_state:
        st.session_state["admission_year"] = info.admission_year
    if "grades" not in st.session_state:
        st.session_state["grades"] = default_grades(info, sid, max_grade_of(courses, st.session_state[f"dept_{sid}"]))
    saved = userdata.conditions()
    restore_conditions(saved, sid)
    for key, default in condition_defaults().items():
        init_state(key, default)
    st.sidebar.header("2. 내 조건")
    values: dict = {}
    values["departments"] = st.sidebar.multiselect(
        "학과(개설학과)", depts, key=f"dept_{sid}", help="학과 이름 일부를 입력해 찾고 눌러서 고르세요. 여러 개 고를 수 있습니다.",
        **search_kwargs(placeholder="학과 이름을 입력해 찾기"),
    )
    max_grade = max_grade_of(courses, values["departments"])
    years = [None, *admission_years(date.today().year, st.session_state.get("admission_year"))]
    year = st.sidebar.selectbox(
        "입학년도", years, format_func=lambda y: "선택 안 함" if y is None else f"{y}년", key="admission_year",
        on_change=on_admission_change, args=(userdata, sid, max_grade),
        help="고르면 이번 학기 학년을 맞춰 주고 다음에 열 때도 기억합니다.",
        **search_kwargs("selectbox", placeholder="선택 안 함"),  # 고르지 않았을 때 영어 'Choose an option' 대신
    )
    values["grades"] = st.sidebar.multiselect(
        "학년", GRADE_CHOICES, key="grades", help="전공 과목의 대상학년(교양은 학년과 상관없음).",
        **search_kwargs(placeholder="비우면 모든 학년"),
    )
    computed = grade_for(year, sid, max_grade)
    if computed is not None:
        differs = "" if values["grades"] == [computed] else " · 지금 고른 학년과 다릅니다"
        st.sidebar.caption(f"{year}년 입학이면 이번 학기 {computed}학년입니다(휴학·편입이면 직접 고치세요){differs}.")
    remember_conditions(userdata, stored, sid, values["departments"], values["grades"])
    values["credits"] = st.sidebar.slider(
        "학점 범위", 1.0, float(config.REG_MAX_WITH_CARRYOVER), step=CREDIT_STEP, key="credits",
    )
    for warning in credit_warnings(*values["credits"], values["grades"]):
        st.sidebar.warning(warning)
    values["min_major"] = st.sidebar.number_input("전공 최소 학점", 0.0, CREDIT_FIELD_MAX, step=CREDIT_STEP, key="min_major")
    values["free_days"] = st.sidebar.multiselect(
        "공강 요일", WEEKDAYS, format_func=lambda d: config.DAYS[d], key="free_days", **search_kwargs(placeholder="없음"),
    )
    values["avoid"] = st.sidebar.multiselect(
        "피하고 싶은 교시 (모든 요일)", ALL_PERIODS, format_func=period_label, key="avoid",
        **search_kwargs(placeholder="없음"),
    )
    values["blocked"] = blocked_time_input()

    options = course_options(courses, values["departments"])
    pick = search_kwargs(placeholder="과목명·코드·교수 입력")
    with st.sidebar.expander("과목 지정 (필수·제외·기이수)"):
        st.caption("본문의 '개설강좌 표'에서 체크해서 넣을 수도 있습니다.")
        init_state(f"req_{sid}", [], list(options))
        values["required"] = st.multiselect(
            "반드시 넣을 과목", list(options), format_func=options.get, key=f"req_{sid}", **pick,
        )
        pinned = {}
        names = {c.code: c.name for c in courses}
        for code in values["required"]:
            sections = section_options(courses, code)
            if len(sections) > 1:
                init_state(f"pin_{sid}_{code}", list(sections), list(sections))
                picked = st.multiselect(
                    f"{names.get(code, code)}({code}) 분반", list(sections), format_func=sections.get,
                    key=f"pin_{sid}_{code}", **search_kwargs(placeholder="비우면 모든 분반"),
                )
                if picked and len(picked) < len(sections):
                    pinned[code] = frozenset(picked)
        values["pinned"] = pinned
        init_state(f"exc_{sid}", [], list(options))
        init_state(f"done_{sid}", [], list(options))
        values["excluded"] = st.multiselect("뺄 과목", list(options), format_func=options.get, key=f"exc_{sid}", **pick)
        values["completed"] = st.multiselect(
            "이미 들은 과목", list(options), format_func=options.get, key=f"done_{sid}", **pick,
        )
        _completed_import(userdata, sid, courses, values["completed"])

    with st.sidebar.expander("후보 범위 (캠퍼스·야간·교양 등)"):
        campuses = sorted({c.campus for c in courses if c.campus})
        values["campus_auto"] = st.radio("캠퍼스", list(CAMPUS_MODES), horizontal=True, key="campus_mode") == CAMPUS_MODES[0]
        if values["campus_auto"]:
            values["campuses"] = []
        else:
            init_state(f"camp_{sid}", campuses, campuses)
            values["campuses"] = st.multiselect(
                "허용 캠퍼스", campuses, key=f"camp_{sid}", **search_kwargs(placeholder="캠퍼스 선택"),
            )
        values["night"] = st.radio("야간 강좌", list(NIGHT_MODES), format_func=NIGHT_MODES.get, horizontal=True, key="night")
        values["include_general"] = st.checkbox("교양 포함", key="inc_general")
        values["include_other"] = st.checkbox("일반선택·교직 등 포함", key="inc_other")
        values["include_remote"] = st.checkbox("원격 강좌 포함", key="inc_remote")
        values["include_no_time"] = st.checkbox("시간 없음·미정 강좌 포함", key="inc_notime")
        values["max_online"] = st.number_input("원격·시간 없는 강좌 최대 수", 0, MAX_ONLINE_LIMIT, key="max_online")
        values["max_general"] = st.number_input(
            "교양 최대 학점 (0이면 제한 없음)", 0.0, CREDIT_FIELD_MAX, step=CREDIT_STEP, key="max_general",
        )
        values["max_courses"] = st.number_input("최대 과목 수 (0이면 제한 없음)", 0, MAX_COURSES_LIMIT, key="max_courses")
        areas = sorted(set(data.areas.values()))
        if areas:
            init_state(f"areas_{sid}", [], areas)
            values["areas"] = st.multiselect(
                "교양영역(비우면 전체)", areas, key=f"areas_{sid}", **search_kwargs(placeholder="비우면 모든 영역"),
            )
        else:
            values["areas"] = []

    weights = {}
    with st.sidebar.expander("3. 선호도 (좋은 시간표 점수)"):
        st.caption("가중치가 클수록 그 항목을 더 중요하게 봅니다. 0이면 보지 않습니다.")
        for key in config.SCORE_KEYS:
            weights[key] = st.slider(
                f"{config.SCORE_LABELS[key]} 가중치", 0.0, WEIGHT_MAX, step=WEIGHT_STEP, key=f"w_{key}",
            )
        st.markdown("**점수 세부 설정**")
        values["consecutive_mode"] = st.radio(
            "연강", list(CONSECUTIVE_MODES), format_func=CONSECUTIVE_MODES.get, key="cons_mode"
        )
        values["max_run"] = st.number_input("허용 연속 교시 N", 1, MAX_RUN_LIMIT, key="max_run")
        values["lunch"] = st.multiselect(
            "점심시간 교시(하나라도 비면 점심 가능)", ALL_PERIODS, format_func=period_label, key="lunch",
            **search_kwargs(placeholder="없음"),
        )
        values["early"] = st.multiselect(
            "이른 수업 교시", ALL_PERIODS, format_func=period_label, key="early", **search_kwargs(placeholder="없음"),
        )
    values["weights"] = weights

    with st.sidebar.expander("4. 결과 설정 (개수·시간 제한·묶기)"):
        values["top_k"] = st.number_input("결과 개수", 1, MAX_TOP_K, key="top_k")
        values["timeout"] = st.number_input("탐색 시간 제한(초)", 1, MAX_TIMEOUT, key="timeout")
        values["merge"] = st.radio("결과 묶기", list(MERGE_MODES), format_func=MERGE_MODES.get, key="merge")
    remember_all_conditions(userdata, saved, sid)
    return values


def blocked_time_input() -> list[tuple[int, int]]:
    """요일별로 비울 시간(알바·동아리 등). '화5-7 목1-2'처럼 적으면 강의시간 파서로 읽는다. 반환: (요일, 교시) 목록."""
    text = st.sidebar.text_input(
        "요일별로 비울 시간 (예: 화5-7 목1-2)", key="blocked_text", max_chars=config.TEXT_FIELD_MAX,
        help="알바·동아리처럼 특정 요일의 일부 시간만 막을 때 씁니다. 그 시간에 걸리는 강좌는 후보에서 뺍니다.",
    )
    if not text.strip():
        return []
    try:
        parsed = parse_time(text)
    except TimeParseError as error:
        st.sidebar.warning(f"비울 시간을 읽지 못했습니다: {error}")
        return []
    if not parsed.slots:
        st.sidebar.warning("비울 시간에서 요일·교시를 찾지 못했습니다. 예: 화5-7 목1-2")
        return []
    st.sidebar.caption(f"비움: {format_slots(parsed.slots)}")
    return sorted(parsed.slots)


def build_options(
    values: dict, extra_codes: frozenset[str] = frozenset()
) -> tuple[FilterOptions, SolverOptions, ScoreOptions]:
    """위젯 값 → 필터·탐색·점수 설정. extra_codes(직접 추가한 강좌)는 학과·이수구분과 상관없이 후보."""
    filter_options = FilterOptions(
        departments=frozenset(values["departments"]),
        grades=frozenset(values["grades"]),
        campuses=None if values["campus_auto"] else frozenset(values["campuses"]),
        include_general=values["include_general"],
        include_other=values["include_other"],
        include_night={"auto": None, "yes": True, "no": False}[values["night"]],
        include_remote=values["include_remote"],
        include_no_time=values["include_no_time"],
        free_days=frozenset(values["free_days"]),
        avoid_periods=frozenset(values["avoid"]),
        blocked_slots=frozenset((int(d), int(p)) for d, p in values.get("blocked", [])),
        excluded_codes=frozenset(values["excluded"]),
        completed_codes=frozenset(values["completed"]),
        required_codes=frozenset(values["required"]),
        pinned_sections=values["pinned"],
        general_areas=frozenset(values["areas"]) if values["areas"] else None,
        extra_codes=extra_codes,
    )
    low, high = values["credits"]
    solver_options = SolverOptions(
        min_credits=low,
        max_credits=high,
        min_major_credits=values["min_major"],
        max_general_credits=values["max_general"] or None,
        max_courses=values["max_courses"] or None,
        max_online_courses=values["max_online"],
        top_k=int(values["top_k"]),
        timeout_sec=float(values["timeout"]),
        merge_section_variants=values["merge"] == "sections",
        merge_same_layout=values["merge"] == "layout",
    )
    score_options = ScoreOptions(
        weights=values["weights"],
        consecutive_mode=values["consecutive_mode"],
        max_consecutive=int(values["max_run"]),
        lunch_periods=frozenset(values["lunch"]),
        early_periods=frozenset(values["early"]),
    )
    return filter_options, solver_options, score_options


def values_key(values: dict) -> str:
    """조건이 바뀌었는지 비교할 키."""
    return json.dumps(values, sort_keys=True, ensure_ascii=False, default=lambda v: sorted(v) if isinstance(v, (set, frozenset)) else str(v))


# ---------------------------------------------------------------------------
# 본문
# ---------------------------------------------------------------------------


def results_tab(data: CatalogData, search: dict, root: str, palette: tuple[str, ...] | None = None) -> None:
    """요약, 결과 미리보기, 결과 목록, 시간표, 편집·저장, 내보내기."""
    result, filtered = search["result"], search["filtered"]
    status = "시간 제한 도달" if result.timed_out else "완료"
    st.caption(f"결과 {len(result.combinations)}개 · {status} · 탐색 {result.elapsed_sec:.1f}초 · "
               f"후보 과목 {len(filtered.groups)}개(분반 {filtered.section_count}개)")
    if result.timed_out:
        limit = float(search.get("timeout", 0) or 0)
        longer = extended_timeout(limit) if limit else 0.0
        left, right = st.columns([3, 1])
        left.caption(
            f"탐색 시간 제한({limit:.0f}초)에 걸려 그때까지 찾은 결과입니다. 더 좋은 시간표가 있을 수 있으니 "
            "**더 오래 찾기**를 눌러 보세요(지금 조건으로 다시 찾음)."
        )
        if longer > limit:
            right.button(f"더 오래 찾기 (최대 {longer:.0f}초)", key="search_longer", on_click=request_longer_search)
    for problem in filtered.problems + result.problems:
        st.warning(problem)
    with st.expander("탐색 정보 · 후보 과목 (평가한 조합, 제외 사유)"):
        cols = st.columns(4)
        cols[0].metric("평가한 조합", f"{result.solutions:,}")
        cols[1].metric("탐색 시간", f"{result.elapsed_sec:.2f}초")
        cols[2].metric("탐색 노드", f"{result.nodes:,}")
        cols[3].metric("상태", status)
        if not result.exhaustive:
            st.caption("점수 상한 가지치기로 결과에 들 수 없는 조합은 평가하지 않아, '평가한 조합'은 전체 가능한 조합 수가 아닙니다.")
        st.write({"제외 사유별 분반 수": dict(filtered.removed_counts())})
        st.dataframe(filtered.group_table(), hide_index=True)
    combos = result.combinations
    if not combos:
        st.info("조건을 만족하는 시간표가 없습니다. 위 안내를 보고 조건을 조정해 주세요.")
        return
    st.subheader("점수순 시간표")
    query = st.text_input(
        "결과에서 찾기 (과목명·교수·과목코드)", key="result_query",
        help="띄어 쓴 낱말이 모두 들어간 시간표만 보여 줍니다. 예: '자료구조 운영체제'는 두 과목이 다 있는 시간표.",
    )
    ranks = [r for r in range(1, len(combos) + 1) if combination_matches(combos[r - 1], query)]
    if not ranks:
        st.info(f"'{md(query)}'이(가) 들어간 시간표가 결과 {len(combos)}개 중에 없습니다. 찾을 말을 바꾸거나 지워 주세요.")
        export_section(data, combos, palette=palette)
        return
    if query.strip():
        st.caption(f"결과 {len(combos)}개 중 {len(ranks)}개")
    if st.session_state.get(RANK_KEY) not in ranks:
        st.session_state[RANK_KEY] = ranks[0]
    preview_section(combos, ranks, palette)
    with st.expander("결과 목록 표 (점수·학점·등교일·과목)"):
        st.dataframe(results_frame([combos[r - 1] for r in ranks], ranks), hide_index=True)
    rank = st.selectbox(
        "자세히 볼 시간표", ranks, key=RANK_KEY,
        format_func=lambda r: f"{r}위 · {combos[r - 1].score:.2f}점 · {combos[r - 1].credits:g}학점",
    )
    combo = combos[rank - 1]
    left, right = st.columns([3, 2])
    with left:
        st.html(timetable_html(combo, palette=palette))
    with right:
        if combo.breakdown:
            st.markdown(f"**항목별 점수** · {combo.score:.2f}점 ({combo.breakdown.percent:.0f}%)")
            st.dataframe(combo.breakdown.to_frame(), hide_index=True)
        if combo.alternative_blocks:
            more = "+" if combo.variant_count >= config.LAYOUT_ALTERNATIVES_LIMIT else ""
            st.markdown(f"**같은 시간표 모양의 교양 대안** {combo.variant_count}{more}개")
            st.dataframe(alternatives_frame(combo), hide_index=True)
        elif combo.variant_count > 1:
            st.caption(f"분반만 다른 조합 {combo.variant_count}개")
    st.dataframe(combination_courses_frame(combo), hide_index=True)
    sid = data.semester.id
    snapshots = [course_to_dict(c) for c in combo.courses]
    left, right = st.columns(2)
    left.button(
        "이 시간표 편집하기 (과목 추가·교체·직접 추가)", type="primary", on_click=open_in_editor,
        args=(sid, snapshots, f"결과 {rank}위"), key=f"edit_result_{rank}",
    )
    right.button(
        "내 시간표로 저장", on_click=save_new_timetable, args=(root, sid, snapshots, f"결과 {rank}위"),
        key=f"save_result_{rank}",
    )
    export_section(data, combos, ranks, palette)


RANK_KEY = "result_rank"


def show_rank(rank: int) -> None:
    """(버튼 콜백) 미리보기에서 고른 결과를 '자세히 볼 시간표'로."""
    st.session_state[RANK_KEY] = rank


def _days_text(combo: Combination) -> str:
    days = sorted({d for c in combo.courses for d, _ in c.slots})
    free = [config.DAYS[d] for d in WEEKDAYS[: config.GRID_BASE_DAYS] if d not in days]
    return f"등교 {len(days)}일" + (f" · 공강 {''.join(free)}" if free else "")


def preview_section(combos: list, ranks: list[int], palette: tuple[str, ...] | None) -> None:
    """상위 결과를 작은 시간표 그림으로 나란히(한눈에 비교). 누르면 아래 '자세히'로 간다."""
    shown = ranks[: config.RESULT_PREVIEW_COUNT]
    st.markdown(f"**그림으로 한눈에 보기** (위에서 {len(shown)}개)")
    cols = st.columns(config.RESULT_PREVIEW_COLUMNS)
    for index, rank in enumerate(shown):
        combo = combos[rank - 1]
        with cols[index % config.RESULT_PREVIEW_COLUMNS]:
            with st.container(border=True):
                st.markdown(f"**{rank}위** · {combo.score:.2f}점 · {combo.credits:g}학점  \n{_days_text(combo)}")
                st.html(courses_timetable_html(combo.courses, compact=True, palette=palette))
                current = st.session_state.get(RANK_KEY) == rank
                st.button("보고 있음" if current else "자세히 보기", key=f"preview_{rank}", disabled=current,
                          on_click=show_rank, args=(rank,))


def export_section(
    data: CatalogData, combos: list, ranks: list[int] | None = None, palette: tuple[str, ...] | None = None
) -> None:
    """결과를 엑셀로 내보내기(처음 값: 보이는 결과의 앞 EXPORT_DEFAULT_COUNT개)."""
    st.subheader("엑셀로 내보내기")
    shown = ranks or list(range(1, len(combos) + 1))
    extra = {"placeholder": "내보낼 시간표 고르기"} if supports("multiselect", "placeholder") else {}
    picked = st.multiselect(  # 여기서는 '전부 선택' 줄이 쓸모 있어 그대로 둔다
        "내보낼 시간표", list(range(1, len(combos) + 1)), default=shown[:EXPORT_DEFAULT_COUNT],
        format_func=lambda r: f"{r}위", **extra,
    )
    if picked:
        picked = sorted(picked)
        data_bytes = export_combinations(
            [combos[r - 1] for r in picked], ranks=picked, title=f"{data.semester.label} 시간표", palette=palette,
        )
        st.download_button(
            f"엑셀 받기 ({len(picked)}개 시간표)", data_bytes, file_name=f"시간표_{data.semester.id}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )


def links_section(userdata: UserDataStore) -> None:
    """수강신청 바로가기 링크와 편집."""
    links = userdata.links()
    for index, (name, url) in enumerate(links):
        st.sidebar.link_button(name, url)
    with st.sidebar.expander("바로가기 편집"):
        st.caption("2026-2 수강신청 안내문: 학교 홈페이지의 『수강신청 바로가기』로 접속해 신청합니다.")
        text = st.text_area(
            "한 줄에 '이름 | 주소'", value="\n".join(f"{n} | {u}" for n, u in links), height=90, key="links_text",
        )
        if st.button("바로가기 저장", key="links_save"):
            pairs = []
            for line in text.splitlines():
                if line.strip():
                    name, _, url = line.rpartition("|") if "|" in line else ("", "", line)
                    pairs.append((name.strip(), url.strip()))
            problems = userdata.set_links(pairs)
            for problem in problems:
                st.error(problem)
            if not problems:
                st.rerun()


def save_theme(userdata: UserDataStore) -> None:
    """(콜백) 고른 시간표 색 테마를 저장한다."""
    userdata.set_theme(st.session_state.get(THEME_KEY, config.DEFAULT_COLOR_THEME))


THEME_KEY = "theme"


def theme_section(userdata: UserDataStore) -> tuple[str, ...]:
    """시간표 색 테마 고르기(저장). 반환: 과목 색 차례."""
    if THEME_KEY not in st.session_state:
        st.session_state[THEME_KEY] = userdata.theme()
    with st.sidebar.expander("시간표 색"):
        name = st.radio("색 테마", list(config.COLOR_THEMES), key=THEME_KEY, horizontal=True,
                        on_change=save_theme, args=(userdata,),
                        help="화면·이미지(PNG)·인쇄·엑셀 시간표에 같이 씁니다. 흑백은 흑백 인쇄용입니다.")
    return tuple(config.COLOR_THEMES.get(name, config.COURSE_COLORS))


def generator_page(ctx: AppContext, root: str) -> None:
    """조건을 고르고 시간표를 자동으로 만든다."""
    if ctx.data is None:
        st.info("왼쪽에서 학기 데이터를 고르거나 올려 주세요.")
        return
    data = ctx.data
    courses = list(ctx.courses)
    semester = ctx.semester
    values = conditions_section(data, courses, ctx.userdata)
    run_side = st.sidebar.button("시간표 만들기", type="primary")
    st.sidebar.button("조건 초기화", key="reset_conditions", on_click=reset_conditions, args=(ctx.userdata, semester.id),
                      help="학과·학년·입학년도를 뺀 조건(학점·공강·비울 시간·과목 지정·선호도 등)을 기본값으로 되돌립니다. "
                           "조건은 자동으로 저장되어 다시 열어도 그대로입니다.")
    run_main = start_guide(values)
    run_more = st.session_state.pop(EXTEND_KEY, False)  # 결과 화면의 '더 오래 찾기'
    if run_side or run_main or run_more:
        timeout = extended_timeout(float(values["timeout"])) if run_more else float(values["timeout"])
        try:
            custom = frozenset(c.code for c in ctx.planner.custom_courses)
            filter_options, solver_options, score_options = build_options(values, custom)
            solver_options = replace(solver_options, timeout_sec=timeout)
            filtered = apply_filters(courses, filter_options)
            bar = st.progress(0.0, text="시간표를 찾는 중…")
            result = solve(filtered.groups, solver_options, scorer=Scorer(score_options),
                           progress=lambda p: show_progress(bar, p, timeout))
            bar.empty()
            st.session_state[SEARCH_KEY] = {
                "semester": semester.id,
                "signature": semester_signature(semester),
                "values": values_key(values),
                "filtered": filtered,
                "result": result,
                "timeout": timeout,
            }
        except ValueError as error:
            st.error(str(error))
    search = st.session_state.get(SEARCH_KEY)
    if search and (search["semester"] != semester.id or search["signature"] != semester_signature(semester)):
        search = None
    if not search:
        st.info("조건을 고른 뒤 **시간표 만들기**를 누르세요. 결과에서 마음에 드는 시간표를 골라 **편집하기**를 누르면 "
                "과목을 더하거나 바꿀 수 있습니다.")
    catalog_section(ctx, expanded=not search)
    if not search:
        return
    if search["values"] != values_key(values):
        st.caption("조건이 바뀌었습니다. 아래 결과는 이전 조건입니다. **시간표 만들기**를 다시 누르세요.")
    results_tab(data, search, root, ctx.palette)


EXTEND_KEY = "extend_search"


def extended_timeout(current: float) -> float:
    """'더 오래 찾기'의 시간 제한: 지금 제한의 몇 배와 기본 연장 시간 중 큰 쪽(최대 MAX_TIMEOUT초)."""
    return float(min(MAX_TIMEOUT, max(config.EXTENDED_TIMEOUT_SEC, current * config.EXTENDED_TIMEOUT_FACTOR)))


def request_longer_search() -> None:
    """(버튼 콜백) 다음 실행에서 더 긴 시간 제한으로 다시 찾게 한다."""
    st.session_state[EXTEND_KEY] = True


def show_progress(bar: DeltaGenerator, progress: SearchProgress, timeout: float) -> None:
    """탐색 진행 막대: 지난 시간/제한, 찾은 조합 수, 지금 1위 점수."""
    best = f" · 지금 1위 {progress.best_score:.2f}점" if progress.best_score is not None else ""
    bar.progress(min(1.0, progress.elapsed_sec / timeout) if timeout else 0.0,
                 text=f"시간표를 찾는 중… {progress.elapsed_sec:.0f}/{timeout:.0f}초 · 찾은 조합 {progress.solutions:,}개{best}")


def start_guide(values: dict) -> bool:
    """만드는 순서와 지금 조건 요약, 본문 '시간표 만들기' 버튼(휴대폰에서는 사이드바가 접혀 있어서). 반환: 눌렀는지."""
    departments = values["departments"]
    if departments:
        shown = departments[:GUIDE_DEPTS_SHOWN]
        dept_text = ", ".join(shown) + (f" 외 {len(departments) - len(shown)}개" if len(departments) > len(shown) else "")
    else:
        dept_text = "모든 학과(왼쪽에서 고르세요)"
    grade_text = ", ".join(str(g) for g in values["grades"]) + "학년" if values["grades"] else "모든 학년"
    low, high = values["credits"]
    must = f"{len(values['required'])}과목" if values["required"] else "없음"
    free = "".join(config.DAYS[d] for d in values["free_days"]) or "없음"
    blocked = format_slots(set(values.get("blocked", []))) or "없음"
    with st.container(border=True):
        st.markdown(
            f"**① 학과·학년** {md(dept_text)} · {grade_text}  \n"
            f"**② 꼭 넣을 과목** {must} (아래 개설강좌 표에서 체크하거나 왼쪽 '과목 지정'에서)  \n"
            f"**③ 학점·시간** {low:g}~{high:g}학점 · 공강 요일 {free} · 비울 시간 {md(blocked)}"
        )
        return st.button("시간표 만들기", type="primary", key="run_main")


def main() -> None:
    """화면 전체."""
    st.set_page_config(page_title="시간표 자동 생성기", layout="wide")
    keep_widget_state()
    read_share_link()
    toast = st.session_state.pop("toast", None)
    if toast:
        st.toast(md(toast))
    root = str(default_data_home())
    store = get_store(root)
    userdata = UserDataStore(Path(root))
    page = st.sidebar.radio("메뉴", PAGES, key=MENU_KEY)
    links_section(userdata)
    palette = theme_section(userdata)
    semester_id = semester_section(store, root)

    st.title("수강신청 시간표 자동 생성기")
    ctx = AppContext(store, userdata, palette=palette)
    if semester_id:
        semester = store.get(semester_id)
        data = get_catalog(root, semester_id, semester_signature(semester))
        planner = userdata.planner(semester_id)
        courses = tuple(data.courses) + tuple(planner.custom_courses)
        ctx = AppContext(store, userdata, semester, data, planner, courses, {c.key: c for c in courses}, palette)
        custom = f" · 직접 추가 {len(planner.custom_courses)}개" if planner.custom_courses else ""
        st.caption(
            f"{semester.label} · 강좌 {len(data.courses):,}개{custom} · 강의시간 해석 실패 {len(data.failures)}개 · "
            f"교양영역 {len(data.areas):,}과목"
        )
        for problem in planner.problems:
            st.warning(problem)
    elif page not in (PAGE_COMPARE, PAGE_GPA, PAGE_GRADUATION):
        st.markdown(
            "왼쪽에서 **개설강좌 파일**을 올리세요. 학교 포털 엑셀, 학과 시간표(Word·한글 표), 교양 편성표를 "
            "함께 올릴 수 있고 학기별로 보관됩니다."
        )
        st.sidebar.caption(f"수강신청 시간표 자동 생성기 {__version__}")
        return

    if page == PAGE_GENERATOR:
        generator_page(ctx, root)
    elif page == PAGE_EDITOR:
        editor_page(ctx)
    elif page == PAGE_COMPARE:
        compare_page(ctx)
    elif page == PAGE_AGENDA:
        agenda_page(ctx)
    elif page == PAGE_GPA:
        gpa_page(ctx)
    elif page == PAGE_GRADUATION:
        graduation_page(ctx)
    elif page == PAGE_DATA:
        data_page(ctx)
    st.sidebar.caption(f"수강신청 시간표 자동 생성기 {__version__}")


main()
