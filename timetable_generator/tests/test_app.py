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
