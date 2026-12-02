"""업로드 파일 → 원시 표(문자열 격자) 목록.

학기마다 개설강좌 파일 형식이 달라도 같은 방식으로 읽을 수 있게, 파일 형식별로 표를 꺼내
``RawTable``(행·열 격자)로 맞춘다. 그다음 처리(헤더 탐지, 컬럼 매핑, 값 정규화)는 loader가 한다.

| 형식 | 읽는 방법 | 추가 설치 |
|---|---|---|
| .xlsx/.xlsm | 시트마다 하나의 표 | 없음(openpyxl) |
| .xls | 시트마다 하나의 표 | xlrd (없으면 xlsx로 저장 안내) |
| .csv | 표 하나(UTF-8 → CP949 → EUC-KR 순서로 시도) | 없음 |
| .docx(Word) | 문서 안의 모든 표 + 각 표 바로 앞 문단(제목) | 없음(zip + XML) |
| .hwpx(한글) | 문서 안의 모든 표 + 각 표 바로 앞 문단(제목) | 없음(zip + XML) |
| .hwp(한글 바이너리) | pyhwp의 ``hwp5proc xml`` 결과에서 표 추출 | 선택: ``pip install pyhwp six`` |

병합 셀: 가로로 합쳐진 칸은 ``SPAN``(빈 칸으로 취급, 헤더에서는 "강의시간(강의실)"을 "강의시간"과
"강의실"로 나누는 데 씀), 세로로 합쳐진 칸은 위 칸 값을 복사한다.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Iterator

import pandas as pd

from timetable import config

Source = str | Path | IO[bytes]


class _Span:
    """가로 병합의 이어지는 칸 표시. 문자열로는 빈 칸."""

    def __str__(self) -> str:
        return ""

    def __repr__(self) -> str:
        return "SPAN"


SPAN = _Span()

FORMAT_XLSX = "xlsx"
FORMAT_XLS = "xls"
FORMAT_CSV = "csv"
FORMAT_DOCX = "docx"
FORMAT_HWPX = "hwpx"
FORMAT_HWP = "hwp"
SPREADSHEET_FORMATS = (FORMAT_XLSX, FORMAT_XLS, FORMAT_CSV)
DOCUMENT_FORMATS = (FORMAT_DOCX, FORMAT_HWPX, FORMAT_HWP)

_EXTENSIONS = {
    ".xlsx": FORMAT_XLSX, ".xlsm": FORMAT_XLSX, ".xls": FORMAT_XLS, ".csv": FORMAT_CSV,
    ".docx": FORMAT_DOCX, ".hwpx": FORMAT_HWPX, ".hwp": FORMAT_HWP,
}
#: 업로드 화면에서 받을 확장자.
SUPPORTED_EXTENSIONS: tuple[str, ...] = tuple(ext.lstrip(".") for ext in _EXTENSIONS)

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_HWP_SIGNATURE = b"HWP Document File"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
_HWPX_SECTION = re.compile(r"^Contents/section(\d+)\.xml$")
_TITLE_BULLETS = re.compile(r"^[\s□■○●◆◇▶▷►•∙·\-–※◎]+")
#: 이런 기호로 시작하는 문단을 표 제목(학과명 후보)으로 우선 쓴다. "※ …" 같은 참고 문구는 제외.
_HEADING_START = re.compile(r"^\s*[□■○●◆◇▶▷►◎]")
_TITLE_BRACKETS = re.compile(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】")


class UnsupportedFormat(ValueError):
    """읽을 수 없는 파일 형식(사용자에게 그대로 보여 줄 안내 문구를 담는다)."""


@dataclass
class RawTable:
    """파일에서 꺼낸 표 하나."""

    name: str  # 시트명 또는 "표 3"
    title: str  # 표 바로 앞 문단(문서의 경우). 예: "□ 스마트인프라공학과 [☏ 041-000-0000]"
    grid: pd.DataFrame  # 헤더 없는 원형(dtype=object), 행 인덱스 0부터


# ---------------------------------------------------------------------------
# 형식 판별
# ---------------------------------------------------------------------------


def read_bytes(source: Source) -> bytes:
    """경로 또는 파일 객체의 바이트."""
    if isinstance(source, (str, Path)):
        return Path(source).read_bytes()
    if hasattr(source, "seek"):
        source.seek(0)
    data = source.read()
    return data if isinstance(data, bytes) else bytes(data)


def detect_format(data: bytes, filename: str | None = None) -> str:
    """파일 내용(우선)과 이름으로 형식을 판별한다.

    Raises:
        UnsupportedFormat: 지원하지 않는 형식.
    """
    if data[:4] == b"PK\x03\x04":
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except zipfile.BadZipFile:
            names = set()
        if "word/document.xml" in names:
            return FORMAT_DOCX
        if any(_HWPX_SECTION.match(n) for n in names):
            return FORMAT_HWPX
        if "xl/workbook.xml" in names:
            return FORMAT_XLSX
    if data[:8] == _OLE_MAGIC:
        # 같은 OLE 컨테이너: 한글 문서는 FileHeader에 "HWP Document File" 서명이 있다.
        if Path(filename or "").suffix.lower() == ".hwp" or _HWP_SIGNATURE in data:
            return FORMAT_HWP
        return FORMAT_XLS
    suffix = Path(filename or "").suffix.lower()
    if suffix in _EXTENSIONS:
        return _EXTENSIONS[suffix]
    raise UnsupportedFormat(
        f"지원하지 않는 파일 형식입니다: {filename or '(이름 없음)'}. "
        f"{', '.join(SUPPORTED_EXTENSIONS)} 파일을 올려 주세요."
    )


def read_tables(source: Source, filename: str | None = None) -> tuple[str, list[RawTable]]:
    """파일의 모든 표를 읽는다. 반환: (형식, 표 목록).

    Raises:
        UnsupportedFormat: 형식을 읽을 수 없을 때(안내 문구 포함).
    """
    if filename is None and isinstance(source, (str, Path)):
        filename = Path(source).name
    data = read_bytes(source)
    kind = detect_format(data, filename)
    readers = {
        FORMAT_XLSX: _read_excel,
        FORMAT_XLS: _read_xls,
        FORMAT_CSV: _read_csv,
        FORMAT_DOCX: _read_docx,
        FORMAT_HWPX: _read_hwpx,
        FORMAT_HWP: _read_hwp,
    }
    return kind, readers[kind](data)


def clean_title(title: str) -> str:
    """표 제목을 학과명 후보로: 앞의 기호와 괄호·대괄호 내용을 지운다.

    예: "□ 스마트인프라공학과 [☏ 041-000-0000]" → "스마트인프라공학과".
    """
    text = _TITLE_BRACKETS.sub(" ", title)
    text = _TITLE_BULLETS.sub("", text)
    return " ".join(text.split())


# ---------------------------------------------------------------------------
# 스프레드시트
# ---------------------------------------------------------------------------


def _read_excel(data: bytes) -> list[RawTable]:
    sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=object, engine="openpyxl")
    return [RawTable(name, "", frame) for name, frame in sheets.items()]


def _read_xls(data: bytes) -> list[RawTable]:
    if data.lstrip()[:1] == b"<":
        raise UnsupportedFormat(
            "이 .xls 파일은 실제로는 웹 페이지(HTML) 형식입니다. 엑셀에서 열어 '다른 이름으로 저장 → "
            "Excel 통합 문서(.xlsx)'로 저장한 뒤 올려 주세요."
        )
    try:
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=object, engine="xlrd")
    except ImportError as error:
        raise UnsupportedFormat(
            "예전 엑셀(.xls) 파일은 xlrd가 있어야 읽을 수 있습니다. 엑셀에서 .xlsx로 저장해 올리거나 "
            "'pip install xlrd'를 실행해 주세요."
        ) from error
    return [RawTable(name, "", frame) for name, frame in sheets.items()]


def _read_csv(data: bytes) -> list[RawTable]:
    for encoding in config.CSV_ENCODINGS:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        frame = pd.read_csv(io.StringIO(text), header=None, dtype=object, keep_default_na=False)
        return [RawTable("CSV", "", frame)]
    raise UnsupportedFormat(f"CSV 글자 인코딩을 알 수 없습니다(시도: {', '.join(config.CSV_ENCODINGS)}).")


# ---------------------------------------------------------------------------
# 문서 공통: 행 목록 → 격자
# ---------------------------------------------------------------------------


def _grid_from_cells(cells: list[tuple[int, int, int, int, str]], rows: int, cols: int) -> pd.DataFrame:
    """(행, 열, 행 병합, 열 병합, 글자) 목록 → 격자. 세로 병합은 복사, 가로 병합은 SPAN."""
    grid: list[list[object]] = [["" for _ in range(cols)] for _ in range(rows)]
    for row, col, row_span, col_span, text in cells:
        for r in range(row, min(rows, row + max(1, row_span))):
            if col < cols:
                grid[r][col] = text
            for c in range(col + 1, min(cols, col + max(1, col_span))):
                grid[r][c] = SPAN
    return pd.DataFrame(grid, dtype=object)


def _tables_with_titles(items: Iterator[tuple[str, object]]) -> list[RawTable]:
    """('p', 문단 글자) / ('t', 격자) 순서열 → 제목이 붙은 RawTable 목록.

    제목은 표 앞의 마지막 '□ …' 같은 머리 문단을 우선하고, 없으면 마지막 문단을 쓴다.
    """
    tables: list[RawTable] = []
    heading = last = ""
    for kind, value in items:
        if kind == "p":
            text = str(value or "").strip()
            if text:
                last = text
                if _HEADING_START.match(text):
                    heading = text
        elif isinstance(value, pd.DataFrame) and not value.empty:
            tables.append(RawTable(f"표 {len(tables) + 1}", heading or last, value))
    return tables


# ---------------------------------------------------------------------------
# Word(.docx)
# ---------------------------------------------------------------------------


def _docx_text(element: ET.Element) -> str:
    parts = []
    for paragraph in element.iter(f"{_W}p"):
        text = "".join(t.text or "" for t in paragraph.iter(f"{_W}t"))
        if text.strip():
            parts.append(text.strip())
    return " ".join(parts)


def _docx_table(table: ET.Element) -> pd.DataFrame:
    cells: list[tuple[int, int, int, int, str]] = []
    above: dict[int, str] = {}  # 세로 병합 이어지는 칸을 채울 위 칸 값
    width = 0
    rows = table.findall(f"{_W}tr")
    for r, tr in enumerate(rows):
        col = 0
        before = tr.find(f"{_W}trPr/{_W}gridBefore")
        if before is not None:
            col += int(before.get(f"{_W}val", "0"))
        for tc in tr.findall(f"{_W}tc"):
            props = tc.find(f"{_W}tcPr")
            span = 1
            continued = False
            if props is not None:
                grid_span = props.find(f"{_W}gridSpan")
                if grid_span is not None:
                    span = int(grid_span.get(f"{_W}val", "1"))
                v_merge = props.find(f"{_W}vMerge")
                if v_merge is not None and v_merge.get(f"{_W}val", "continue") != "restart":
                    continued = True
            text = above.get(col, "") if continued else _docx_text(tc)
            cells.append((r, col, 1, span, text))
            above[col] = text
            col += span
        width = max(width, col)
    return _grid_from_cells(cells, len(rows), width)


def _read_docx(data: bytes) -> list[RawTable]:
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))
    body = root.find(f"{_W}body")

    def items() -> Iterator[tuple[str, object]]:
        for child in body if body is not None else []:
            if child.tag == f"{_W}p":
                yield "p", _docx_text(child)
            elif child.tag == f"{_W}tbl":
                yield "t", _docx_table(child)

    return _tables_with_titles(items())


# ---------------------------------------------------------------------------
# 한글(.hwpx, OWPML)
# ---------------------------------------------------------------------------


def _hwpx_text(element: ET.Element) -> str:
    """셀(또는 요소) 안 문단 글자를 공백으로 이어 붙인다. 셀 안의 표 글자도 함께 들어간다."""
    parts = []
    for paragraph in element.iter(f"{_HP}p"):
        text = "".join(t.text or "" for t in paragraph.iter(f"{_HP}t"))
        if text.strip():
            parts.append(text.strip())
    return " ".join(parts)


def _hwpx_table(table: ET.Element) -> pd.DataFrame:
    rows = int(table.get("rowCnt", "0"))
    cols = int(table.get("colCnt", "0"))
    cells: list[tuple[int, int, int, int, str]] = []
    for tr in table.findall(f"{_HP}tr"):
        for tc in tr.findall(f"{_HP}tc"):
            addr = tc.find(f"{_HP}cellAddr")
            span = tc.find(f"{_HP}cellSpan")
            if addr is None:
                continue
            row, col = int(addr.get("rowAddr", "0")), int(addr.get("colAddr", "0"))
            row_span = int(span.get("rowSpan", "1")) if span is not None else 1
            col_span = int(span.get("colSpan", "1")) if span is not None else 1
            sub = tc.find(f"{_HP}subList")
            cells.append((row, col, row_span, col_span, _hwpx_text(sub if sub is not None else tc)))
            rows = max(rows, row + row_span)
            cols = max(cols, col + col_span)
    return _grid_from_cells(cells, rows, cols)


def _hwpx_items(element: ET.Element) -> Iterator[tuple[str, object]]:
    """섹션의 문단을 순서대로: 표가 든 문단은 그 앞 글자를 문단으로, 표는 표로."""
    for paragraph in element.findall(f"{_HP}p"):
        tables = [t for t in paragraph.iter(f"{_HP}tbl")]
        nested = {id(inner) for t in tables for inner in t.iter(f"{_HP}tbl") if inner is not t}
        top = [t for t in tables if id(t) not in nested]
        inside = {id(x) for t in top for x in t.iter()}
        own_text = "".join(t.text or "" for t in paragraph.iter(f"{_HP}t") if id(t) not in inside).strip()
        if own_text:
            yield "p", own_text
        for table in top:
            yield "t", _hwpx_table(table)


def _read_hwpx(data: bytes) -> list[RawTable]:
    archive = zipfile.ZipFile(io.BytesIO(data))
    sections = sorted(
        (int(m.group(1)), name) for name in archive.namelist() if (m := _HWPX_SECTION.match(name))
    )

    def items() -> Iterator[tuple[str, object]]:
        for _, name in sections:
            yield from _hwpx_items(ET.fromstring(archive.read(name)))

    return _tables_with_titles(items())


# ---------------------------------------------------------------------------
# 한글(.hwp, 바이너리): pyhwp가 있을 때만
# ---------------------------------------------------------------------------


def hwp_reader_available() -> bool:
    """pyhwp의 hwp5proc 명령이 있는지."""
    return shutil.which(config.HWP5PROC_COMMAND) is not None


def _read_hwp(data: bytes) -> list[RawTable]:
    command = shutil.which(config.HWP5PROC_COMMAND)
    if command is None:
        raise UnsupportedFormat(
            "한글 바이너리(.hwp) 파일은 바로 읽을 수 없습니다. 한글에서 '파일 → 다른 이름으로 저장 → "
            "한글 표준 문서(*.hwpx)' 또는 Word(*.docx)로 저장해 올려 주세요. "
            "(이 컴퓨터에 pyhwp를 설치하면 .hwp도 읽습니다: pip install pyhwp six)"
        )
    handle, path = tempfile.mkstemp(suffix=".hwp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        completed = subprocess.run(
            [command, "xml", path], capture_output=True, timeout=config.HWP5PROC_TIMEOUT_SEC, check=False
        )
    except subprocess.TimeoutExpired as error:
        raise UnsupportedFormat(".hwp 파일이 너무 커서 시간 안에 읽지 못했습니다. HWPX나 DOCX로 저장해 올려 주세요.") from error
    finally:
        os.unlink(path)
    if completed.returncode != 0 or not completed.stdout:
        message = completed.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["알 수 없는 오류"]
        raise UnsupportedFormat(f".hwp 파일을 읽지 못했습니다: {message[0]}")
    return parse_hwp5_xml(completed.stdout)


def parse_hwp5_xml(xml: bytes | str) -> list[RawTable]:
    """``hwp5proc xml`` 결과(HwpDoc XML)에서 표와 표 앞 문단을 꺼낸다."""
    root = ET.fromstring(xml)

    def text_of(element: ET.Element) -> str:
        return "".join(t.text or "" for t in element.iter("Text")).strip()

    def table_grid(control: ET.Element) -> pd.DataFrame:
        body = control.find("TableBody")
        rows = int(body.get("rows", "0")) if body is not None else 0
        cols = int(body.get("cols", "0")) if body is not None else 0
        cells = []
        for cell in control.iter("TableCell"):
            row, col = int(cell.get("row", "0")), int(cell.get("col", "0"))
            row_span, col_span = int(cell.get("rowspan", "1")), int(cell.get("colspan", "1"))
            texts = [text_of(p) for p in cell.findall("Paragraph")]
            cells.append((row, col, row_span, col_span, " ".join(t for t in texts if t)))
            rows, cols = max(rows, row + row_span), max(cols, col + col_span)
        return _grid_from_cells(cells, rows, cols)

    def items(element: ET.Element) -> Iterator[tuple[str, object]]:
        for child in element:
            if child.tag == "TableControl":
                yield "t", table_grid(child)
            elif child.tag == "Paragraph":
                controls = [c for c in child.iter("TableControl")]
                inside = {id(x) for c in controls for x in c.iter()}
                own = "".join(t.text or "" for t in child.iter("Text") if id(t) not in inside).strip()
                if own:
                    yield "p", own
                nested = {id(inner) for c in controls for inner in c.iter("TableControl") if inner is not c}
                for control in controls:
                    if id(control) not in nested:
                        yield "t", table_grid(control)
            else:
                yield from items(child)

    return _tables_with_titles(items(root))
