"""Phase 1: 엑셀 로드·헤더 탐지·컬럼 매핑·값 정규화 테스트."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Sequence

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook

from timetable import config
from timetable.loader import (
    LEVEL_ERROR,
    LEVEL_INFO,
    LEVEL_WARNING,
    METHOD_BASE,
    METHOD_EXACT,
    METHOD_MISSING,
    METHOD_OVERRIDE,
    METHOD_PARTIAL,
    MappingError,
    analyze_structure,
    auto_map_columns,
    is_online_delivery,
    load_course_table,
    parse_flag,
    normalize_category,
    normalize_header,
    normalize_section,
    parse_credits,
    parse_grade,
    split_code_section,
    time_shape,
)
from tests.g1_fixture import G1_ROWS
from timetable.mock_data import MockSection, generate_sections, write_variant_a, write_variant_b
from timetable.models import Category

#: mock 파일 경로와 그 파일을 만든 정답 분반(모듈 범위 fixture가 돌려준다).
MockFile = tuple[Path, list[MockSection]]

BASIC_HEADER = ["과목코드", "분반", "과목명", "학점", "이수구분", "강의시간"]


def write_xlsx(path: Path, rows: Sequence[Sequence[Any]], sheet: str = "Sheet1") -> Path:
    """행 리스트를 그대로 엑셀로 쓴다(None = 빈 셀)."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for row in rows:
        ws.append(list(row))
    wb.save(path)
    return path


@pytest.fixture(scope="module")
def small_mock(tmp_path_factory: pytest.TempPathFactory) -> MockFile:
    """소형(A형) mock 파일과 정답."""
    sections = generate_sections(config.MOCK_SMALL_SIZE)
    path = tmp_path_factory.mktemp("mock") / "small.xlsx"
    write_variant_a(sections, path)
    return path, sections


@pytest.fixture(scope="module")
def large_mock(tmp_path_factory: pytest.TempPathFactory) -> MockFile:
    """대형(B형) mock 파일과 정답."""
    sections = generate_sections(config.MOCK_LARGE_SIZE)
    path = tmp_path_factory.mktemp("mock") / "large.xlsx"
    write_variant_b(sections, path)
    return path, sections


# ---------------------------------------------------------------------------
# 헤더 정규화 / 매핑
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (" 교과목 명 ", "교과목명"),
        ("학점（이론－실습）", "학점(이론-실습)"),  # 전각 → 반각
        ("Course Code", "coursecode"),
        ("*강의시간", "강의시간"),
        ("강의\n시간", "강의시간"),
        (None, ""),
    ],
)
def test_normalize_header(raw: Any, expected: str) -> None:
    assert normalize_header(raw) == expected


def test_auto_map_exact_synonyms() -> None:
    headers = ["학수번호", "분반", "교과목명", "학점", "이수구분", "개설학과", "대상학년",
               "담당교수", "강의시간", "강의실", "수업방식", "원격 강의", "개설 캠퍼스", "주야 구분",
               "교육과정구분", "수강참고사항"]
    assert len(headers) == len(config.STANDARD_FIELDS)
    matches = auto_map_columns(headers)
    assert {f: m.column for f, m in matches.items()} == dict(zip(config.STANDARD_FIELDS, headers))
    assert all(m.method == METHOD_EXACT for m in matches.values())


def test_auto_map_base_and_partial() -> None:
    matches = auto_map_columns(["학수번호-분반", "강좌명", "학점(이론-실습)", "요일/시간"])
    assert matches["code"].column == "학수번호-분반"
    assert matches["code"].method == METHOD_PARTIAL
    assert matches["credits"].method == METHOD_BASE
    assert matches["section"].method == METHOD_MISSING


def test_exact_beats_base_for_same_field() -> None:
    matches = auto_map_columns(["교과목명(영문)", "교과목명", "학점"])
    assert matches["name"].column == "교과목명"


def test_one_column_used_once() -> None:
    # "강의시간/강의실"은 강의시간으로만 쓰이고 강의실은 비어야 한다.
    matches = auto_map_columns(["과목코드", "과목명", "학점", "강의시간/강의실"])
    assert matches["time"].column == "강의시간/강의실"
    assert matches["room"].column is None


def test_short_synonym_not_partial() -> None:
    # "구분"(2자)은 부분일치 금지 → "학년구분"이 이수구분으로 잡히면 안 된다.
    matches = auto_map_columns(["과목코드", "학년구분"])
    assert matches["category"].column is None


def test_override_wins_and_can_clear() -> None:
    headers = ["코드", "과목명", "학점", "시간정보", "강의실"]
    matches = auto_map_columns(headers, overrides={"code": "코드", "time": "시간정보", "room": None})
    assert matches["code"].column == "코드" and matches["code"].method == METHOD_OVERRIDE
    assert matches["time"].column == "시간정보"
    assert matches["room"].column is None


def test_override_unknown_column_or_field() -> None:
    with pytest.raises(MappingError, match="헤더에 없습니다"):
        auto_map_columns(["과목코드"], overrides={"code": "없는컬럼"})
    with pytest.raises(MappingError, match="알 수 없는 표준 필드"):
        auto_map_columns(["과목코드"], overrides={"nope": "과목코드"})


# ---------------------------------------------------------------------------
# 값 정규화
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("3", 3.0), ("3-3-0", 3.0), ("2.5", 2.5), ("3(3)", 3.0), ("3학점", 3.0), ("0", 0.0),
     ("", None), ("학점없음", None)],
)
def test_parse_credits(raw: str, expected: float | None) -> None:
    assert parse_credits(raw) == expected


@pytest.mark.parametrize(
    ("raw", "category", "known"),
    [
        # 실제 포털(G1)에 나오는 이수구분 11종
        ("전공선택", Category.MAJOR, True), ("전공필수", Category.MAJOR, True),
        ("전공기초", Category.MAJOR, True), ("연계전공", Category.MAJOR, True),
        ("복수전공선택", Category.MAJOR, True), ("교양선택", Category.GENERAL, True),
        ("교양필수", Category.GENERAL, True), ("일반선택", Category.OTHER, True),
        ("일반교육학", Category.OTHER, True), ("교직과목", Category.OTHER, True),
        ("교육실습", Category.OTHER, True),  # "교" 접두 규칙으로 교양이 되면 안 된다
        ("교과교육론", Category.OTHER, False),  # 모르는 "교…" 표기는 경고와 함께 OTHER
        # 다른 학교 약어
        ("전필", Category.MAJOR, True), ("전선", Category.MAJOR, True),
        ("전공 필수", Category.MAJOR, True), ("전기", Category.MAJOR, True),
        ("전공탐색", Category.MAJOR, True), ("전탐", Category.MAJOR, True),
        ("교필", Category.GENERAL, True), ("교양선택", Category.GENERAL, True),
        ("기교", Category.GENERAL, True), ("핵심교양", Category.GENERAL, True),
        ("교양(인문)", Category.GENERAL, True),
        ("일선", Category.OTHER, True), ("교직", Category.OTHER, True),
        ("", Category.OTHER, False), ("군사학", Category.OTHER, False),
    ],
)
def test_normalize_category(raw: str, category: Category, known: bool) -> None:
    assert normalize_category(raw) == (category, known)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2", {2}), ("2학년", {2}), ("1,2", {1, 2}), ("1~3", {1, 2, 3}), ("3-4", {3, 4}),
        ("1·2학년", {1, 2}), ("1,2학년", {1, 2}),
        ("전체", set()), ("전학년", set()), ("", set()), ("0", set()),
        ("7", None), ("3~1", None), ("상위", None),
    ],
)
def test_parse_grade(raw: str, expected: set[int] | None) -> None:
    result = parse_grade(raw)
    assert (None if result is None else set(result)) == expected


@pytest.mark.parametrize(("raw", "expected"), [("1", "01"), ("02", "02"), ("10", "10"), ("a", "A")])
def test_normalize_section(raw: str, expected: str) -> None:
    assert normalize_section(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("CSE2010-01", ("CSE2010", "01")), ("CSE2010_3", ("CSE2010", "03")),
     ("CSE2010", ("CSE2010", None)), ("GED-101", ("GED-101", None))],
)
def test_split_code_section(raw: str, expected: tuple[str, str | None]) -> None:
    assert split_code_section(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("원격", True), ("온라인(비대면)", True), ("Online", True), ("대면", False),
     ("혼합(원격+대면)", False), ("", False)],
)
def test_is_online_delivery(raw: str, expected: bool) -> None:
    assert is_online_delivery(raw) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Y", True), ("y", True), (" Y ", True), ("○", True), ("O", True), ("예", True), ("1", True),
     ("N", False), ("", False), ("X", False), ("아니오", False)],
)
def test_parse_flag(raw: str, expected: bool) -> None:
    assert parse_flag(raw) is expected


def test_time_shape() -> None:
    assert time_shape("월1,2(공학관301) 수3") == "D9,9(가9) D9"
    assert time_shape("월요일 오전") == "가 가"


# ---------------------------------------------------------------------------
# mock 파일 전체 로드
# ---------------------------------------------------------------------------


def _index(table: pd.DataFrame) -> dict[tuple[str, str], dict]:
    return {(r["code"], r["section"]): r for r in table.to_dict("records")}


def test_small_mock_structure(small_mock: MockFile) -> None:
    path, sections = small_mock
    result = load_course_table(path)
    assert result.mapping.header_row == 4  # 제목 2행 + 빈 행 아래
    assert result.mapping.missing_required == []
    mapped = {f: m for f, m in result.mapping.matches.items() if m.is_mapped}
    assert all(m.method == METHOD_EXACT for m in mapped.values())
    assert set(result.mapping.missing_optional) == {"online_flag", "campus", "day_night", "curriculum"}
    assert result.mapping.column_for("notes") == "비고"
    assert result.mapping.unmapped_columns == ["No"]
    assert len(result.table) == len(sections) == config.MOCK_SMALL_SIZE
    assert not [i for i in result.issues if i.level == LEVEL_ERROR]


def test_small_mock_values_match_truth(small_mock: MockFile) -> None:
    path, sections = small_mock
    rows = _index(load_course_table(path).table)
    for s in sections:
        row = rows[(s.code, s.section)]
        expected_time = s.time_text
        if s.continuation_text:
            expected_time += config.MULTI_ROW_TIME_JOINER + s.continuation_text
        assert row["raw_time"] == expected_time
        assert row["name"] == s.name
        assert row["credits"] == s.credits
        assert row["category_raw"] == s.category_raw
        assert row["dept"] == s.dept
        assert row["professor"] == s.professor
        assert row["online_by_delivery"] is (s.delivery == "원격")


def test_small_mock_continuation_rows(small_mock: MockFile) -> None:
    path, sections = small_mock
    result = load_course_table(path)
    merged = result.table[result.table["merged_rows"].map(len) > 0]
    assert len(merged) == sum(1 for s in sections if s.continuation_text) > 0
    for row in merged.to_dict("records"):
        assert row["merged_rows"] == (row["row"] + 1,)
    assert sum(1 for i in result.issues if i.level == LEVEL_INFO and "이어지는 행" in i.message) == len(merged)


def test_small_mock_row_numbers_point_to_excel(small_mock: MockFile) -> None:
    path, _ = small_mock
    result = load_course_table(path)
    ws = load_workbook(path).active
    code_col = result.mapping.columns.index("학수번호") + 1
    for row in result.table.to_dict("records"):
        assert ws.cell(row=row["row"], column=code_col).value == row["code"]


def test_large_mock_structure(large_mock: MockFile) -> None:
    path, sections = large_mock
    result = load_course_table(path)
    m = result.mapping
    assert m.header_row == 1
    assert m.column_for("section") is None  # 코드-분반 결합 셀에서 분리
    assert m.unmapped_columns == ["정원"]
    assert len(result.table) == len(sections) == config.MOCK_LARGE_SIZE
    assert any(i.message == "반복 헤더 행 제거" for i in result.issues)
    assert not [i for i in result.issues if i.level in (LEVEL_ERROR, LEVEL_WARNING)]


def test_large_mock_values_match_truth(large_mock: MockFile) -> None:
    path, sections = large_mock
    rows = _index(load_course_table(path).table)
    for s in sections:
        row = rows[(s.code, s.section)]  # "CSE2010-01" → ("CSE2010", "01")
        assert row["credits"] == s.credits  # "3-3-0" → 3.0
        assert row["raw_time"] == s.time_text
        expected_grade = parse_grade(s.grade_raw)
        assert row["grade"] == expected_grade
    categories = {r["category_raw"]: r["category"] for r in rows.values()}
    assert categories["전공필수"] is Category.MAJOR
    assert categories["교양선택"] is Category.GENERAL
    assert categories["일반선택"] is Category.OTHER


def test_file_like_source(small_mock: MockFile) -> None:
    path, _ = small_mock
    buffer = io.BytesIO(path.read_bytes())
    assert len(load_course_table(buffer).table) == config.MOCK_SMALL_SIZE
    # 같은 버퍼를 다시 읽어도 된다(Streamlit 재실행 대비 seek(0)).
    assert len(load_course_table(buffer).table) == config.MOCK_SMALL_SIZE


def test_analyze_structure_report(small_mock: MockFile) -> None:
    path, _ = small_mock
    report = analyze_structure(path)
    text = report.to_text()
    assert "헤더 행: 4행" in text
    assert report.fill_rates["비고"] == 0.0
    assert report.time_shapes  # 강의시간 형태 집계가 있어야 함


# ---------------------------------------------------------------------------
# 오류·경계 케이스
# ---------------------------------------------------------------------------


def test_missing_required_field_raises(tmp_path: Path) -> None:
    path = write_xlsx(tmp_path / "x.xlsx", [["과목코드", "과목명", "학점", "강의실"], ["A1", "가", 3, "101"]])
    with pytest.raises(MappingError, match="강의시간"):
        load_course_table(path)


def test_no_header_raises(tmp_path: Path) -> None:
    path = write_xlsx(tmp_path / "x.xlsx", [["foo", "bar", "baz"], [1, 2, 3]])
    with pytest.raises(MappingError, match="헤더 행을 찾지 못했습니다"):
        load_course_table(path)


def test_override_rescues_unknown_header(tmp_path: Path) -> None:
    path = write_xlsx(tmp_path / "x.xlsx", [["과목코드", "과목명", "학점", "언제"], ["A1", "가", 3, "월1"]])
    result = load_course_table(path, overrides={"time": "언제"})
    assert result.table.loc[0, "raw_time"] == "월1"


def test_problem_rows_are_reported_not_lost(tmp_path: Path) -> None:
    rows = [
        BASIC_HEADER,
        [None, None, None, None, None, "월1"],        # 2: 앞 강좌 없는 이어지는 행
        ["A100", 1, "자료구조", 3, "전필", "월1,2"],   # 3: 정상
        ["A100", 1, "자료구조", 3, "전필", "수3"],     # 4: 같은 키 → 병합
        ["A100", 1, "다른과목", 3, "전필", "금1"],     # 5: 같은 키, 다른 과목명 → 제외
        [None, 2, "코드없음", 3, "전선", "화1"],       # 6: 코드 없음 → 제외
        ["B200", 1, "학점이상", "삼", "전선", "화1"],  # 7: 학점 해석 실패 → 제외
        ["C300", None, "분반없음", 2, "이상한구분", "목1"],  # 8: 분반 자동 부여 + 구분 경고
        [None] * 6,                                    # 9: 빈 행 → 무시
        ["D400", "01", "학년이상", 3, "교선", "금2"],  # 10: 정상
    ]
    path = write_xlsx(tmp_path / "x.xlsx", rows)
    result = load_course_table(path)
    table = _index(result.table)
    assert set(table) == {("A100", "01"), ("C300", "01"), ("D400", "01")}
    assert table[("A100", "01")]["raw_time"] == f"월1,2{config.MULTI_ROW_TIME_JOINER}수3"
    assert table[("A100", "01")]["merged_rows"] == (4,)
    errors = {i.row: i for i in result.issues if i.level == LEVEL_ERROR}
    assert set(errors) == {2, 5, 6, 7}
    assert errors[7].value == "삼"
    warnings = {(i.row, i.field) for i in result.issues if i.level == LEVEL_WARNING}
    assert warnings == {(8, "category"), (8, "section")}
    assert table[("C300", "01")]["category"] is Category.OTHER


def test_auto_section_skips_existing_numbers(tmp_path: Path) -> None:
    rows = [BASIC_HEADER, ["A1", "01", "가", 3, "전필", "월1"], ["A1", None, "가", 3, "전필", "화1"]]
    result = load_course_table(write_xlsx(tmp_path / "x.xlsx", rows))
    assert sorted(result.table["section"]) == ["01", "02"]


def test_best_sheet_is_chosen(tmp_path: Path) -> None:
    wb = Workbook()
    wb.active.title = "안내"
    wb.active.append(["이 파일은 개설강좌 목록입니다"])
    data = wb.create_sheet("목록")
    data.append(BASIC_HEADER)
    data.append(["A1", 1, "가", 3, "전필", "월1"])
    path = tmp_path / "x.xlsx"
    wb.save(path)
    result = load_course_table(path)
    assert result.mapping.sheet_name == "목록"
    assert result.sheet_names == ["안내", "목록"]
    with pytest.raises(MappingError, match="시트"):
        load_course_table(path, sheet="없는시트")


# ---------------------------------------------------------------------------
# 실제 포털(G1) 구조
# ---------------------------------------------------------------------------


def test_g1_like_mapping(g1_like_xlsx: Path) -> None:
    result = load_course_table(g1_like_xlsx)
    m = result.mapping
    assert m.sheet_name == "G1" and m.header_row == 1
    expected = {
        "code": "교과목코드", "section": "반", "name": "교과목명", "credits": "학점",
        "category": "이수구분", "dept": "개설학과", "grade": "학년", "professor": "교수명",
        "time": "요일/교시", "room": "강의실", "delivery": None, "online_flag": "원격 강의",
        "campus": "개설 캠퍼스", "day_night": "주야 구분", "curriculum": "교육과정구분",
        "notes": "수강참고사항",
    }
    assert m.as_dict() == expected
    # '주관학과'(동의어 후순위)는 '개설학과'에 밀려 매핑되지 않고 extra로 남는다.
    assert "주관학과" in m.unmapped_columns


def test_g1_like_rows(g1_like_xlsx: Path) -> None:
    result = load_course_table(g1_like_xlsx)
    table = _index(result.table)
    # 2단 헤더의 아래 행('제한', '신청')은 오류가 아니라 정보로 기록하고 건너뛴다.
    assert not [i for i in result.issues if i.level in (LEVEL_ERROR, LEVEL_WARNING)]
    sub = [i for i in result.issues if i.row == 2]
    assert len(sub) == 1 and sub[0].level == LEVEL_INFO and sub[0].value == "제한 신청"
    # 공동 강의 두 행 → 강좌 1개, 시간은 한 번만, 교수는 합친다.
    assert len(table) == len(G1_ROWS) - 1
    team = table[("0133139", "01")]
    assert team["raw_time"] == "화7 화8 화9"
    assert team["professor"] == f"다교수{config.MULTI_ROW_PROFESSOR_JOINER}라교수"
    assert team["merged_rows"] == (6,)
    # 새 필드
    remote = table[("2000001", "01")]
    assert remote["online_flag"] is True and remote["campus"] == "공통"
    night = table[("0451001", "01")]
    assert night["day_night"] == "야간" and night["campus"] == "예산" and night["grade"] == {3}
    assert table[("0617999", "01")]["notes"] == "현장실습 참여 학생만 신청"
    assert table[("0000125", "01")]["curriculum"] == "균형교양선택"
    assert table[("0000125", "01")]["grade"] == frozenset()  # 학년 "0" = 전체
    assert table[("0300001", "01")]["grade"] == {5}
    # 매핑 안 된 컬럼은 extra에 보존(빈 값 제외)
    extra = table[("0000125", "01")]["extra"]
    assert extra["혼합형 수업"] == "Y" and extra["이론"] == "3" and "블록구분" not in extra
    categories = {k: r["category"] for k, r in table.items()}
    assert categories[("0900001", "01")] is Category.OTHER  # 일반교육학
    assert categories[("0900002", "01")] is Category.OTHER  # 교육실습
