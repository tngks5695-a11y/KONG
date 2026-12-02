"""사용자 데이터 보관: 바로가기 링크, 내 정보, 학기별 직접 추가 강좌·내 시간표·일정, 평점 기록.

- ``<DATA_HOME>/settings.json``: 수강신청 바로가기 링크, 졸업 요건 선택, 내 정보(입학년도·학과·학년).
- ``<DATA_HOME>/gpa.json``: 평점 계산기 기록(학기와 무관).
- ``<DATA_HOME>/semesters/<학기 id>/planner.json``: 그 학기의 직접 추가 강좌·내 시간표·일정.

파일이 깨져 읽을 수 없으면 덮어쓰지 않고 ``<이름>.broken-<시각>``으로 옮긴 뒤 빈 데이터로 시작한다.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

from timetable import config
from timetable.agenda import Event, event_from_dict
from timetable.gpa import GradeRecord, record_from_dict
from timetable.models import Course
from timetable.mytable import SavedTimetable, clean_text, course_from_dict, course_to_dict
from timetable.profile import MyInfo, info_from_dict

logger = logging.getLogger(__name__)


def _read_json(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        broken = path.with_name(f"{path.name}.broken-{datetime.now():%Y%m%d%H%M%S}")
        logger.warning("%s를 읽지 못해 %s로 옮겼습니다: %s", path, broken.name, error)
        try:
            path.replace(broken)
        except OSError:
            pass
        return None


def _write_json(path: Path, data: Any) -> None:
    """임시 파일에 쓴 뒤 바꿔치기(쓰다가 멈춰도 원래 파일이 남는다)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=1)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def valid_link(url: str) -> bool:
    """바로가기로 쓸 수 있는 주소인지(http·https만)."""
    url = url.strip()
    return url.startswith(config.LINK_SCHEMES) and " " not in url and len(url) <= config.TEXT_FIELD_MAX * 5


@dataclass
class Planner:
    """한 학기의 직접 추가 강좌·내 시간표·일정."""

    custom_courses: list[Course] = field(default_factory=list)
    timetables: list[SavedTimetable] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # 읽다가 건너뛴 항목

    def to_dict(self) -> dict[str, Any]:
        """저장용 사전."""
        return {
            "custom_courses": [course_to_dict(c) for c in self.custom_courses],
            "timetables": [t.to_dict() for t in self.timetables],
            "events": [e.to_dict() for e in self.events],
        }

    def timetable(self, timetable_id: str) -> SavedTimetable | None:
        """id로 시간표 찾기."""
        return next((t for t in self.timetables if t.id == timetable_id), None)


def _planner_from_dict(data: Any) -> Planner:
    planner = Planner()
    if not isinstance(data, dict):
        return planner
    for item in data.get("custom_courses") or []:
        try:
            planner.custom_courses.append(course_from_dict(item))
        except ValueError as error:
            planner.problems.append(f"직접 추가한 강좌 하나를 읽지 못했습니다: {error}")
    for item in data.get("timetables") or []:
        if isinstance(item, dict):
            planner.timetables.append(SavedTimetable.from_dict(item))
    for item in data.get("events") or []:
        try:
            planner.events.append(event_from_dict(item))
        except (ValueError, TypeError) as error:
            planner.problems.append(f"일정 하나를 읽지 못했습니다: {error}")
    return planner


class UserDataStore:
    """보관함 폴더 안의 사용자 데이터."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    # -- 바로가기 링크 ------------------------------------------------------

    def links(self) -> list[tuple[str, str]]:
        """수강신청 바로가기 링크(저장한 것이 없으면 기본값)."""
        data = _read_json(self.root / config.SETTINGS_FILE)
        stored = data.get("links") if isinstance(data, dict) else None
        if not isinstance(stored, list):
            return list(config.DEFAULT_LINKS)
        links = []
        for item in stored:
            if isinstance(item, dict) and valid_link(str(item.get("url", ""))):
                links.append((clean_text(item.get("name")) or "바로가기", str(item["url"]).strip()))
        return links

    def set_links(self, links: Iterable[tuple[str, str]]) -> list[str]:
        """링크를 저장한다. 반환: 저장하지 않은(형식이 틀린) 줄의 안내."""
        kept, problems = [], []
        for name, url in links:
            if not (name or url):
                continue
            if valid_link(url):
                kept.append({"name": clean_text(name) or "바로가기", "url": url.strip()})
            else:
                problems.append(f"'{name}': 주소는 http:// 또는 https://로 시작해야 합니다.")
        settings = _read_json(self.root / config.SETTINGS_FILE)
        settings = settings if isinstance(settings, dict) else {}
        settings["links"] = kept
        _write_json(self.root / config.SETTINGS_FILE, settings)
        return problems

    # -- 졸업 요건 설정 ----------------------------------------------------

    def _settings(self) -> dict:
        data = _read_json(self.root / config.SETTINGS_FILE)
        return data if isinstance(data, dict) else {}

    def profile(self) -> str:
        """고른 졸업 요건(curriculum.Requirement.key). 없으면 ""."""
        value = self._settings().get("requirement")
        return value if isinstance(value, str) else ""

    def set_profile(self, key: str) -> None:
        """졸업 요건 선택을 저장한다."""
        settings = self._settings()
        settings["requirement"] = clean_text(key, config.TEXT_FIELD_MAX * 2)
        _write_json(self.root / config.SETTINGS_FILE, settings)

    def conditions(self) -> dict:
        """저장해 둔 '시간표 만들기' 조건({"values": 조건 값, "semesters": {학기 id: 과목 목록}}).

        값마다 위젯이 받는 범위인지는 화면(app.py)에서 검사한 뒤에 쓴다.
        """
        value = self._settings().get("conditions")
        return value if isinstance(value, dict) else {}

    def set_conditions(self, conditions: dict) -> None:
        """'시간표 만들기' 조건을 저장한다(빈 사전이면 지운다)."""
        settings = self._settings()
        if conditions:
            settings["conditions"] = conditions
        else:
            settings.pop("conditions", None)
        _write_json(self.root / config.SETTINGS_FILE, settings)

    def theme(self) -> str:
        """시간표 색 테마 이름(저장한 것이 없거나 모르는 이름이면 기본)."""
        value = self._settings().get("theme")
        return value if value in config.COLOR_THEMES else config.DEFAULT_COLOR_THEME

    def set_theme(self, name: str) -> None:
        """시간표 색 테마를 저장한다(모르는 이름은 기본으로)."""
        settings = self._settings()
        settings["theme"] = name if name in config.COLOR_THEMES else config.DEFAULT_COLOR_THEME
        _write_json(self.root / config.SETTINGS_FILE, settings)

    def my_info(self) -> MyInfo:
        """내 정보(입학년도·학과·학년). 저장한 것이 없으면 빈 값."""
        return info_from_dict(self._settings().get("me"))

    def set_my_info(self, info: MyInfo) -> None:
        """내 정보를 저장한다(형식을 한 번 더 걸러서)."""
        settings = self._settings()
        settings["me"] = info_from_dict(info.to_dict()).to_dict()
        _write_json(self.root / config.SETTINGS_FILE, settings)

    def requirement_overrides(self, key: str) -> dict[str, list[int | None]]:
        """졸업 요건 값을 직접 고친 것(영역 → [최소, 최대])."""
        stored = self._settings().get("requirement_overrides", {})
        values = stored.get(key) if isinstance(stored, dict) else None
        result = {}
        for area, value in (values or {}).items():
            if (isinstance(area, str) and isinstance(value, list) and len(value) == len(("최소", "최대"))
                    and all(v is None or (isinstance(v, int) and not isinstance(v, bool)
                                          and 0 <= v <= config.REQUIREMENT_VALUE_MAX) for v in value)):
                result[area] = value
        return result

    def set_requirement_overrides(self, key: str, values: dict[str, list[int | None]]) -> None:
        """졸업 요건 수정값을 저장한다(빈 사전이면 지운다)."""
        settings = self._settings()
        stored = settings.get("requirement_overrides")
        stored = stored if isinstance(stored, dict) else {}
        if values:
            stored[key] = values
        else:
            stored.pop(key, None)
        settings["requirement_overrides"] = stored
        _write_json(self.root / config.SETTINGS_FILE, settings)

    # -- 학기별 플래너 ------------------------------------------------------

    def _planner_path(self, semester_id: str) -> Path:
        return self.root / config.SEMESTERS_DIR / semester_id / config.PLANNER_FILE

    def planner(self, semester_id: str) -> Planner:
        """학기의 직접 추가 강좌·내 시간표·일정."""
        return _planner_from_dict(_read_json(self._planner_path(semester_id)))

    def save_planner(self, semester_id: str, planner: Planner) -> None:
        """학기 플래너를 저장한다."""
        _write_json(self._planner_path(semester_id), planner.to_dict())

    def add_custom_course(self, semester_id: str, course: Course) -> None:
        """직접 추가한 강좌를 저장한다(같은 과목코드면 바꾼다)."""
        planner = self.planner(semester_id)
        planner.custom_courses = [c for c in planner.custom_courses if c.code != course.code] + [course]
        self.save_planner(semester_id, planner)

    def delete_custom_course(self, semester_id: str, code: str) -> None:
        """직접 추가한 강좌를 지운다."""
        planner = self.planner(semester_id)
        planner.custom_courses = [c for c in planner.custom_courses if c.code != code]
        self.save_planner(semester_id, planner)

    def save_timetable(self, semester_id: str, timetable: SavedTimetable) -> None:
        """내 시간표를 저장한다(같은 id면 바꾼다)."""
        planner = self.planner(semester_id)
        others = [t for t in planner.timetables if t.id != timetable.id]
        position = next((i for i, t in enumerate(planner.timetables) if t.id == timetable.id), len(others))
        planner.timetables = others[:position] + [timetable] + others[position:]
        self.save_planner(semester_id, planner)

    def delete_timetable(self, semester_id: str, timetable_id: str) -> None:
        """내 시간표를 지운다."""
        planner = self.planner(semester_id)
        planner.timetables = [t for t in planner.timetables if t.id != timetable_id]
        self.save_planner(semester_id, planner)

    def save_events(self, semester_id: str, events: Sequence[Event]) -> None:
        """일정 목록을 저장한다."""
        planner = self.planner(semester_id)
        planner.events = list(events)
        self.save_planner(semester_id, planner)

    # -- 평점 기록 ----------------------------------------------------------

    def gpa_records(self) -> tuple[list[GradeRecord], list[str]]:
        """평점 계산기 기록과 읽지 못한 줄 안내."""
        data = _read_json(self.root / config.GPA_FILE)
        items = data.get("records") if isinstance(data, dict) else None
        records, problems = [], []
        for item in items if isinstance(items, list) else []:
            try:
                records.append(record_from_dict(item if isinstance(item, dict) else {}))
            except ValueError as error:
                problems.append(f"성적 기록 하나를 읽지 못했습니다: {error}")
        return records, problems

    def save_gpa_records(self, records: Sequence[GradeRecord]) -> None:
        """평점 계산기 기록을 저장한다."""
        _write_json(self.root / config.GPA_FILE, {"records": [r.to_dict() for r in records]})
