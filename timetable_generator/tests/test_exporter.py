"""Phase 5: 엑셀 내보내기 테스트(시트 구성, 셀 병합, 색, 원격·대안·점수 표시)."""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from tests.course_factory import MON, SAT, TUE, block, make_course
from timetable import config
from timetable.exporter import course_colors, export_combinations, grid_extent, runs
from timetable.models import Category
from timetable.scorer import Scorer
from timetable.solver import Combination

DATA = replace(make_course("A100", name="자료구조", slots=block(MON, 1, 3)), room="공학관101")
SPLIT = replace(make_course("B200", name="운영체제", slots=block(TUE, 2, 3) | {(TUE, 6)}), room="공학관202")
REMOTE = make_course("G900", name="원격교양", category=Category.GENERAL)
NIGHT = make_course("C300", name="야간실습", slots=block(SAT, 10, 11))


def texts(sheet: Worksheet) -> list[str]:
    return [c.value for row in sheet.iter_rows() for c in row if isinstance(c.value, str)]


def merged(sheet: Worksheet) -> set[str]:
    return {str(r) for r in sheet.merged_cells.ranges}


def test_runs_and_extent() -> None:
    assert runs([3, 1, 2, 6, 8, 7]) == [(1, 3), (6, 8)]
    assert runs([]) == []
    assert grid_extent([DATA]) == (list(range(5)), list(range(1, 10)))  # 기본 월~금 · 1~9교시
    days, periods = grid_extent([NIGHT, make_course("Z", slots={(MON, 0)})])
    assert days == list(range(6)) and periods == list(range(0, 12))


def test_colors_skip_unscheduled() -> None:
    colors = course_colors([REMOTE, DATA, SPLIT])
    assert colors == {DATA.key: config.COURSE_COLORS[0], SPLIT.key: config.COURSE_COLORS[1]}


def test_workbook_layout(tmp_path: Path) -> None:
    first = Combination((DATA, SPLIT, REMOTE), 9.0, breakdown=Scorer().breakdown((DATA, SPLIT, REMOTE)))
    second = Combination((DATA,), 3.0)
    path = tmp_path / "out.xlsx"
    data = export_combinations([first, second], path=path, ranks=[3, 7], title="2026학년도 2학기 시간표")
    assert path.read_bytes() == data

    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["요약", "3위", "7위"]
    summary = wb["요약"]
    assert summary["A1"].value == "2026학년도 2학기 시간표"
    assert [summary.cell(row=4, column=c).value for c in (1, 4, 9)] == [3, 9, "3위"]
    assert "원격교양(원격)" in summary["G4"].value

    sheet = wb["3위"]
    assert sheet["A3"].value == "교시" and sheet["B3"].value == "월"
    # 헤더가 3행, 1교시가 4행: 월1-3 → B4:B6, 화2-3 → C5:C6, 화6은 한 칸(병합 없음)
    assert {"B4:B6", "C5:C6"} <= merged(sheet)
    assert not any(r.startswith("C9") for r in merged(sheet))
    assert sheet["B4"].value == "자료구조\n공학관101"
    assert sheet["C9"].value == "운영체제\n공학관202"
    assert sheet["B4"].fill.fgColor.rgb.endswith(config.COURSE_COLORS[0])  # 병합 영역은 왼쪽 위 셀 색으로 보인다
    assert sheet["C9"].fill.fgColor.rgb.endswith(config.COURSE_COLORS[1])
    words = texts(sheet)
    assert "원격·시간 없는 강좌" in words and any("원격교양(3학점, 원격)" in t for t in words)
    assert "항목별 점수" in words and "과목 목록" in words
    assert "항목별 점수" not in texts(wb["7위"])  # breakdown이 없으면 점수표도 없다


def test_saturday_night_note_and_alternatives() -> None:
    alt = make_course("G1", name="교양가", category=Category.GENERAL, slots=block(TUE, 1, 2))
    other = make_course("G2", name="교양나", category=Category.GENERAL, slots=block(TUE, 1, 2))
    combo = Combination(
        (NIGHT, alt), 5.0, variant_count=2, alternatives=((alt,), (other,)),
        alternative_blocks=(("화1-2", 1, (alt, other)),),
    )
    wb = load_workbook(io.BytesIO(export_combinations([combo])))
    sheet = wb["1위"]
    assert sheet["G3"].value == "토"
    assert "G13:G14" in merged(sheet)  # 토 10-11교시
    words = texts(sheet)
    assert any(t.startswith("※ 토요일 10~14교시는 13:00부터") for t in words)
    assert "교양 대안(같은 시간표 모양) 2개" in words
    assert "교양가, 교양나" in words


def test_labels_and_formula_safe_text() -> None:
    from timetable.exporter import _sheet_names

    tricky = make_course("X1", name='=HYPERLINK("http://x","클릭")', slots=block(MON, 1, 2))
    data = export_combinations([Combination((tricky,), 3.0)], labels=["내 시간표: A/B?"], title="=1+1")
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["요약", "내 시간표  A B"]
    sheet = wb["내 시간표  A B"]
    assert sheet["A1"].value.startswith("내 시간표: A/B? · ")
    assert sheet["B4"].value.startswith('=HYPERLINK') and sheet["B4"].data_type == "s"  # 수식이 아니라 글자
    assert wb["요약"]["A1"].data_type == "s"
    assert _sheet_names(["a", "a", "요약", "x" * 40, "[]:*?/\\"]) == ["a", "a (2)", "요약 (2)", "x" * 31, "시간표"]


def test_palette_colors_cells() -> None:
    """Phase 9: 색 테마(팔레트)를 주면 격자와 과목 목록 칸을 그 색으로 칠한다."""
    palette = ("ABCDEF", "123456")
    assert course_colors([DATA, SPLIT, REMOTE], palette) == {DATA.key: "ABCDEF", SPLIT.key: "123456"}
    data = export_combinations([Combination((DATA, SPLIT), 6.0)], palette=palette)
    sheet = load_workbook(io.BytesIO(data))["1위"]
    fills = {c.fill.fgColor.rgb[-6:] for row in sheet.iter_rows() for c in row if c.fill and c.fill.fill_type == "solid"}
    assert {"ABCDEF", "123456"} <= fills
    assert config.COURSE_COLORS[0] not in fills
