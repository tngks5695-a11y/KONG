"""학기별 개설강좌 데이터 보관함.

매 학기 시간표가 바뀌므로, 학기마다 올린 파일을 그대로 보관하고 필요할 때 다시 읽는다.

- 학기 하나 = 폴더 하나: ``<DATA_HOME>/semesters/<학기 id>/meta.json`` + ``files/``(원본 파일).
- 한 학기에 파일을 여러 개 올릴 수 있다. 예: 학교 전체 개설강좌 엑셀 + 학과 시간표(Word·한글).
  나중에 올린 파일의 강좌가 같은 과목코드·분반의 앞 파일 강좌를 **대체**한다(수정본 반영).
- 교양 편성표(교과목코드 → 교양영역)는 올리면 알아서 알아보고 교양영역 조회표로 쓴다.
- 파일마다 컬럼 매핑을 고쳐 둘 수 있고(overrides), 다시 읽을 때 그대로 적용된다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Mapping

import pandas as pd

from timetable import config
from timetable.importers import UnsupportedFormat, read_tables
from timetable.loader import (
    ColumnMapping,
    LoadIssue,
    LoadResult,
    MappingError,
    TableUse,
    clean_cell,
    detect_header_row,
    load_course_table,
    normalize_header,
)
from timetable.models import Category, Course
from timetable.parser import CourseBuildResult, ParseFailure, build_courses

ROLE_COURSES = "courses"  # 개설강좌 목록
ROLE_AREAS = "areas"  # 교양 편성표(교양영역 조회)

_SAFE_NAME = re.compile(r"[\\\\/:*?\"<>|\x00-\x1f]")
_PATH_SEPARATORS = re.compile(r"[\\\\/]")
_SEMESTER_PATTERNS = tuple(re.compile(p) for p in config.SEMESTER_PATTERNS)
_CODE_SYNONYMS = {normalize_header(w) for w in config.COLUMN_SYNONYMS["code"]}
_AREA_SYNONYMS = {normalize_header(w) for w in config.AREA_COLUMN_SYNONYMS}


def default_data_home() -> Path:
    """보관함 위치: 환경 변수 TIMETABLE_HOME, 없으면 ~/.timetable_generator."""
    env = os.environ.get(config.DATA_HOME_ENV)
    return Path(env) if env else Path.home() / config.DEFAULT_DATA_HOME_NAME


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def sha256(data: bytes) -> str:
    """파일 내용 해시(같은 파일을 다시 올렸는지, 캐시 키)."""
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# 학기 이름
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SemesterName:
    """학기 id(폴더 이름)와 표시 이름."""

    id: str  # 예: "2026-2", "2026-여름"
    label: str  # 예: "2026학년도 2학기"


def detect_semester(*texts: str) -> SemesterName | None:
    """파일 이름 등에서 학기를 알아낸다. 못 찾으면 None.

    예: "2026학년도 2학기 개설강좌.xlsx" → 2026-2, "2026.1 시간표.hwp" → 2026-1.
    """
    for text in texts:
        for pattern in _SEMESTER_PATTERNS:
            match = pattern.search(text or "")
            if not match:
                continue
            year = match.group("year")
            groups = match.groupdict()
            if groups.get("term"):
                return SemesterName(f"{year}-{groups['term']}", f"{year}학년도 {groups['term']}학기")
            season = config.SEASON_NAMES[groups["season"]]
            return SemesterName(f"{year}-{season}", f"{year}학년도 {season} 계절학기")
    return None


def semester_from_label(label: str) -> SemesterName:
    """사용자가 적은 학기 이름 → id. 형식을 알아보면 표준 이름으로, 아니면 그대로 쓴다."""
    detected = detect_semester(label)
    if detected:
        return detected
    cleaned = " ".join(label.split())
    if not cleaned:
        raise ValueError("학기 이름을 입력해 주세요. 예: 2026학년도 2학기")
    return SemesterName(_SAFE_NAME.sub("_", cleaned), cleaned)


# ---------------------------------------------------------------------------
# 교양 편성표(교과목코드 → 교양영역)
# ---------------------------------------------------------------------------


def code_key(code: str) -> str:
    """교과목코드 비교용 키: 앞의 0을 뗀다(엑셀이 숫자로 바꿔 0이 사라진 경우 대비)."""
    return clean_cell(code).upper().lstrip("0")


def load_area_table(data: bytes, filename: str) -> dict[str, str]:
    """교양 편성표에서 {코드 키: 교양영역}을 읽는다. 표마다 '교과목코드'와 '교양영역구분' 칸을 찾는다.

    Raises:
        MappingError: 그런 표가 없을 때.
    """
    _, tables = read_tables(_BytesSource(data), filename)
    areas: dict[str, str] = {}
    for table in tables:
        grid = table.grid
        for index in range(min(config.HEADER_SCAN_ROWS, len(grid))):
            headers = [normalize_header(v) for v in grid.iloc[index].tolist()]
            code_cols = [i for i, h in enumerate(headers) if h in _CODE_SYNONYMS]
            area_cols = [i for i, h in enumerate(headers) if h in _AREA_SYNONYMS]
            if code_cols and area_cols:
                for row in grid.iloc[index + 1 :].itertuples(index=False):
                    code, area = clean_cell(row[code_cols[0]]), clean_cell(row[area_cols[0]])
                    if code and area:
                        areas.setdefault(code_key(code), area)
                break
    if not areas:
        raise MappingError("교양 편성표에서 '교과목코드'와 '교양영역구분' 칸을 찾지 못했습니다.")
    return areas


class _BytesSource:
    """bytes를 파일처럼(read/seek) 넘기기 위한 작은 래퍼."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def seek(self, _: int) -> None:  # noqa: D401 - 파일 객체 흉내
        return None

    def read(self) -> bytes:
        return self._data


# ---------------------------------------------------------------------------
# 파일 하나 살펴보기(올리기 전 미리보기)
# ---------------------------------------------------------------------------


@dataclass
class FileInspection:
    """올린 파일을 읽어 본 결과."""

    name: str
    role: str | None  # ROLE_COURSES / ROLE_AREAS / None(읽지 못함)
    format: str = ""
    result: LoadResult | None = None
    areas: dict[str, str] = field(default_factory=dict)
    headers: list[str] = field(default_factory=list)  # 매핑을 고칠 때 고를 수 있는 컬럼
    error: str = ""
    semester: SemesterName | None = None

    @property
    def ok(self) -> bool:
        """보관할 수 있는 상태인지."""
        return self.role is not None


def candidate_headers(data: bytes, filename: str) -> list[str]:
    """매핑 수정용: 헤더로 보이는 행의 컬럼 이름들(가장 그럴듯한 표·시트 기준)."""
    from timetable.loader import _unique_headers  # 내부 규칙 재사용

    try:
        _, tables = read_tables(_BytesSource(data), filename)
    except UnsupportedFormat:
        return []
    best: tuple[int, list[str]] = (-1, [])
    for table in tables:
        index, matches = detect_header_row(table.grid)
        if index >= 0 and matches > best[0]:
            best = (matches, _unique_headers(table.grid.iloc[index].tolist()))
    return best[1]


def inspect_file(
    data: bytes, filename: str, overrides: Mapping[str, str | None] | None = None
) -> FileInspection:
    """파일이 개설강좌 목록인지, 교양 편성표인지 판별하며 읽어 본다(저장하지 않음)."""
    inspection = FileInspection(filename, None, semester=detect_semester(filename))
    try:
        result = load_course_table(_BytesSource(data), overrides, filename=filename)
    except UnsupportedFormat as error:
        inspection.error = str(error)
        return inspection
    except MappingError as error:
        try:
            inspection.areas = load_area_table(data, filename)
            inspection.role = ROLE_AREAS
            return inspection
        except (MappingError, UnsupportedFormat):
            inspection.error = str(error)
            inspection.headers = candidate_headers(data, filename)
            return inspection
    inspection.role = ROLE_COURSES
    inspection.result = result
    inspection.format = result.format
    inspection.headers = result.mapping.columns
    return inspection


# ---------------------------------------------------------------------------
# 보관함
# ---------------------------------------------------------------------------


@dataclass
class SourceFile:
    """학기에 올린 파일 하나."""

    name: str  # 원래 파일 이름(표시용, 보관 파일 이름)
    sha256: str
    role: str
    overrides: dict[str, str | None] = field(default_factory=dict)
    added_at: str = ""


@dataclass
class Semester:
    """학기 하나의 메타 정보."""

    id: str
    label: str
    files: list[SourceFile] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    @property
    def course_files(self) -> list[SourceFile]:
        """개설강좌 파일(올린 순서)."""
        return [f for f in self.files if f.role == ROLE_COURSES]

    @property
    def area_files(self) -> list[SourceFile]:
        """교양 편성표 파일."""
        return [f for f in self.files if f.role == ROLE_AREAS]


@dataclass
class FileReport:
    """학기 데이터를 합칠 때 파일 하나의 결과."""

    name: str
    role: str
    format: str = ""
    rows: int = 0
    replaced_earlier: int = 0  # 이 파일 때문에 대체된 앞 파일 강좌 수
    mapping: ColumnMapping | None = None
    tables: list[TableUse] = field(default_factory=list)
    issues: list[LoadIssue] = field(default_factory=list)
    error: str = ""


@dataclass
class CatalogData:
    """학기 하나를 읽어 합친 결과(앱이 쓰는 데이터)."""

    semester: Semester
    table: pd.DataFrame
    build: CourseBuildResult
    reports: list[FileReport]
    areas: dict[str, str] = field(default_factory=dict)

    @property
    def courses(self) -> list[Course]:
        """강의시간을 해석한 강좌(교양영역 반영)."""
        return self.build.courses

    @property
    def failures(self) -> list[ParseFailure]:
        """강의시간 파싱 실패."""
        return self.build.failures

    def issues_frame(self) -> pd.DataFrame:
        """모든 파일의 문제 목록."""
        rows = [{"file": r.name, **asdict(i)} for r in self.reports for i in r.issues]
        columns = ["file", "source", "row", "level", "field", "value", "message"]
        return pd.DataFrame(rows, columns=columns)


class SemesterStore:
    """디스크에 학기별 파일을 보관하고 읽어 주는 보관함."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else default_data_home()
        self.base = self.root / config.SEMESTERS_DIR

    # -- 학기 ------------------------------------------------------------

    def _dir(self, semester_id: str) -> Path:
        return self.base / semester_id

    def list(self) -> list[Semester]:
        """보관된 학기(최근 id 순)."""
        if not self.base.exists():
            return []
        semesters = [self.get(p.name) for p in self.base.iterdir() if (p / config.SEMESTER_META_FILE).exists()]
        return sorted(semesters, key=lambda s: s.id, reverse=True)

    def get(self, semester_id: str) -> Semester:
        """학기 메타 정보.

        Raises:
            KeyError: 없는 학기.
        """
        meta = self._dir(semester_id) / config.SEMESTER_META_FILE
        if not meta.exists():
            raise KeyError(semester_id)
        raw = json.loads(meta.read_text(encoding="utf-8"))
        files = [SourceFile(**f) for f in raw.pop("files", [])]
        return Semester(files=files, **raw)

    def _save(self, semester: Semester) -> None:
        folder = self._dir(semester.id)
        (folder / config.SEMESTER_FILES_DIR).mkdir(parents=True, exist_ok=True)
        semester.updated_at = _now()
        (folder / config.SEMESTER_META_FILE).write_text(
            json.dumps(asdict(semester), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def ensure(self, name: SemesterName) -> Semester:
        """학기가 없으면 만든다."""
        try:
            return self.get(name.id)
        except KeyError:
            semester = Semester(name.id, name.label, created_at=_now())
            self._save(semester)
            return semester

    def delete(self, semester_id: str) -> None:
        """학기와 보관 파일을 지운다."""
        shutil.rmtree(self._dir(semester_id), ignore_errors=True)

    # -- 파일 ------------------------------------------------------------

    @staticmethod
    def safe_name(filename: str) -> str:
        """보관용 파일 이름: 경로(/ \\)를 떼고 쓸 수 없는 문자를 '_'로 바꾼다.

        운영체제와 상관없이 같은 결과다(Path(...).name은 Windows에서 'a:'를 드라이브로 보고 잘라 낸다).
        점뿐인 이름('..')은 쓰지 않고, Windows 장치 이름(CON, NUL 등)은 앞에 '_'를 붙인다.
        """
        name = _SAFE_NAME.sub("_", _PATH_SEPARATORS.split(filename)[-1]).strip()
        if not name.strip("."):
            return config.UPLOAD_FALLBACK_NAME
        if name.split(".")[0].strip().upper() in config.WINDOWS_RESERVED_NAMES:
            return f"_{name}"
        return name

    def file_path(self, semester_id: str, filename: str) -> Path:
        """보관된 파일 경로."""
        return self._dir(semester_id) / config.SEMESTER_FILES_DIR / self.safe_name(filename)

    def add_file(
        self,
        semester_id: str,
        filename: str,
        data: bytes,
        role: str,
        overrides: Mapping[str, str | None] | None = None,
    ) -> SourceFile:
        """학기에 파일을 넣는다. 같은 이름 파일이 있으면 새 내용으로 바꾸고 맨 뒤(가장 우선)로 옮긴다."""
        semester = self.get(semester_id)
        name = self.safe_name(filename)
        path = self.file_path(semester_id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entry = SourceFile(name, sha256(data), role, dict(overrides or {}), _now())
        semester.files = [f for f in semester.files if f.name != name] + [entry]
        self._save(semester)
        return entry

    def remove_file(self, semester_id: str, filename: str) -> None:
        """학기에서 파일을 뺀다."""
        semester = self.get(semester_id)
        name = self.safe_name(filename)
        semester.files = [f for f in semester.files if f.name != name]
        self.file_path(semester_id, name).unlink(missing_ok=True)
        self._save(semester)

    def set_overrides(self, semester_id: str, filename: str, overrides: Mapping[str, str | None]) -> None:
        """파일의 컬럼 매핑 수정값을 저장한다."""
        semester = self.get(semester_id)
        for entry in semester.files:
            if entry.name == self.safe_name(filename):
                entry.overrides = dict(overrides)
        self._save(semester)

    def read_file(self, semester_id: str, filename: str) -> bytes:
        """보관된 파일 내용."""
        return self.file_path(semester_id, filename).read_bytes()

    # -- 읽기 ------------------------------------------------------------

    def load(self, semester_id: str) -> CatalogData:
        """학기의 모든 파일을 읽어 합친다(나중 파일이 같은 과목코드·분반을 대체)."""
        semester = self.get(semester_id)
        loaded: list[tuple[SourceFile, LoadResult]] = []
        reports: list[FileReport] = []
        for entry in semester.course_files:
            report = FileReport(entry.name, entry.role)
            try:
                result = load_course_table(
                    _BytesSource(self.read_file(semester_id, entry.name)), entry.overrides or None,
                    filename=entry.name,
                )
            except (MappingError, UnsupportedFormat, FileNotFoundError) as error:
                report.error = str(error)
                reports.append(report)
                continue
            report.format, report.rows = result.format, len(result.table)
            report.mapping, report.tables, report.issues = result.mapping, result.tables, result.issues
            loaded.append((entry, result))
            reports.append(report)
        table, replaced = merge_tables([(entry.name, result.table) for entry, result in loaded])
        for report in reports:
            report.replaced_earlier = replaced.get(report.name, 0)
        areas: dict[str, str] = {}
        for entry in semester.area_files:
            report = FileReport(entry.name, entry.role)
            try:
                found = load_area_table(self.read_file(semester_id, entry.name), entry.name)
                areas.update(found)
                report.rows = len(found)
            except (MappingError, UnsupportedFormat, FileNotFoundError) as error:
                report.error = str(error)
            reports.append(report)
        build = build_courses(table) if len(table) else CourseBuildResult()
        if areas:
            build.courses = apply_areas(build.courses, areas)
        return CatalogData(semester, table, build, reports, areas)


def merge_tables(tables: list[tuple[str, pd.DataFrame]]) -> tuple[pd.DataFrame, dict[str, int]]:
    """파일별 정규화 테이블을 합친다. 나중 파일의 (과목코드, 분반)이 앞 파일 것을 대체한다.

    Returns:
        (합친 테이블, {파일 이름: 이 파일 때문에 대체된 앞 강좌 수})
    """
    from timetable.loader import TABLE_COLUMNS

    combined: pd.DataFrame | None = None
    replaced: dict[str, int] = {}
    for name, table in tables:
        table = table.copy()
        table["source"] = pd.Series(
            [f"{name} · {source}" if source else name for source in table["source"]],
            index=table.index, dtype=object,
        )
        if combined is None:
            combined = table
            continue
        new_keys = set(zip(table["code"], table["section"]))
        old = pd.Series([k in new_keys for k in zip(combined["code"], combined["section"])], index=combined.index)
        replaced[name] = int(old.sum())
        combined = pd.concat([combined[~old], table], ignore_index=True)
    if combined is None:
        return pd.DataFrame(columns=list(TABLE_COLUMNS), dtype=object), replaced
    return combined.reset_index(drop=True), replaced


def apply_areas(courses: list[Course], areas: Mapping[str, str]) -> list[Course]:
    """교양 강좌에 교양영역을 붙인다(편성표에 있는 과목만)."""
    result = []
    for course in courses:
        area = areas.get(code_key(course.code), "") if course.category is Category.GENERAL else ""
        result.append(replace(course, area=area) if area != course.area else course)
    return result


def ensure_demo_semester(store: SemesterStore, mock_path: Path) -> Semester:
    """처음 쓰는 사람을 위한 예시 학기(mock 50강좌)."""
    name = SemesterName("예시-mock", "예시(mock 50강좌)")
    semester = store.ensure(name)
    if not semester.files and mock_path.exists():
        store.add_file(name.id, mock_path.name, mock_path.read_bytes(), ROLE_COURSES)
    return store.get(name.id)
