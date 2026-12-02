"""테스트용 Word(.docx)·한글(.hwpx) 파일과 hwp5proc XML을 코드로 만든다.

학과 시간표(한글 문서)와 같은 구조: 표 앞 제목 "□ 학과명 [☏ …]", 가로 병합 헤더
"강의시간(강의실)", 9자리 과목번호(과목코드 7자리 + 분반 2자리), 세로 병합 셀.
값은 지어낸 것이다.
"""

from __future__ import annotations

import io
import zipfile
from html import escape

HEADER = ["이수 구분", "과목번호", "과  목  명", "학 년", "학 점", "담당교수", "강의시간(강의실)", None, "비 고"]
#: (이수구분, 과목번호, 과목명, 학년, 학점, 교수, 강의시간, 강의실, 비고). 이수구분 None = 위 칸과 세로 병합.
GENERAL_ROWS = [
    ("교선", "200389702", "일반물리학및실험", "1", "3", "가교수", "화1,2,3,4", "9공807", "A,B반 공통"),
    (None, "200410602", "수학및연습", "1", "3", "나교수", "월1,2,3", "9공507", "A반"),
]
MAJOR_ROWS = [
    ("전필", "200711901", "스마트인프라공학", "1", "3", "다교수", "수5,6,7", "(3공302)", "B반"),
    ("전선", "051300501", "지반공학및실험", "2", "3", "라교수", "수5,6,7,8", "(3공303)", "A반"),
    ("전선", "200015301", "재료역학및연습", "2", "3", "마교수", "수1,2,3목9", "(3공303)", "공통"),
]
TITLE_GENERAL = "□ 교양"
TITLE_MAJOR = "□ 스마트인프라공학과 [☏ 041-000-0000]"
NOTE = "※ 수강신청 전에 통합정보시스템에서 확인"

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
_HS_NS = "http://www.hancom.co.kr/hwpml/2011/section"


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Word
# ---------------------------------------------------------------------------


def _w_p(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def _w_cell(text: str | None, span: int = 1, vmerge: str | None = None) -> str:
    props = ""
    if span > 1 or vmerge:
        inner = f'<w:gridSpan w:val="{span}"/>' if span > 1 else ""
        if vmerge == "restart":
            inner += '<w:vMerge w:val="restart"/>'
        elif vmerge == "continue":
            inner += "<w:vMerge/>"
        props = f"<w:tcPr>{inner}</w:tcPr>"
    return f"<w:tc>{props}{_w_p(text or '')}</w:tc>"


def _w_table(rows: list[tuple]) -> str:
    header = "".join(
        _w_cell(h, span=2) if h == "강의시간(강의실)" else _w_cell(h) for h in HEADER if h is not None
    )
    body = []
    for i, row in enumerate(rows):
        category = row[0]
        next_merged = i + 1 < len(rows) and rows[i + 1][0] is None
        if category is None:
            first = _w_cell(None, vmerge="continue")
        else:
            first = _w_cell(category, vmerge="restart" if next_merged else None)
        body.append("<w:tr>" + first + "".join(_w_cell(v) for v in row[1:]) + "</w:tr>")
    return f"<w:tbl><w:tr>{header}</w:tr>{''.join(body)}</w:tbl>"


def make_docx() -> bytes:
    """제목·참고 문구·표 2개가 있는 Word 문서."""
    body = (
        _w_p("2026학년도 1학기 강의시간표")
        + _w_p(TITLE_GENERAL)
        + _w_table(GENERAL_ROWS)
        + _w_p(TITLE_MAJOR)
        + _w_p(NOTE)
        + _w_table(MAJOR_ROWS)
    )
    document = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{_W_NS}"><w:body>{body}</w:body></w:document>'
    return _zip({"[Content_Types].xml": "<Types/>", "word/document.xml": document})


# ---------------------------------------------------------------------------
# 한글 HWPX
# ---------------------------------------------------------------------------


def _hp_p(text: str) -> str:
    return f"<hp:p><hp:run><hp:t>{escape(text)}</hp:t></hp:run></hp:p>"


def _hp_cell(row: int, col: int, text: str, row_span: int = 1, col_span: int = 1) -> str:
    return (
        f"<hp:tc><hp:subList>{_hp_p(text)}</hp:subList>"
        f'<hp:cellAddr colAddr="{col}" rowAddr="{row}"/><hp:cellSpan colSpan="{col_span}" rowSpan="{row_span}"/></hp:tc>'
    )


def _hp_table(rows: list[tuple]) -> str:
    cols = len(HEADER)
    header, col = [], 0
    for name in HEADER:
        if name is None:
            continue
        span = 2 if name == "강의시간(강의실)" else 1
        header.append(_hp_cell(0, col, name, col_span=span))
        col += span
    trs = ["<hp:tr>" + "".join(header) + "</hp:tr>"]
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            if value is None:
                continue  # 위 칸의 rowSpan이 덮는다
            span = 2 if c == 0 and r < len(rows) and rows[r][0] is None else 1
            cells.append(_hp_cell(r, c, value, row_span=span))
        trs.append("<hp:tr>" + "".join(cells) + "</hp:tr>")
    table = f'<hp:tbl rowCnt="{len(rows) + 1}" colCnt="{cols}">{"".join(trs)}</hp:tbl>'
    return f"<hp:p><hp:run>{table}</hp:run></hp:p>"


def make_hwpx() -> bytes:
    """Word 문서와 같은 내용의 HWPX."""
    body = _hp_p(TITLE_GENERAL) + _hp_table(GENERAL_ROWS) + _hp_p(TITLE_MAJOR) + _hp_p(NOTE) + _hp_table(MAJOR_ROWS)
    section = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec xmlns:hs="{_HS_NS}" xmlns:hp="{_HP_NS}">{body}</hs:sec>'
    return _zip({"mimetype": "application/hwp+zip", "Contents/section0.xml": section})


# ---------------------------------------------------------------------------
# hwp5proc xml 결과(.hwp)
# ---------------------------------------------------------------------------


def _x_par(text: str) -> str:
    return f"<Paragraph><LineSeg><Text>{escape(text)}</Text></LineSeg></Paragraph>"


def _x_cell(row: int, col: int, text: str, row_span: int = 1, col_span: int = 1) -> str:
    return (
        f'<TableCell row="{row}" col="{col}" rowspan="{row_span}" colspan="{col_span}">{_x_par(text)}</TableCell>'
    )


def _x_table(rows: list[tuple]) -> str:
    header, col = [], 0
    for name in HEADER:
        if name is None:
            continue
        span = 2 if name == "강의시간(강의실)" else 1
        header.append(_x_cell(0, col, name, col_span=span))
        col += span
    trs = ["<TableRow>" + "".join(header) + "</TableRow>"]
    for r, row in enumerate(rows, start=1):
        cells = [_x_cell(r, c, v) for c, v in enumerate(row) if v is not None]
        trs.append("<TableRow>" + "".join(cells) + "</TableRow>")
    body = f'<TableBody rows="{len(rows) + 1}" cols="{len(HEADER)}">{"".join(trs)}</TableBody>'
    return f"<Paragraph><LineSeg><TableControl>{body}</TableControl></LineSeg></Paragraph>"


def make_hwp5_xml() -> str:
    """``hwp5proc xml``과 같은 꼴의 XML."""
    body = _x_par(TITLE_MAJOR) + _x_table(MAJOR_ROWS)
    return f"<HwpDoc><BodyText><SectionDef>{body}</SectionDef></BodyText></HwpDoc>"
