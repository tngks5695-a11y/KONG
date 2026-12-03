"""Phase 5: 학기별 보관함 테스트(파일 추가·대체·빼기, 매핑 수정, 교양 편성표 적용)."""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path

import pytest
from openpyxl import Workbook

from tests.course_factory import make_course
from timetable import config
from timetable.catalog import (
    ROLE_AREAS,
    ROLE_COURSES,
    CatalogData,
    SemesterName,
    SemesterStore,
    apply_areas,
    code_key,
    detect_semester,
    ensure_demo_semester,
    inspect_file,
    load_area_table,
    merge_tables,
    semester_from_label,
)
from timetable.loader import TABLE_COLUMNS
from timetable.models import Category
from timetable.parser import format_slots

HEADER = "교과목코드,분반,교과목명,학점,이수구분,강의시간,개설학과\n"
#: 학교 전체 개설강좌(처음 올린 파일).
FIRST = HEADER + (
    "0000125,01,컴퓨터의활용,3,교양선택,수1 수2 수3,교양\n"
    "A100,01,자료구조,3,전공필수,월1 월2 월3,컴퓨터공학과\n"
    "A100,02,자료구조,3,전공필수,화1 화2 화3,컴퓨터공학과\n"
)
#: 정정본: A100-02 시간 변경, B200 신설.
CORRECTION = HEADER + (
    "A100,02,자료구조,3,전공필수,목1 목2 목3,컴퓨터공학과\n"
    "B200,01,운영체제,3,전공선택,금1 금2 금3,컴퓨터공학과\n"
)
#: 강의시간 칸 이름을 자동으로 알아보지 못하는 파일.
ODD = "교과목코드,교과목명,학점,언제\nA100,자료구조,3,월1 월2 월3\n"
SEMESTER = SemesterName("2026-2", "2026학년도 2학기")


def csv_bytes(text: str) -> bytes:
    return text.encode("utf-8-sig")


def area_xlsx(rows: list[tuple]) -> bytes:
    """교양 편성표: 제목 행 + 헤더(교과목코드·교양영역구분). 코드는 엑셀이 숫자로 바꾼 경우도 넣는다."""
    wb = Workbook()
    ws = wb.active
    ws.title = "편성표"
    ws.append(["2026학년도 2학기 교양 교육과정 편성표"])
    ws.append(["교과목코드", "교과목명", "학점", "교양영역구분"])
    for row in rows:
        ws.append(list(row))
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


AREAS = area_xlsx([(125, "컴퓨터의활용", 3, "균형교양(과학기술)"), ("A100", "자료구조", 3, "엉뚱한영역")])


@pytest.fixture()
def store(tmp_path: Path) -> SemesterStore:
    return SemesterStore(tmp_path / "home")


@pytest.fixture()
def sid(store: SemesterStore) -> str:
    return store.ensure(SEMESTER).id


def keys(data: CatalogData) -> set[tuple[str, str]]:
    return {c.key for c in data.courses}


# ---------------------------------------------------------------------------
# 학기 이름
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (("2026학년도 2학기 개설강좌.xlsx",), ("2026-2", "2026학년도 2학기")),
        (("2025년 1학기 시간표.docx",), ("2025-1", "2025학년도 1학기")),
        (("2026.1 학과시간표.hwp",), ("2026-1", "2026학년도 1학기")),
        (("2026_2_list.csv",), ("2026-2", "2026학년도 2학기")),
        (("2026학년도 하계 계절학기.xlsx",), ("2026-여름", "2026학년도 여름 계절학기")),
        (("2026학년도 동계",), ("2026-겨울", "2026학년도 겨울 계절학기")),
        (("시간표.xlsx", "2026학년도 2학기"), ("2026-2", "2026학년도 2학기")),  # 두 번째 글에서 찾음
    ],
)
def test_detect_semester(texts: tuple[str, ...], expected: tuple[str, str]) -> None:
    found = detect_semester(*texts)
    assert found is not None and (found.id, found.label) == expected


@pytest.mark.parametrize("text", ["시간표.xlsx", "2026.12.01 공지.xlsx", "강좌목록 20263.csv", ""])
def test_detect_semester_none(text: str) -> None:
    assert detect_semester(text) is None


def test_semester_from_label() -> None:
    assert semester_from_label("2026학년도 2학기") == SEMESTER
    assert semester_from_label("  졸업 대비   시간표 ") == SemesterName("졸업 대비 시간표", "졸업 대비 시간표")
    assert semester_from_label("a/b:c").id == "a_b_c"  # 폴더 이름에 못 쓰는 글자
    with pytest.raises(ValueError, match="학기 이름"):
        semester_from_label("   ")


@pytest.mark.parametrize(("raw", "expected"), [("0000125", "125"), ("125", "125"), (125, "125"), (" a100 ", "A100")])
def test_code_key(raw: object, expected: str) -> None:
    assert code_key(raw) == expected


# ---------------------------------------------------------------------------
# 파일 살펴보기(올리기 전)
# ---------------------------------------------------------------------------


def test_inspect_course_file() -> None:
    inspection = inspect_file(csv_bytes(FIRST), "2026학년도 2학기 개설강좌.csv")
    assert inspection.ok and inspection.role == ROLE_COURSES
    assert inspection.semester == SEMESTER
    assert len(inspection.result.table) == 3
    assert "강의시간" in inspection.headers


def test_inspect_area_file() -> None:
    inspection = inspect_file(AREAS, "교양편성표.xlsx")
    assert inspection.role == ROLE_AREAS
    assert inspection.areas == {"125": "균형교양(과학기술)", "A100": "엉뚱한영역"}


def test_inspect_unknown_format() -> None:
    inspection = inspect_file(b"hello", "notes.txt")
    assert not inspection.ok and "지원하지 않는" in inspection.error


def test_inspect_then_fix_mapping() -> None:
    """필수 칸을 못 찾으면 고를 수 있는 컬럼을 알려 주고, 고른 매핑으로 다시 읽는다."""
    first = inspect_file(csv_bytes(ODD), "odd.csv")
    assert not first.ok and "강의시간" in first.error
    assert first.headers == ["교과목코드", "교과목명", "학점", "언제"]
    fixed = inspect_file(csv_bytes(ODD), "odd.csv", {"time": "언제"})
    assert fixed.ok and len(fixed.result.table) == 1


def test_area_table_without_columns() -> None:
    from timetable.loader import MappingError

    with pytest.raises(MappingError, match="교양영역구분"):
        load_area_table(csv_bytes(FIRST), "a.csv")


# ---------------------------------------------------------------------------
# 보관함
# ---------------------------------------------------------------------------


def test_semesters(store: SemesterStore) -> None:
    assert store.list() == []
    store.ensure(SemesterName("2026-1", "2026학년도 1학기"))
    store.ensure(SEMESTER)
    assert store.ensure(SemesterName("2026-2", "다른 이름")).label == SEMESTER.label  # 있으면 그대로
    assert [s.id for s in store.list()] == ["2026-2", "2026-1"]  # 최근 학기부터
    with pytest.raises(KeyError):
        store.get("2030-1")
    store.delete("2026-1")
    assert [s.id for s in store.list()] == ["2026-2"]


def test_files_survive_restart(store: SemesterStore, sid: str) -> None:
    """보관함을 새로 열어도(앱 재시작) 올린 파일·매핑이 그대로 있다."""
    store.add_file(sid, "개설강좌.csv", csv_bytes(FIRST), ROLE_COURSES, {"dept": "개설학과"})
    reopened = SemesterStore(store.root)
    semester = reopened.get(sid)
    assert [(f.name, f.role, f.overrides) for f in semester.files] == [("개설강좌.csv", ROLE_COURSES, {"dept": "개설학과"})]
    assert keys(reopened.load(sid)) == keys(store.load(sid))


def test_add_same_name_replaces_and_moves_last(store: SemesterStore, sid: str) -> None:
    store.add_file(sid, "a.csv", csv_bytes(FIRST), ROLE_COURSES)
    store.add_file(sid, "b.csv", csv_bytes(CORRECTION), ROLE_COURSES)
    store.add_file(sid, "a.csv", csv_bytes(CORRECTION), ROLE_COURSES)
    semester = store.get(sid)
    assert [f.name for f in semester.files] == ["b.csv", "a.csv"]
    assert store.read_file(sid, "a.csv") == csv_bytes(CORRECTION)
    assert len(list(store.file_path(sid, "a.csv").parent.iterdir())) == 2


def test_safe_file_names(store: SemesterStore, sid: str) -> None:
    entry = store.add_file(sid, "../../evil.csv", b"x", ROLE_COURSES)
    assert entry.name == "evil.csv"
    assert store.file_path(sid, entry.name).parent == store.base / sid / config.SEMESTER_FILES_DIR
    assert SemesterStore.safe_name("a:b*c?.csv") == "a_b_c_.csv"


def test_safe_file_names_same_on_every_os(store: SemesterStore, sid: str) -> None:
    """Windows 경로(\\, 드라이브)·점뿐인 이름·Windows 장치 이름도 운영체제와 상관없이 같은 보관 이름이 된다."""
    assert SemesterStore.safe_name("..\\..\\evil.csv") == "evil.csv"
    assert SemesterStore.safe_name("C:\\Users\\me\\개설강좌.xlsx") == "개설강좌.xlsx"
    for dots in ("", ".", "..", " .. "):
        assert SemesterStore.safe_name(dots) == config.UPLOAD_FALLBACK_NAME
    assert store.file_path(sid, "..").parent == store.base / sid / config.SEMESTER_FILES_DIR
    assert SemesterStore.safe_name("con.csv") == "_con.csv"
    assert SemesterStore.safe_name("NUL") == "_NUL"
    assert SemesterStore.safe_name("console.csv") == "console.csv"
    entry = store.add_file(sid, "aux.xlsx", b"x", ROLE_COURSES)
    assert entry.name == "_aux.xlsx"
    assert store.read_file(sid, entry.name) == b"x"


def test_later_file_replaces_same_section(store: SemesterStore, sid: str) -> None:
    """정정본을 올리면 같은 과목코드·분반은 새 내용으로, 새 강좌는 추가된다."""
    store.add_file(sid, "개설강좌.csv", csv_bytes(FIRST), ROLE_COURSES)
    store.add_file(sid, "정정.csv", csv_bytes(CORRECTION), ROLE_COURSES)
    data = store.load(sid)
    courses = {c.key: c for c in data.courses}
    assert set(courses) == {("0000125", "01"), ("A100", "01"), ("A100", "02"), ("B200", "01")}
    assert format_slots(courses[("A100", "02")].slots) == "목1-3"
    assert courses[("A100", "02")].source.startswith("정정.csv")
    assert courses[("A100", "01")].source.startswith("개설강좌.csv")
    reports = {r.name: r for r in data.reports}
    assert (reports["개설강좌.csv"].rows, reports["개설강좌.csv"].replaced_earlier) == (3, 0)
    assert (reports["정정.csv"].rows, reports["정정.csv"].replaced_earlier) == (2, 1)


def test_remove_file_restores_previous(store: SemesterStore, sid: str) -> None:
    store.add_file(sid, "개설강좌.csv", csv_bytes(FIRST), ROLE_COURSES)
    store.add_file(sid, "정정.csv", csv_bytes(CORRECTION), ROLE_COURSES)
    store.remove_file(sid, "정정.csv")
    data = store.load(sid)
    assert ("B200", "01") not in keys(data)
    a100 = next(c for c in data.courses if c.key == ("A100", "02"))
    assert format_slots(a100.slots) == "화1-3"
    assert not store.file_path(sid, "정정.csv").exists()


def test_area_file_is_applied(store: SemesterStore, sid: str) -> None:
    store.add_file(sid, "개설강좌.csv", csv_bytes(FIRST), ROLE_COURSES)
    store.add_file(sid, "교양편성표.xlsx", AREAS, ROLE_AREAS)
    data = store.load(sid)
    courses = {c.key: c for c in data.courses}
    assert courses[("0000125", "01")].area == "균형교양(과학기술)"  # 앞의 0이 빠진 코드도 찾는다
    assert courses[("A100", "01")].area == ""  # 전공에는 붙이지 않는다
    area_report = next(r for r in data.reports if r.role == ROLE_AREAS)
    assert area_report.rows == 2 and not area_report.error


def test_saved_mapping_is_used(store: SemesterStore, sid: str) -> None:
    store.add_file(sid, "odd.csv", csv_bytes(ODD), ROLE_COURSES)
    report = store.load(sid).reports[0]
    assert "강의시간" in report.error
    store.set_overrides(sid, "odd.csv", {"time": "언제"})
    data = store.load(sid)
    assert not data.reports[0].error
    assert [format_slots(c.slots) for c in data.courses] == ["월1-3"]


def test_broken_file_is_reported_not_fatal(store: SemesterStore, sid: str) -> None:
    store.add_file(sid, "개설강좌.csv", csv_bytes(FIRST), ROLE_COURSES)
    store.add_file(sid, "깨진.csv", csv_bytes("가,나\n1,2\n"), ROLE_COURSES)
    store.add_file(sid, "깨진편성표.csv", csv_bytes("가,나\n1,2\n"), ROLE_AREAS)
    data = store.load(sid)
    assert len(data.courses) == 3
    errors = {r.name: r.error for r in data.reports}
    assert errors["깨진.csv"] and errors["깨진편성표.csv"] and not errors["개설강좌.csv"]
    assert list(data.issues_frame().columns) == ["file", "source", "row", "level", "field", "value", "message"]


def test_empty_semester_loads(store: SemesterStore, sid: str) -> None:
    data = store.load(sid)
    assert data.courses == [] and data.table.empty


def test_merge_tables_empty() -> None:
    table, replaced = merge_tables([])
    assert table.empty and list(table.columns) == list(TABLE_COLUMNS) and replaced == {}


def test_apply_areas_only_general() -> None:
    general = make_course("0000125", category=Category.GENERAL)
    major = make_course("0000126", category=Category.MAJOR)
    tagged = replace(make_course("0000127", category=Category.GENERAL), area="옛 영역")
    result = apply_areas([general, major, tagged], {"125": "핵심교양", "126": "엉뚱"})
    assert [c.area for c in result] == ["핵심교양", "", ""]
    assert result[1] is major  # 바뀌지 않은 강좌는 그대로


def test_demo_semester(store: SemesterStore, tmp_path: Path) -> None:
    from timetable.mock_data import generate_sections, write_variant_a

    mock = tmp_path / config.MOCK_SMALL_FILENAME
    write_variant_a(generate_sections(config.MOCK_SMALL_SIZE), mock)
    first = ensure_demo_semester(store, mock)
    second = ensure_demo_semester(store, mock)  # 두 번 불러도 파일은 하나
    assert first.id == second.id and len(second.files) == 1
    assert len(store.load(first.id).table) == config.MOCK_SMALL_SIZE
