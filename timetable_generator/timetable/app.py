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
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from timetable import config  # noqa: E402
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
from timetable.catalog import (  # noqa: E402
    ROLE_AREAS,
    ROLE_COURSES,
    CatalogData,
    SemesterStore,
    default_data_home,
    ensure_demo_semester,
    inspect_file,
    semester_from_label,
)
from timetable.exporter import export_combinations  # noqa: E402
from timetable.filters import FilterOptions, apply_filters  # noqa: E402
from timetable.importers import SUPPORTED_EXTENSIONS, hwp_reader_available  # noqa: E402
from timetable.loader import auto_map_columns  # noqa: E402
from timetable.mytable import course_to_dict  # noqa: E402
from timetable.scorer import ScoreOptions, Scorer  # noqa: E402
from timetable.solver import SolverOptions, solve  # noqa: E402
from timetable.userdata import UserDataStore  # noqa: E402
from timetable.views import (  # noqa: E402
    alternatives_frame,
    combination_courses_frame,
    course_options,
    credit_warnings,
    department_options,
    period_label,
    results_frame,
    section_options,
    semester_signature,
    timetable_html,
)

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
EXPORT_DEFAULT_COUNT = 5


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


def describe_inspection(inspection, data: bytes, filename: str) -> None:  # noqa: ARG001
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


def mapping_editor(store: SemesterStore, semester_id: str, report) -> None:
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
        "timeout": int(config.DEFAULT_TIMEOUT_SEC), "merge": "layout",
    }
    defaults.update({f"w_{key}": float(config.DEFAULT_SCORE_WEIGHTS[key]) for key in config.SCORE_KEYS})
    return defaults


#: 학기마다 따로 두는 조건 위젯 키 앞부분(뒤에 학기 id).
SEMESTER_KEY_PREFIXES = ("dept_", "req_", "pin_", "exc_", "done_", "camp_", "areas_")


def keep_widget_state() -> None:
    """보이지 않는 메뉴의 조건 값이 지워지지 않게 다시 적어 둔다(Streamlit 권장 방법)."""
    keys = set(condition_defaults())
    for key in list(st.session_state.keys()):
        if key in keys or key.startswith(SEMESTER_KEY_PREFIXES):
            st.session_state[key] = st.session_state[key]


def _state(key: str, default: object, options: list | None = None) -> None:
    """위젯 키의 세션 값을 준비한다(없으면 기본값, 목록이면 지금 고를 수 있는 값만 남김)."""
    if key not in st.session_state:
        st.session_state[key] = default
    elif options is not None and isinstance(st.session_state[key], list):
        allowed = set(options)
        st.session_state[key] = [v for v in st.session_state[key] if v in allowed]


def conditions_section(data: CatalogData, courses: list) -> dict:
    """탐색 조건 위젯. 반환: 조건 값 사전. courses는 학기 강좌 + 직접 추가한 강좌."""
    sid = data.semester.id
    for key, default in condition_defaults().items():
        _state(key, default)
    st.sidebar.header("2. 내 조건")
    depts = department_options(courses)
    values: dict = {}
    _state(f"dept_{sid}", [], depts)
    values["departments"] = st.sidebar.multiselect("학과(개설학과)", depts, key=f"dept_{sid}")
    values["grades"] = st.sidebar.multiselect("학년", [1, 2, 3, 4, 5, 6], key="grades")
    values["credits"] = st.sidebar.slider(
        "학점 범위", 1.0, float(config.REG_MAX_WITH_CARRYOVER), step=CREDIT_STEP, key="credits",
    )
    for warning in credit_warnings(*values["credits"], values["grades"]):
        st.sidebar.warning(warning)
    values["min_major"] = st.sidebar.number_input("전공 최소 학점", 0.0, 24.0, step=CREDIT_STEP, key="min_major")
    values["free_days"] = st.sidebar.multiselect(
        "공강 요일", WEEKDAYS, format_func=lambda d: config.DAYS[d], key="free_days"
    )
    values["avoid"] = st.sidebar.multiselect("피하고 싶은 교시", ALL_PERIODS, format_func=period_label, key="avoid")

    options = course_options(courses)
    with st.sidebar.expander("과목 지정 (필수·제외·기이수)"):
        _state(f"req_{sid}", [], list(options))
        values["required"] = st.multiselect("반드시 넣을 과목", list(options), format_func=options.get, key=f"req_{sid}")
        pinned = {}
        for code in values["required"]:
            sections = section_options(courses, code)
            if len(sections) > 1:
                _state(f"pin_{sid}_{code}", list(sections), list(sections))
                picked = st.multiselect(
                    f"{options[code]} 분반", list(sections), format_func=sections.get, key=f"pin_{sid}_{code}",
                )
                if picked and len(picked) < len(sections):
                    pinned[code] = frozenset(picked)
        values["pinned"] = pinned
        _state(f"exc_{sid}", [], list(options))
        _state(f"done_{sid}", [], list(options))
        values["excluded"] = st.multiselect("뺄 과목", list(options), format_func=options.get, key=f"exc_{sid}")
        values["completed"] = st.multiselect("이미 들은 과목", list(options), format_func=options.get, key=f"done_{sid}")

    with st.sidebar.expander("후보 범위 (캠퍼스·야간·교양 등)"):
        campuses = sorted({c.campus for c in courses if c.campus})
        values["campus_auto"] = st.radio("캠퍼스", ["자동", "직접 선택"], horizontal=True, key="campus_mode") == "자동"
        if values["campus_auto"]:
            values["campuses"] = []
        else:
            _state(f"camp_{sid}", campuses, campuses)
            values["campuses"] = st.multiselect("허용 캠퍼스", campuses, key=f"camp_{sid}")
        values["night"] = st.radio("야간 강좌", list(NIGHT_MODES), format_func=NIGHT_MODES.get, horizontal=True, key="night")
        values["include_general"] = st.checkbox("교양 포함", key="inc_general")
        values["include_other"] = st.checkbox("일반선택·교직 등 포함", key="inc_other")
        values["include_remote"] = st.checkbox("원격 강좌 포함", key="inc_remote")
        values["include_no_time"] = st.checkbox("시간 없음·미정 강좌 포함", key="inc_notime")
        values["max_online"] = st.number_input("원격·시간 없는 강좌 최대 수", 0, 10, key="max_online")
        values["max_general"] = st.number_input("교양 최대 학점 (0이면 제한 없음)", 0.0, 24.0, step=CREDIT_STEP, key="max_general")
        values["max_courses"] = st.number_input("최대 과목 수 (0이면 제한 없음)", 0, 12, key="max_courses")
        areas = sorted(set(data.areas.values()))
        if areas:
            _state(f"areas_{sid}", [], areas)
            values["areas"] = st.multiselect("교양영역(비우면 전체)", areas, key=f"areas_{sid}")
        else:
            values["areas"] = []

    st.sidebar.header("3. 선호도")
    weights = {}
    for key in config.SCORE_KEYS:
        weights[key] = st.sidebar.slider(
            f"{config.SCORE_LABELS[key]} 가중치", 0.0, WEIGHT_MAX, step=WEIGHT_STEP, key=f"w_{key}",
        )
    values["weights"] = weights
    with st.sidebar.expander("점수 세부 설정"):
        values["consecutive_mode"] = st.radio(
            "연강", list(CONSECUTIVE_MODES), format_func=CONSECUTIVE_MODES.get, key="cons_mode"
        )
        values["max_run"] = st.number_input("허용 연속 교시 N", 1, 8, key="max_run")
        values["lunch"] = st.multiselect(
            "점심시간 교시(하나라도 비면 점심 가능)", ALL_PERIODS, format_func=period_label, key="lunch",
        )
        values["early"] = st.multiselect("이른 수업 교시", ALL_PERIODS, format_func=period_label, key="early")

    st.sidebar.header("4. 결과")
    values["top_k"] = st.sidebar.number_input("결과 개수", 1, MAX_TOP_K, key="top_k")
    values["timeout"] = st.sidebar.number_input("탐색 시간 제한(초)", 1, MAX_TIMEOUT, key="timeout")
    values["merge"] = st.sidebar.radio("결과 묶기", list(MERGE_MODES), format_func=MERGE_MODES.get, key="merge")
    return values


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


def results_tab(data: CatalogData, search: dict, root: str) -> None:
    """요약, 결과 목록, 시간표, 편집·저장, 내보내기."""
    result, filtered = search["result"], search["filtered"]
    cols = st.columns(4)
    cols[0].metric("평가한 조합", f"{result.solutions:,}")
    cols[1].metric("탐색 시간", f"{result.elapsed_sec:.2f}초")
    cols[2].metric("탐색 노드", f"{result.nodes:,}")
    cols[3].metric("상태", "시간 제한 도달" if result.timed_out else "완료")
    if result.timed_out:
        st.caption(
            "탐색 시간 제한에 걸려 그때까지 찾은 결과를 보여 줍니다. 끝까지 찾으려면 왼쪽 "
            "'4. 결과 → 탐색 시간 제한(초)'을 늘리세요."
        )
    if not result.exhaustive:
        st.caption("점수 상한 가지치기로 결과에 들 수 없는 조합은 평가하지 않아, '평가한 조합'은 전체 가능한 조합 수가 아닙니다.")
    for problem in filtered.problems + result.problems:
        st.warning(problem)
    with st.expander(f"후보: 과목 {len(filtered.groups)}개 · 분반 {filtered.section_count}개 (필터 결과)"):
        st.write({"제외 사유별 분반 수": dict(filtered.removed_counts())})
        st.dataframe(filtered.group_table(), hide_index=True)
    combos = result.combinations
    if not combos:
        st.info("조건을 만족하는 시간표가 없습니다. 위 안내를 보고 조건을 조정해 주세요.")
        return
    st.subheader("점수순 시간표")
    st.dataframe(results_frame(combos), hide_index=True)
    rank = st.selectbox(
        "자세히 볼 시간표", list(range(1, len(combos) + 1)),
        format_func=lambda r: f"{r}위 · {combos[r - 1].score:.2f}점 · {combos[r - 1].credits:g}학점",
    )
    combo = combos[rank - 1]
    left, right = st.columns([3, 2])
    with left:
        st.html(timetable_html(combo))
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
    st.subheader("엑셀로 내보내기")
    picked = st.multiselect(
        "내보낼 시간표", list(range(1, len(combos) + 1)),
        default=list(range(1, min(EXPORT_DEFAULT_COUNT, len(combos)) + 1)), format_func=lambda r: f"{r}위",
    )
    if picked:
        picked = sorted(picked)
        data_bytes = export_combinations(
            [combos[r - 1] for r in picked], ranks=picked, title=f"{data.semester.label} 시간표"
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


def generator_page(ctx: AppContext, root: str) -> None:
    """조건을 고르고 시간표를 자동으로 만든다."""
    if ctx.data is None:
        st.info("왼쪽에서 학기 데이터를 고르거나 올려 주세요.")
        return
    data = ctx.data
    courses = list(ctx.courses)
    semester = ctx.semester
    values = conditions_section(data, courses)
    if st.sidebar.button("시간표 만들기", type="primary"):
        try:
            custom = frozenset(c.code for c in ctx.planner.custom_courses)
            filter_options, solver_options, score_options = build_options(values, custom)
            with st.spinner("시간표를 찾는 중…"):
                filtered = apply_filters(courses, filter_options)
                result = solve(filtered.groups, solver_options, scorer=Scorer(score_options))
            st.session_state[SEARCH_KEY] = {
                "semester": semester.id,
                "signature": semester_signature(semester),
                "values": values_key(values),
                "filtered": filtered,
                "result": result,
            }
        except ValueError as error:
            st.error(str(error))
    search = st.session_state.get(SEARCH_KEY)
    if search and (search["semester"] != semester.id or search["signature"] != semester_signature(semester)):
        search = None
    if not search:
        st.info("왼쪽에서 학과·학년·학점 등 조건을 고르고 **시간표 만들기**를 누르세요. 결과에서 마음에 드는 시간표를 "
                "골라 **편집하기**를 누르면 과목을 더하거나 바꿀 수 있습니다.")
        return
    if search["values"] != values_key(values):
        st.caption("조건이 바뀌었습니다. 아래 결과는 이전 조건입니다. **시간표 만들기**를 다시 누르세요.")
    results_tab(data, search, root)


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
    semester_id = semester_section(store, root)

    st.title("수강신청 시간표 자동 생성기")
    ctx = AppContext(store, userdata)
    if semester_id:
        semester = store.get(semester_id)
        data = get_catalog(root, semester_id, semester_signature(semester))
        planner = userdata.planner(semester_id)
        courses = tuple(data.courses) + tuple(planner.custom_courses)
        ctx = AppContext(store, userdata, semester, data, planner, courses, {c.key: c for c in courses})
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


main()
