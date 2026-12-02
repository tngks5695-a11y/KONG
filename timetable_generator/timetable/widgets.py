"""Streamlit 위젯 도우미(여러 화면이 같이 쓴다).

- search_kwargs: 글자로 찾는 선택 칸 옵션. 최신 Streamlit의 '전부 선택(Select all / Select N matches)' 줄을 끄고
  (입력한 뒤 Enter 한 번에 검색된 항목이 전부 들어가던 실수 방지), 입력한 글자가 그대로 들어 있는 항목만 찾게 한다
  ('드론'에 '푸드코디네이션'이 걸리던 퍼지 검색 대신). 그런 옵션이 없는 예전 버전에는 넘기지 않는다.
- selection_default_kwargs: 표를 처음 그릴 때 체크해 둘 행(되는 버전만).
- init_state / follow_state: 위젯 키의 세션 값을 준비한다(위젯에 기본값을 넘기지 않아 '기본값과 세션 값' 경고가 없다).
- course_filter_widgets: 학과·학년·이수구분·검색 칸(개설강좌 표와 내 시간표 후보 표가 같이 쓴다).
"""

from __future__ import annotations

import inspect
from functools import lru_cache
from typing import Any, Iterable, Sequence

import streamlit as st

from timetable import config
from timetable.models import Course
from timetable.views import CATEGORY_LABELS, CourseFilter, department_options

GRADE_CHOICES = list(range(1, config.GRADE_MAX + 1))
#: 표 거르기 칸 키 끝부분(앞에 화면별 접두어, 뒤에 학기 id). 메뉴를 옮겨도 값이 남게 app.keep_widget_state가 쓴다.
FILTER_KEY_PARTS = ("_depts_", "_grades_", "_kinds_", "_query_", "_days_", "_periods_", "_credits_", "_online_")
WEEK_DAYS = list(range(config.SATURDAY_INDEX + 1))  # 월~토
ALL_PERIOD_RANGE = (config.MIN_PERIOD, config.MAX_PERIOD)


@lru_cache(maxsize=None)
def _parameters(widget: str) -> frozenset[str]:
    function = getattr(st, widget, None)
    if function is None:
        return frozenset()
    try:
        return frozenset(inspect.signature(function).parameters)
    except (TypeError, ValueError):
        return frozenset()


def supports(widget: str, parameter: str) -> bool:
    """설치된 Streamlit의 위젯이 그 인자를 받는지."""
    return parameter in _parameters(widget)


def search_kwargs(widget: str = "multiselect", placeholder: str | None = None) -> dict[str, Any]:
    """글자로 찾는 선택 칸 옵션(되는 것만): 전부 선택 줄 끄기, 글자 그대로 포함 검색, 한국어 안내 문구."""
    kwargs: dict[str, Any] = {}
    if supports(widget, "select_all"):
        kwargs["select_all"] = False
    if supports(widget, "filter_mode"):
        kwargs["filter_mode"] = "contains"
    if placeholder is not None and supports(widget, "placeholder"):
        kwargs["placeholder"] = placeholder
    return kwargs


def selection_default_kwargs(rows: Sequence[int]) -> dict[str, Any]:
    """표를 처음 그릴 때 체크해 둘 행(selection_default를 받는 버전만)."""
    if rows and supports("dataframe", "selection_default"):
        return {"selection_default": {"selection": {"rows": list(rows)}}}
    return {}


def init_state(key: str, default: object, options: Iterable | None = None) -> None:
    """위젯 키의 세션 값을 준비한다(없으면 기본값, 목록이면 지금 고를 수 있는 값만 남김)."""
    if key not in st.session_state:
        st.session_state[key] = default
    elif options is not None and isinstance(st.session_state[key], list):
        allowed = set(options)
        st.session_state[key] = [v for v in st.session_state[key] if v in allowed]


def follow_state(key: str, source: list, options: Iterable) -> None:
    """위젯 값이 다른 칸(source)을 따라가게 한다. 사용자가 이 칸을 직접 바꿨으면 그 값을 둔다.

    처음에는 source로 채우고, 그 뒤 source가 바뀌었을 때 이 칸이 아직 예전 source 그대로면 새 source로 바꾼다.
    """
    allowed = list(options)
    value = [v for v in source if v in allowed]
    mirror = f"{key}__source"
    if key not in st.session_state or st.session_state[key] == st.session_state.get(mirror):
        st.session_state[key] = value
    st.session_state[mirror] = value
    init_state(key, value, allowed)


def course_filter_widgets(
    courses: Sequence[Course], sid: str, prefix: str, *, departments: list[str], grades: list[int],
    kinds: Sequence[str] = ("전공", "교양"),
) -> CourseFilter:
    """학과·학년·이수구분·검색 칸(한 줄). 학과·학년은 departments·grades('시간표 만들기' 조건)를 따라간다."""
    depts = department_options(courses)
    labels = list(CATEGORY_LABELS.values())
    follow_state(f"{prefix}_depts_{sid}", departments, depts)
    follow_state(f"{prefix}_grades_{sid}", grades, GRADE_CHOICES)
    init_state(f"{prefix}_kinds_{sid}", [k for k in kinds if k in labels], labels)
    init_state(f"{prefix}_query_{sid}", "")
    credit_choices = sorted({c.credits for c in courses})
    init_state(f"{prefix}_days_{sid}", [], WEEK_DAYS)
    init_state(f"{prefix}_periods_{sid}", ALL_PERIOD_RANGE)
    init_state(f"{prefix}_credits_{sid}", [], credit_choices)
    init_state(f"{prefix}_online_{sid}", True)
    # 두 줄: 학과·학년·이수구분 / 검색·시간·학점(한 줄에 다섯 칸이면 학과 이름·검색 칸 이름이 잘린다)
    a, b, c = st.columns([4, 2, 3])
    d, e = st.columns([7, 2])
    picked = a.multiselect("전공 과목 학과", depts, key=f"{prefix}_depts_{sid}",
                           help="'시간표 만들기'의 학과를 따라갑니다. 비우면 모든 학과.",
                           **search_kwargs(placeholder="비우면 모든 학과"))
    years = b.multiselect("학년(전공)", GRADE_CHOICES, key=f"{prefix}_grades_{sid}",
                          help="전공 과목의 대상학년. 교양은 학년과 상관없이 보입니다.",
                          **search_kwargs(placeholder="비우면 모든 학년"))
    chosen = c.multiselect("이수구분", labels, key=f"{prefix}_kinds_{sid}", **search_kwargs(placeholder="비우면 모두"))
    query = d.text_input("검색 (과목명·교수·코드·시간)", key=f"{prefix}_query_{sid}",
                         help="띄어 쓴 낱말이 모두 들어 있는 강좌만 보여 줍니다. 예: '자료구조 김', '월3'")
    active = sum(bool(x) for x in (st.session_state[f"{prefix}_days_{sid}"],
                                   tuple(st.session_state[f"{prefix}_periods_{sid}"]) != ALL_PERIOD_RANGE,
                                   st.session_state[f"{prefix}_credits_{sid}"],
                                   not st.session_state[f"{prefix}_online_{sid}"]))
    e.markdown("&nbsp;")  # 다른 칸의 이름 줄과 높이를 맞춘다
    with e.popover(f"시간·학점{f' ({active})' if active else ''}"):
        st.caption("수업이 모두 이 요일·교시 안에 있는 강좌만 보여 줍니다(빈 시간대 찾기).")
        days = st.multiselect("요일", WEEK_DAYS, format_func=lambda i: config.DAYS[i], key=f"{prefix}_days_{sid}",
                              **search_kwargs(placeholder="비우면 모든 요일"))
        periods = st.slider("교시 범위", config.MIN_PERIOD, config.MAX_PERIOD, key=f"{prefix}_periods_{sid}")
        credits = st.multiselect("학점", credit_choices, format_func=lambda v: f"{v:g}학점",
                                 key=f"{prefix}_credits_{sid}", **search_kwargs(placeholder="비우면 모든 학점"))
        online = st.checkbox("원격·시간 없는 강좌도 보기", key=f"{prefix}_online_{sid}")
    categories = frozenset(cat for cat, label in CATEGORY_LABELS.items() if label in chosen)
    window = None if tuple(periods) == ALL_PERIOD_RANGE else (int(periods[0]), int(periods[1]))
    return CourseFilter(frozenset(picked), frozenset(years), categories, query, frozenset(days), window,
                        frozenset(credits), bool(online))
