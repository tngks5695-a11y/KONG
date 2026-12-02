"""Phase 5: Streamlit 화면 연기 테스트(브라우저 없이 AppTest로 실행).

보관함 위치(TIMETABLE_HOME)를 임시 폴더로 바꿔 실제 사용자 데이터에 닿지 않는다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from timetable.catalog import ROLE_COURSES, SemesterName, SemesterStore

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


def run_app() -> "testing.AppTest":
    app = testing.AppTest.from_file(str(APP), default_timeout=TIMEOUT_SEC)
    app.run()
    assert not app.exception, app.exception
    return app


def button(app, label: str):
    return next(b for b in app.button if b.label.startswith(label))


def captions(app) -> str:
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


def by_label(elements, label: str):
    return next(e for e in elements if e.label == label)


def start_demo_search(app) -> None:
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
