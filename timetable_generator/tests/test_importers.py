"""Phase 5: 파일 형식별 가져오기(엑셀·CSV·Word·한글) 테스트."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest

from tests.doc_builders import GENERAL_ROWS, MAJOR_ROWS, make_docx, make_hwp5_xml, make_hwpx
from timetable import config, importers
from timetable.importers import (
    SPAN,
    UnsupportedFormat,
    clean_title,
    detect_format,
    parse_hwp5_xml,
    read_tables,
)
from timetable.loader import MappingError, _unique_headers, load_course_table, split_code_section
from timetable.models import Category
from timetable.parser import build_courses, format_slots


def by_key(table: pd.DataFrame) -> dict[tuple[str, str], dict]:
    return {(r["code"], r["section"]): r for r in table.to_dict("records")}


# ---------------------------------------------------------------------------
# 형식 판별
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "name", "expected"),
    [
        (make_docx(), "a.docx", importers.FORMAT_DOCX),
        (make_docx(), "wrong.bin", importers.FORMAT_DOCX),  # 이름보다 내용
        (make_hwpx(), "b.hwpx", importers.FORMAT_HWPX),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100 + b"HWP Document File", "c", importers.FORMAT_HWP),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100, "d.xls", importers.FORMAT_XLS),
        ("과목코드,과목명\n".encode(), "e.csv", importers.FORMAT_CSV),
    ],
)
def test_detect_format(data: bytes, name: str, expected: str) -> None:
    assert detect_format(data, name) == expected


def test_unknown_format_message() -> None:
    with pytest.raises(UnsupportedFormat, match="지원하지 않는 파일 형식"):
        detect_format(b"hello", "notes.txt")


def test_hwp_without_reader_explains_how_to_convert(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(importers.shutil, "which", lambda _: None)
    data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64 + b"HWP Document File"
    with pytest.raises(UnsupportedFormat, match=r"\*\.hwpx.*pip install pyhwp"):
        read_tables(io.BytesIO(data), "시간표.hwp")


def test_html_disguised_xls_is_explained() -> None:
    """포털에서 받은 '엑셀'이 실제로는 HTML인 경우."""
    with pytest.raises(UnsupportedFormat, match="xlsx"):
        importers._read_xls(b"<html><table></table></html>")


# ---------------------------------------------------------------------------
# 헤더·제목·코드 규칙
# ---------------------------------------------------------------------------


def test_spanned_header_is_split() -> None:
    assert _unique_headers(["과목명", "강의시간(강의실)", SPAN, "비고", SPAN]) == ["과목명", "강의시간", "강의실", "비고", "비고_2"]
    assert _unique_headers(["학점(이론-실습)", "강의시간"]) == ["학점(이론-실습)", "강의시간"]  # 병합 아니면 그대로


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("□ 스마트인프라공학과 [☏ 041-000-0000]", "스마트인프라공학과"),
        ("□ 교양", "교양"),
        ("■ 컴퓨터공학과(천안)", "컴퓨터공학과"),
        ("2026학년도 강의시간표", "2026학년도 강의시간표"),
    ],
)
def test_clean_title(title: str, expected: str) -> None:
    assert clean_title(title) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("200389702", ("2003897", "02")), ("051300501", ("0513005", "01")), ("2003897", ("2003897", None))],
)
def test_nine_digit_course_number(raw: str, expected: tuple) -> None:
    assert split_code_section(raw) == expected


# ---------------------------------------------------------------------------
# 문서 → 강좌
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("builder", "name"), [(make_docx, "시간표.docx"), (make_hwpx, "시간표.hwpx")])
def test_document_tables_become_courses(builder: Callable[[], bytes], name: str) -> None:
    result = load_course_table(io.BytesIO(builder()), filename=name)
    assert result.format in (importers.FORMAT_DOCX, importers.FORMAT_HWPX)
    assert [t.used for t in result.tables] == [True, True]
    assert result.mapping.column_for("time") == "강의시간" and result.mapping.column_for("room") == "강의실"
    table = by_key(result.table)
    assert len(table) == len(GENERAL_ROWS) + len(MAJOR_ROWS)
    physics = table[("2003897", "02")]
    assert physics["dept"] == "교양" and physics["category"] is Category.GENERAL
    math = table[("2004106", "02")]
    assert math["category_raw"] == "교선"  # 세로 병합된 이수구분이 아래 행에도 채워짐
    infra = table[("2007119", "01")]
    assert infra["dept"] == "스마트인프라공학과"  # '※' 문구가 아니라 '□' 제목을 학과로
    assert infra["raw_time"] == "수5,6,7" and infra["room"] == "(3공302)"
    assert infra["source"] == "표 2"
    courses = {c.key: c for c in build_courses(result.table).courses}
    assert format_slots(courses[("2000153", "01")].slots) == "수1-3 목9"


def test_hwp5_xml_tables() -> None:
    tables = parse_hwp5_xml(make_hwp5_xml())
    assert len(tables) == 1
    assert clean_title(tables[0].title) == "스마트인프라공학과"
    grid = tables[0].grid
    assert grid.iloc[0, 6] == "강의시간(강의실)" and grid.iloc[0, 7] is SPAN
    assert grid.iloc[1].tolist()[:3] == ["전필", "200711901", "스마트인프라공학"]


def test_hwp_path_uses_hwp5proc(monkeypatch: pytest.MonkeyPatch) -> None:
    """pyhwp가 있으면 hwp5proc xml 결과로 표를 읽는다(명령 실행은 흉내)."""
    class Completed:
        returncode = 0
        stdout = make_hwp5_xml().encode()
        stderr = b""

    monkeypatch.setattr(importers.shutil, "which", lambda _: "/usr/bin/hwp5proc")
    monkeypatch.setattr(importers.subprocess, "run", lambda *a, **k: Completed())
    data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64 + b"HWP Document File"
    result = load_course_table(io.BytesIO(data), filename="2026.1 시간표.hwp")
    assert result.format == importers.FORMAT_HWP
    assert set(result.table["dept"]) == {"스마트인프라공학과"}
    assert len(result.table) == len(MAJOR_ROWS)


def test_document_without_course_table() -> None:
    with pytest.raises(MappingError):
        load_course_table(io.BytesIO(_docx_without_tables()), filename="안내.docx")


def _docx_without_tables() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            "<w:p><w:r><w:t>표 없음</w:t></w:r></w:p></w:body></w:document>",
        )
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("encoding", ["utf-8-sig", "cp949"])
def test_csv_in_korean_encodings(encoding: str) -> None:
    text = "과목코드,분반,과목명,학점,이수구분,강의시간\nA100,1,자료구조,3,전필,월1 월2 월3\n"
    result = load_course_table(io.BytesIO(text.encode(encoding)), filename="list.csv")
    assert result.format == importers.FORMAT_CSV
    assert by_key(result.table)[("A100", "01")]["name"] == "자료구조"


def test_xlsx_path_still_works(tmp_path: Path) -> None:
    from timetable.mock_data import generate_sections, write_variant_a

    path = tmp_path / "m.xlsx"
    write_variant_a(generate_sections(config.MOCK_SMALL_SIZE), path)
    result = load_course_table(path)
    assert result.format == importers.FORMAT_XLSX and len(result.table) == config.MOCK_SMALL_SIZE
    assert set(result.table["source"]) == {"개설강좌"}
