"""Phase 5: Streamlit 화면 연기 테스트(브라우저 없이 AppTest로 실행).

보관함 위치(TIMETABLE_HOME)를 임시 폴더로 바꿔 실제 사용자 데이터에 닿지 않는다.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from timetable.catalog import ROLE_COURSES, SemesterName, SemesterStore

if TYPE_CHECKING:
    from streamlit.testing.v1 import AppTest
    from streamlit.testing.v1.element_tree import Button

testing = pytest.importorskip("streamlit.testing.v1")

APP = Path(__file__).resolve().parent.parent / "timetable" / "app.py"
TIMEOUT_SEC = 120
HEADER = "교과목코드,분반,교과목명,학점,이수구분,강의시간,개설학과,학년\n"
FIRST = HEADER + (
    "A100,01,자료구조,3,전공필수,월1 월2 월3,컴퓨터공학과,2\n"
    "A100,02,자료구조,3,전공필수,화1 화2 화3,컴퓨터공학과,2\n"
    "A200,01,이산수학,3,전공선택,수1 수2 수3,컴퓨터공학과,2\n"
    "G100,01,글쓰기,3,교양선택,목1 목2 목3,교양,\n"
)
CORRECTION = HEADER + "A300,01,운영체제,3,전공선택,금1 금2 금3,컴퓨터공학과,2\n"


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "home"
    monkeypatch.setenv("TIMETABLE_HOME", str(path))
    return path


def run_app() -> AppTest:
    app = testing.AppTest.from_file(str(APP), default_timeout=TIMEOUT_SEC)
    app.run()
    assert not app.exception, app.exception
    return app


def button(app: AppTest, label: str) -> Button:
    return next(b for b in app.button if b.label.startswith(label))


def captions(app: AppTest) -> str:
    return "\n".join(c.value for c in app.caption)


def test_first_run_offers_demo(home: Path) -> None:
    app = run_app()
    assert button(app, "예시 데이터")
    assert any("개설강좌 파일" in m.value for m in app.markdown)


def test_demo_search_and_export(home: Path) -> None:
    app = run_app()
    button(app, "예시 데이터").click().run()
    assert not app.exception
    assert "예시(mock 50강좌)" in captions(app)
    departments = app.sidebar.multiselect[0]
    assert departments.label == "학과(개설학과)"
    departments.set_value([departments.options[0]]).run()
    button(app, "시간표 만들기").click().run()
    assert not app.exception
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["상태"] == "완료"
    assert [s.value for s in app.subheader] == ["점수순 시간표", "엑셀로 내보내기"]
    (download,) = app.get("download_button")
    assert download.proto.label.startswith("엑셀 받기")


def test_uploaded_semester_is_applied(home: Path) -> None:
    """보관함에 올린 학기를 고르고, 파일을 더 올리면 다시 읽어 바로 반영한다."""
    store = SemesterStore(home)
    sid = store.ensure(SemesterName("2026-2", "2026학년도 2학기")).id
    store.add_file(sid, "개설강좌.csv", FIRST.encode("utf-8-sig"), ROLE_COURSES)

    app = run_app()
    assert "2026학년도 2학기 · 강좌 4개" in captions(app)
    app.sidebar.multiselect(key=f"dept_{sid}").set_value(["컴퓨터공학과"]).run()
    app.sidebar.slider(key="credits").set_value((6.0, 9.0)).run()
    button(app, "시간표 만들기").click().run()
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["상태"] == "완료"

    store.add_file(sid, "정정.csv", CORRECTION.encode("utf-8-sig"), ROLE_COURSES)
    app.run()
    assert not app.exception
    assert "2026학년도 2학기 · 강좌 5개" in captions(app)
    assert any("시간표 만들기" in i.value for i in app.info)  # 데이터가 바뀌어 이전 결과는 지움


# ---------------------------------------------------------------------------
# Phase 6: 메뉴, 내 시간표 편집·저장, 직접 추가, D-day, 공유 링크, 학점 계산기, 바로가기
# ---------------------------------------------------------------------------


def by_label(elements: Iterable[Any], label: str) -> Any:
    return next(e for e in elements if e.label == label)


def start_demo_search(app: AppTest) -> None:
    button(app, "예시 데이터").click().run()
    departments = app.sidebar.multiselect[0]
    departments.set_value([departments.options[0]]).run()
    app.sidebar.multiselect(key="grades").set_value([2]).run()
    button(app, "시간표 만들기").click().run()
    assert not app.exception


def planner_file(home: Path) -> dict:
    import json

    (path,) = list((home / "semesters").glob("*/planner.json"))
    return json.loads(path.read_text(encoding="utf-8"))


def test_menu_keeps_conditions(home: Path) -> None:
    app = run_app()
    button(app, "예시 데이터").click().run()
    app.sidebar.multiselect(key="grades").set_value([2, 3]).run()
    app.sidebar.slider(key="credits").set_value((12.0, 15.0)).run()
    for page in ("학점 계산기", "비교·공강", "시간표 만들기"):
        app.sidebar.radio(key="menu").set_value(page).run()
        assert not app.exception, page
    assert app.sidebar.multiselect(key="grades").value == [2, 3]
    assert app.sidebar.slider(key="credits").value == (12.0, 15.0)


def test_result_to_editor_and_save(home: Path) -> None:
    app = run_app()
    start_demo_search(app)
    button(app, "이 시간표 편집하기").click().run()
    assert not app.exception
    assert app.session_state["menu"] == "내 시간표"
    assert [h.value for h in app.header][0] == "내 시간표"
    metrics = {m.label: m.value for m in app.metric}
    assert float(metrics["총 학점"]) > 0
    assert {"들어 있는 과목", "넣을 수 있는 과목", "바꿀 수 있는 과목", "저장·출력·공유"} <= {s.value for s in app.subheader}
    button(app, "저장").click().run()
    assert not app.exception
    saved = planner_file(home)["timetables"]
    assert len(saved) == 1 and saved[0]["name"] == "결과 1위" and saved[0]["courses"]


def test_custom_course_from_form(home: Path) -> None:
    app = run_app()
    button(app, "예시 데이터").click().run()
    app.sidebar.radio(key="menu").set_value("내 시간표").run()
    by_label(app.text_input, "과목명 *").set_value("토익 스터디")
    by_label(app.text_input, "강의시간 직접 입력 (예: 월1-3 수5, 화3,4)").set_value("토1-2")
    by_label(app.text_input, "강의실").set_value("도서관")
    button(app, "직접 추가").click().run()
    assert not app.exception
    custom = planner_file(home)["custom_courses"]
    assert [(c["code"], c["name"], c["slots"], c["room"]) for c in custom] == [("직접001", "토익 스터디", [[5, 1], [5, 2]], "도서관")]
    assert {m.label: m.value for m in app.metric}["총 학점"] == "3"  # 편집 중인 시간표에도 들어감


def test_custom_course_needs_time(home: Path) -> None:
    app = run_app()
    button(app, "예시 데이터").click().run()
    app.sidebar.radio(key="menu").set_value("내 시간표").run()
    by_label(app.text_input, "과목명 *").set_value("시간 없는 과목")
    button(app, "직접 추가").click().run()
    assert any("수업 시간을 고르거나" in e.value for e in app.error)


def test_add_event(home: Path) -> None:
    app = run_app()
    button(app, "예시 데이터").click().run()
    app.sidebar.radio(key="menu").set_value("시험·과제 D-day").run()
    by_label(app.text_input, "제목 *").set_value("자료구조 중간고사")
    by_label(app.text_input, "시각 (선택)").set_value("14:00")
    button(app, "일정 추가").click().run()
    assert not app.exception
    (event,) = planner_file(home)["events"]
    assert (event["kind"], event["title"], event["time"]) == ("시험", "자료구조 중간고사", "14:00")


def test_share_link_opens_compare(home: Path) -> None:
    from tests.course_factory import MON, block, make_course
    from timetable.mytable import encode_share

    code = encode_share("친구 시간표", "2026학년도 2학기", [make_course("A1", name="자료구조", slots=block(MON, 1, 3))])
    app = testing.AppTest.from_file(str(APP), default_timeout=TIMEOUT_SEC)
    app.query_params["share"] = code
    app.run()
    assert not app.exception
    assert app.session_state["menu"] == "비교·공강"
    assert "공유 · 친구 시간표" in app.multiselect(key="compare_choice").value


def test_gpa_import_from_saved_timetable(home: Path) -> None:
    import json

    from tests.course_factory import MON, block, make_course
    from timetable.mytable import SavedTimetable
    from timetable.userdata import UserDataStore

    store = SemesterStore(home)
    sid = store.ensure(SemesterName("2026-2", "2026학년도 2학기")).id
    store.add_file(sid, "개설강좌.csv", FIRST.encode("utf-8-sig"), ROLE_COURSES)
    UserDataStore(home).save_timetable(sid, SavedTimetable.new("A", [make_course("A100", "01", name="자료구조", slots=block(MON, 1, 3))]))
    app = run_app()
    app.sidebar.radio(key="menu").set_value("학점 계산기").run()
    button(app, "과목 불러오기").click().run()
    assert not app.exception
    records = json.loads((home / "gpa.json").read_text(encoding="utf-8"))["records"]
    assert [(r["semester"], r["name"], r["credits"], r["grade"]) for r in records] == [("2026-2", "자료구조", 3.0, "")]
    assert {m.label: m.value for m in app.metric}["예정 학점"] == "3"


def test_edit_links(home: Path) -> None:
    import json

    app = run_app()
    app.sidebar.text_area(key="links_text").set_value("포털 | https://portal.example.ac.kr\n잘못 | ftp://x").run()
    button(app, "바로가기 저장").click().run()
    assert any("http://" in e.value for e in app.sidebar.error)
    app.sidebar.text_area(key="links_text").set_value("포털 | https://portal.example.ac.kr").run()
    button(app, "바로가기 저장").click().run()
    assert not app.exception
    links = json.loads((home / "settings.json").read_text(encoding="utf-8"))["links"]
    assert links == [{"name": "포털", "url": "https://portal.example.ac.kr"}]


def test_untrusted_names_are_escaped(home: Path) -> None:
    """공유받은 이름의 마크다운 링크·이미지 문법이 동작하지 않게 이스케이프한다."""
    from tests.course_factory import MON, block, make_course
    from timetable.app_pages import md
    from timetable.mytable import encode_share

    assert md("[x](http://e) ![i](http://e/i.png) a_b *c* $d$") == (
        "\\[x\\]\\(http://e\\) \\!\\[i\\]\\(http://e/i\\.png\\) a\\_b \\*c\\* \\$d\\$"
    )
    code = encode_share("[클릭](http://evil.example)", "", [make_course("A1", slots=block(MON, 1, 2))])
    app = testing.AppTest.from_file(str(APP), default_timeout=TIMEOUT_SEC)
    app.query_params["share"] = code
    app.run()
    assert not app.exception
    shown = " ".join(m.value for m in app.markdown)
    assert "\\[클릭\\]\\(http://evil\\.example\\)" in shown and "](http://evil.example)" not in shown


def test_free_time_summary_is_not_strikethrough(home: Path) -> None:
    """'6~9교시(14:00~17:50)'의 물결표가 마크다운 취소선으로 바뀌지 않게 이스케이프한다."""
    app = run_app()
    start_demo_search(app)
    button(app, "이 시간표 편집하기").click().run()
    app.toggle(key="show_free_예시-mock").set_value(True).run()  # 예시 학기 id
    assert not app.exception
    lines = [c.value for c in app.caption if "교시" in c.value and ("하루 종일" in c.value or "수업" in c.value)]
    assert lines and all("~" not in line.replace("\\~", "") for line in lines)


# ---------------------------------------------------------------------------
# Phase 7: 졸업 요건
# ---------------------------------------------------------------------------


def test_graduation_page_and_require_offered(home: Path) -> None:
    """졸업 요건: 저장한 학과·입학년도로 열리고, 이번 학기에 열리는 미이수 필수 과목을 시간표 만들기에 넣는다."""
    from timetable.gpa import GradeRecord
    from timetable.userdata import UserDataStore

    header = "교과목코드,분반,교과목명,학점,이수구분,강의시간,개설학과\n"
    rows = "2007886,01,선형대수및프로그래밍,3,전공필수,월1 월2 월3,스마트인프라공학과\n2009311,01,융합캡스톤디자인,3,전공선택,화1 화2 화3,스마트인프라공학과\n"
    store = SemesterStore(home)
    sid = store.ensure(SemesterName("2026-2", "2026학년도 2학기")).id
    store.add_file(sid, "개설강좌.csv", (header + rows).encode("utf-8-sig"), ROLE_COURSES)
    data = UserDataStore(home)
    data.save_gpa_records([GradeRecord("2023-1", "소프트웨어IoT공학", 3, "A+", code="2009312"),
                           GradeRecord("2023-1", "글쓰기기초", 2, "A0")])
    data.set_profile("2023|스마트인프라공학과|단일전공")

    app = run_app()
    app.sidebar.radio(key="menu").set_value("졸업 요건").run()
    assert not app.exception
    assert [s.value for s in app.selectbox][:3] == [2023, "스마트인프라공학과", "단일전공"]
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["졸업 학점"] == "5 / 130" and metrics["미이수 필수 과목"] == "17"
    button(app, "이번 학기에 열리는 2과목").click().run()
    assert not app.exception
    assert app.session_state["menu"] == "시간표 만들기"
    assert sorted(app.session_state[f"req_{sid}"]) == ["2007886", "2009311"]
    assert sorted(app.sidebar.multiselect(key=f"req_{sid}").value) == ["2007886", "2009311"]


def test_graduation_profile_is_saved(home: Path) -> None:
    from timetable.userdata import UserDataStore

    app = run_app()
    app.sidebar.radio(key="menu").set_value("졸업 요건").run()
    assert not app.exception
    app.selectbox(key="grad_year").set_value(2026).run()
    app.selectbox(key="grad_name_2026").set_value("컴퓨터공학과").run()
    assert not app.exception
    assert UserDataStore(home).profile().startswith("2026|컴퓨터공학과|")
    assert {m.label for m in app.metric} >= {"졸업 학점", "남은 학점"}


# ---------------------------------------------------------------------------
# Phase 8: 선택·검색 보완, 내 정보, 화면 사이 연결
# ---------------------------------------------------------------------------


def semester_with_first(home: Path) -> str:
    store = SemesterStore(home)
    sid = store.ensure(SemesterName("2026-2", "2026학년도 2학기")).id
    store.add_file(sid, "개설강좌.csv", FIRST.encode("utf-8-sig"), ROLE_COURSES)
    return sid


def test_import_completed_from_gpa_and_rerun(home: Path) -> None:
    """학점 계산기에서 학점을 딴 과목을 '이미 들은 과목'으로 불러온다. 버튼이 있는 채로 다시 실행해도 오류가 없다
    (버튼 키가 메뉴를 옮겨도 남기는 조건 키 앞부분과 겹치면 Streamlit이 값을 다시 적지 못해 멈췄던 문제)."""
    from timetable.gpa import GradeRecord
    from timetable.userdata import UserDataStore

    sid = semester_with_first(home)
    UserDataStore(home).save_gpa_records([
        GradeRecord("2025-1", "이산수학", 3, "A0", code="A200"), GradeRecord("2025-1", "글쓰기", 3, "F"),
    ])
    app = run_app()
    app.run()  # 버튼이 그려진 뒤 한 번 더
    assert not app.exception, app.exception
    button(app, "학점 계산기에서 학점을 딴 과목 불러오기 (1과목)").click().run()
    assert not app.exception, app.exception
    assert app.session_state[f"done_{sid}"] == ["A200"]
    app.run()
    assert not app.exception
    assert any("모두 들어 있습니다" in c.value for c in app.caption)


def test_profile_is_remembered_after_reload(home: Path) -> None:
    import json

    sid = semester_with_first(home)
    app = run_app()
    app.sidebar.multiselect(key=f"dept_{sid}").set_value(["컴퓨터공학과"]).run()
    app.sidebar.multiselect(key="grades").set_value([2]).run()
    assert not app.exception
    saved = json.loads((home / "settings.json").read_text(encoding="utf-8"))["me"]
    assert saved["departments"] == ["컴퓨터공학과"] and saved["grades"] == [2] and saved["grades_semester"] == sid
    again = run_app()  # 새로고침(새 세션)
    assert again.sidebar.multiselect(key=f"dept_{sid}").value == ["컴퓨터공학과"]
    assert again.sidebar.multiselect(key="grades").value == [2]


def test_admission_year_sets_grade_and_graduation_profile_fills_department(home: Path) -> None:
    from timetable.userdata import UserDataStore

    header = "교과목코드,분반,교과목명,학점,이수구분,강의시간,개설학과,학년\n"
    rows = "2007886,01,선형대수및프로그래밍,3,전공필수,월1 월2 월3,스마트인프라공학과,2\n2009311,01,융합캡스톤디자인,3,전공선택,화1 화2 화3,스마트인프라공학과,4\n"
    store = SemesterStore(home)
    sid = store.ensure(SemesterName("2026-2", "2026학년도 2학기")).id
    store.add_file(sid, "개설강좌.csv", (header + rows).encode("utf-8-sig"), ROLE_COURSES)
    UserDataStore(home).set_profile("2023|스마트인프라공학과|단일전공")
    app = run_app()
    assert app.sidebar.multiselect(key=f"dept_{sid}").value == ["스마트인프라공학과"]  # 졸업 요건의 학과에서
    assert app.sidebar.selectbox(key="admission_year").value == 2023
    assert app.sidebar.multiselect(key="grades").value == [4]  # 2026 - 2023 + 1
    assert any("이번 학기 4학년" in c.value for c in app.sidebar.caption)
    app.sidebar.selectbox(key="admission_year").set_value(2025).run()
    assert not app.exception
    assert app.sidebar.multiselect(key="grades").value == [2]
    assert UserDataStore(home).my_info().admission_year == 2025
    app.sidebar.radio(key="menu").set_value("졸업 요건").run()
    assert not app.exception
    assert app.selectbox(key="grad_year").value == 2025  # 같은 입학년도


def test_result_filter(home: Path) -> None:
    app = run_app()
    start_demo_search(app)
    results = next(d for d in app.dataframe if "순위" in d.value.columns).value
    name = results.iloc[0]["전공 과목"].split(", ")[0]
    app.text_input(key="result_query").set_value(name).run()
    assert not app.exception
    shown = next(d for d in app.dataframe if "순위" in d.value.columns).value
    assert len(shown) >= 1 and all(name in f"{r['전공 과목']} {r['교양·기타']}" for _, r in shown.iterrows())
    detail = by_label(app.selectbox, "자세히 볼 시간표")
    assert [o.split("위")[0] for o in detail.options] == [str(r) for r in shown["순위"]]  # 원래 순위 번호 그대로
    app.text_input(key="result_query").set_value("없는과목zz").run()
    assert any("들어간 시간표가" in i.value for i in app.info)
    assert app.get("download_button")  # 내보내기는 그대로


def test_editor_filters_survive_menu_switch(home: Path) -> None:
    app = run_app()
    start_demo_search(app)
    button(app, "이 시간표 편집하기").click().run()
    sid = "예시-mock"
    app.text_input(key=f"add_query_{sid}").set_value("자료").run()
    app.number_input(key=f"add_max_{sid}").set_value(21.0).run()
    assert not app.exception
    for page in ("비교·공강", "내 시간표"):
        app.sidebar.radio(key="menu").set_value(page).run()
        assert not app.exception, page
    assert app.text_input(key=f"add_query_{sid}").value == "자료"
    assert app.number_input(key=f"add_max_{sid}").value == 21.0
    assert {s.value for s in app.subheader} >= {"넣을 수 있는 과목"}
    assert any(m.label == "담은 과목" for m in app.multiselect)


def test_catalog_table_follows_sidebar(home: Path) -> None:
    sid = semester_with_first(home)
    app = run_app()
    labels = [b.label for b in app.button]
    assert {"반드시 넣기 (0)", "빼기 (0)", "이미 들음 (0)", "지정 해제 (0)"} <= set(labels)
    app.sidebar.multiselect(key=f"dept_{sid}").set_value(["컴퓨터공학과"]).run()
    assert app.multiselect(key=f"cat_depts_{sid}").value == ["컴퓨터공학과"]  # 사이드바 학과를 따라간다
    app.multiselect(key=f"cat_depts_{sid}").set_value([]).run()  # 표에서 직접 바꾸면 그 값을 둔다
    app.sidebar.multiselect(key="grades").set_value([2]).run()
    assert app.multiselect(key=f"cat_depts_{sid}").value == []
    assert app.multiselect(key=f"cat_grades_{sid}").value == [2]
    table = next(d for d in app.dataframe if "지정" in d.value.columns).value
    assert "학년" in table.columns and len(table) == 4


# ---------------------------------------------------------------------------
# Phase 9: 비울 시간, 본문 버튼, 결과 미리보기, 색 테마, 시간·학점 거르기
# ---------------------------------------------------------------------------


def test_blocked_time_and_main_button(home: Path) -> None:
    from timetable.filters import REASON_BLOCKED

    sid = semester_with_first(home)
    app = run_app()
    app.sidebar.multiselect(key=f"dept_{sid}").set_value(["컴퓨터공학과"]).run()
    app.sidebar.slider(key="credits").set_value((3.0, 9.0)).run()
    app.sidebar.text_input(key="blocked_text").set_value("월1-3 아무말").run()
    assert any("비울 시간을 읽지 못했습니다" in w.value for w in app.sidebar.warning)
    app.sidebar.text_input(key="blocked_text").set_value("월1-3").run()
    assert any(c.value == "비움: 월1-3" for c in app.sidebar.caption)
    assert any("비울 시간 월1-3" in m.value.replace("\\", "") for m in app.markdown)  # 본문 단계 안내에 요약
    app.button(key="run_main").click().run()  # 사이드바가 접힌 휴대폰에서도 누를 수 있는 본문 버튼
    assert not app.exception
    filtered = app.session_state["search"]["filtered"]
    assert filtered.removed_counts()[REASON_BLOCKED] == 1  # 자료구조 01반(월1-3)만 빠짐
    assert all(c.key != ("A100", "01") for g in filtered.groups for c in g.sections)


def test_preview_cards_pick_rank(home: Path) -> None:
    app = run_app()
    start_demo_search(app)
    cards = [b for b in app.button if b.label in ("자세히 보기", "보고 있음")]
    assert 1 < len(cards) <= 6 and any(b.label == "보고 있음" and b.disabled for b in cards)
    app.button(key="preview_2").click().run()  # 카드는 세 줄로 놓여 화면 순서와 목록 순서가 다르다
    assert not app.exception
    assert app.session_state["result_rank"] == 2
    assert by_label(app.selectbox, "자세히 볼 시간표").value == 2
    assert any("결과" in c.value and "탐색" in c.value for c in app.caption)  # 한 줄 요약


def test_theme_is_saved(home: Path) -> None:
    import json

    app = run_app()
    app.sidebar.radio(key="theme").set_value("파스텔").run()
    assert not app.exception
    assert json.loads((home / "settings.json").read_text(encoding="utf-8"))["theme"] == "파스텔"
    assert run_app().sidebar.radio(key="theme").value == "파스텔"


def test_table_time_filters(home: Path) -> None:
    sid = semester_with_first(home)
    app = run_app()
    app.multiselect(key=f"cat_days_{sid}").set_value([1]).run()  # 화요일만
    assert not app.exception
    table = next(d for d in app.dataframe if "지정" in d.value.columns).value
    assert list(table["강의시간"]) == ["화1-3"]
    app.multiselect(key=f"cat_days_{sid}").set_value([]).run()
    app.slider(key=f"cat_periods_{sid}").set_value((1, 3)).run()
    app.checkbox(key=f"cat_online_{sid}").uncheck().run()
    table = next(d for d in app.dataframe if "지정" in d.value.columns).value
    assert len(table) == 4  # 모두 1~3교시


# ---------------------------------------------------------------------------
# 최종 보완: 더 오래 찾기
# ---------------------------------------------------------------------------


def test_longer_search_button(home: Path) -> None:
    """시간 제한에 걸린 결과에는 '더 오래 찾기'가 있고, 누르면 더 긴 제한으로 다시 찾는다."""
    from dataclasses import replace

    from timetable import config

    app = run_app()
    start_demo_search(app)
    assert app.session_state["search"]["timeout"] == config.DEFAULT_TIMEOUT_SEC
    assert not any(b.label.startswith("더 오래 찾기") for b in app.button)  # 예시 데이터는 금방 끝남
    search = dict(app.session_state["search"])
    search["result"] = replace(search["result"], timed_out=True)  # 시간 제한에 걸린 결과처럼
    app.session_state["search"] = search
    app.run()
    longer = next(b for b in app.button if b.label.startswith("더 오래 찾기"))
    assert "최대 60초" in longer.label
    longer.click().run()
    assert not app.exception
    assert app.session_state["search"]["timeout"] == config.EXTENDED_TIMEOUT_SEC
    assert not app.session_state["search"]["result"].timed_out


def test_conditions_are_saved_and_reset(home: Path) -> None:
    """학점 범위·공강 요일·비울 시간·가중치·반드시 넣을 과목은 다시 열어도 그대로, '조건 초기화'로 기본값."""
    import json

    from timetable import config

    sid = semester_with_first(home)
    app = run_app()
    app.sidebar.slider(key="credits").set_value((12.0, 15.0)).run()
    app.sidebar.multiselect(key="free_days").set_value([4]).run()
    app.sidebar.text_input(key="blocked_text").set_value("화5-7").run()
    weight = f"w_{config.SCORE_KEYS[0]}"
    app.slider(key=weight).set_value(3.0).run()
    app.multiselect(key=f"req_{sid}").set_value(["A200"]).run()
    assert not app.exception
    saved = json.loads((home / "settings.json").read_text(encoding="utf-8"))["conditions"]
    assert saved["values"]["credits"] == [12.0, 15.0] and saved["semesters"][sid]["req"] == ["A200"]

    again = run_app()  # 새로고침(새 세션)
    assert again.sidebar.slider(key="credits").value == (12.0, 15.0)
    assert again.sidebar.multiselect(key="free_days").value == [4]
    assert again.sidebar.text_input(key="blocked_text").value == "화5-7"
    assert again.slider(key=weight).value == 3.0
    assert again.multiselect(key=f"req_{sid}").value == ["A200"]

    again.button(key="reset_conditions").click().run()
    assert not again.exception
    assert again.sidebar.slider(key="credits").value == (float(config.DEFAULT_MIN_CREDITS), float(config.DEFAULT_MAX_CREDITS))
    assert again.sidebar.text_input(key="blocked_text").value == ""
    assert again.multiselect(key=f"req_{sid}").value == []


def test_tampered_saved_conditions_are_ignored(home: Path) -> None:
    """저장 파일을 고쳐 위젯 범위 밖 값을 넣어도 앱은 멈추지 않고 그 값만 버린다."""
    import json

    from timetable import config

    sid = semester_with_first(home)
    home.mkdir(parents=True, exist_ok=True)
    bad = {"values": {"credits": [30, 10], "top_k": 999, "free_days": [9], "blocked_text": 123, "merge": "아무거나",
                      "max_run": 2.5, f"w_{config.SCORE_KEYS[0]}": True, "timeout": 20},
           "semesters": {sid: {"req": ["A100", 7, "없는과목"]}}}
    (home / "settings.json").write_text(json.dumps({"conditions": bad}, ensure_ascii=False), encoding="utf-8")
    app = run_app()
    assert not app.exception
    assert app.sidebar.slider(key="credits").value == (float(config.DEFAULT_MIN_CREDITS), float(config.DEFAULT_MAX_CREDITS))
    assert app.number_input(key="top_k").value == config.DEFAULT_TOP_K
    assert app.number_input(key="timeout").value == 20  # 맞는 값은 그대로
    assert app.multiselect(key=f"req_{sid}").value == []  # 숫자가 섞인 목록은 통째로 버림


# ---------------------------------------------------------------------------
# 최종 보완: 화면 흐름(그동안 브라우저로만 확인하던 것)
# ---------------------------------------------------------------------------

DEMO = "예시-mock"  # 예시 학기 id


def metric(app: AppTest, label: str) -> str:
    return {m.label: m.value for m in app.metric}[label]


def test_editor_save_open_undo_delete(home: Path) -> None:
    """내 시간표: 저장 → 다른 이름으로 저장 → 모두 비우기 → 되돌리기 → 새 시간표 → 열기 → 삭제."""
    app = run_app()
    start_demo_search(app)
    button(app, "이 시간표 편집하기").click().run()
    total = metric(app, "총 학점")
    button(app, "저장").click().run()
    button(app, "다른 이름으로 저장").click().run()
    assert not app.exception
    saved = planner_file(home)["timetables"]
    assert [t["name"] for t in saved] == ["결과 1위", "결과 1위 (2)"]
    button(app, "모두 비우기").click().run()
    assert metric(app, "총 학점") == "0"
    button(app, "되돌리기").click().run()
    assert metric(app, "총 학점") == total
    button(app, "새 시간표").click().run()
    assert metric(app, "총 학점") == "0"
    app.selectbox(key=f"open_choice_{DEMO}").set_value(saved[1]["id"]).run()
    button(app, "열기").click().run()
    assert metric(app, "총 학점") == total and app.session_state[f"draft_{DEMO}"]["name"] == "결과 1위 (2)"
    app.button(key=f"delete_tt_{DEMO}").click().run()
    assert not app.exception
    assert [t["name"] for t in planner_file(home)["timetables"]] == ["결과 1위"]


def test_basket_precheck_adds_only_valid(home: Path) -> None:
    """담은 과목: 같은 과목 다른 분반·시간 겹침은 알려 주고 문제없는 것만 넣는다(표 체크 대신 담은 목록을 직접 채움)."""
    app = run_app()
    button(app, "예시 데이터").click().run()
    app.sidebar.radio(key="menu").set_value("내 시간표").run()
    app.session_state[f"picks_{DEMO}"] = ["CSE2002|01", "CSE2002|02", "CSE2004|01", "CSE2006|01"]
    app.run()
    warnings = " ".join(w.value for w in app.warning)
    assert "같은 과목의 01반과 겹칩니다" in warnings and "시간이 겹칩니다" in warnings
    add = next(b for b in app.button if b.label.startswith("문제없는 2개만 추가"))
    add.click().run()
    assert not app.exception
    assert metric(app, "총 학점") == "5"  # 자료구조 3 + 오픈소스SW실습 2
    assert app.session_state[f"picks_{DEMO}"] == []


def test_share_code_import_and_compare(home: Path) -> None:
    """비교·공강: 공유 코드를 붙여 넣어 불러오고, 깨진 코드는 알려 준다."""
    from tests.course_factory import MON, block, make_course
    from timetable.mytable import encode_share

    code = encode_share("친구", "2026학년도 2학기", [make_course("A1", name="자료구조", slots=block(MON, 1, 3))])
    app = run_app()
    app.sidebar.radio(key="menu").set_value("비교·공강").run()
    app.text_area[0].set_value("이건코드가아님!!")
    button(app, "불러오기").click().run()
    assert any("공유 코드" in e.value for e in app.error)
    app.text_area[0].set_value(code)
    button(app, "불러오기").click().run()
    assert not app.exception
    assert "공유 · 친구" in app.multiselect(key="compare_choice").value


def test_graduation_year_syncs_to_generator(home: Path) -> None:
    """졸업 요건에서 입학년도를 바꾸면 내 정보와 시간표 만들기의 입학년도·학년도 같이 바뀐다."""
    from timetable.userdata import UserDataStore

    semester_with_first(home)
    UserDataStore(home).set_profile("2023|스마트인프라공학과|단일전공")
    app = run_app()
    app.sidebar.radio(key="menu").set_value("졸업 요건").run()
    app.selectbox(key="grad_year").set_value(2024).run()
    assert not app.exception
    assert UserDataStore(home).my_info().admission_year == 2024
    app.sidebar.radio(key="menu").set_value("시간표 만들기").run()
    assert app.sidebar.selectbox(key="admission_year").value == 2024
