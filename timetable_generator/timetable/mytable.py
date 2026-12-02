"""내 시간표: 강좌 스냅숏, 직접 추가한 강좌, 저장한 시간표 되살리기, 과목 추가·교체 후보, 공유 코드.

Streamlit과 무관한 순수 함수라 테스트할 수 있다.

- 스냅숏: 강좌를 JSON으로 저장할 수 있는 사전으로 바꾼 것. 저장한 시간표·공유 코드에 쓴다.
  다시 읽을 때 현재 학기 데이터에 같은 (과목코드, 분반)이 있으면 그 강좌를 쓰고, 강의시간·강의실이
  바뀌었으면 알려 준다(정정본을 올린 경우).
- 공유 코드: 스냅숏 JSON → zlib → base64url. 받은 코드는 믿을 수 없는 입력이라 크기·형식을 모두 검사한다.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import uuid
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import parse_qs, urlparse

from timetable import config
from timetable.config import DEFAULT_PERIOD_SCHEDULE, PeriodSchedule
from timetable.loader import normalize_category
from timetable.models import Category, Course, Slot, TimeStatus, slot_bit, slots_to_mask
from timetable.parser import format_slots

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_CUSTOM_CODE = re.compile(rf"^{re.escape(config.CUSTOM_CODE_PREFIX)}(\d+)$")
KIND_SECTION = "분반 변경"
KIND_COURSE = "과목 변경"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def clean_text(value: object, limit: int = config.TEXT_FIELD_MAX) -> str:
    """저장·공유용 글자: 문자열·숫자만 받고, 제어 문자를 지우고, 길이를 자른다."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    return " ".join(_CONTROL.sub(" ", str(value)).split())[:limit]


# ---------------------------------------------------------------------------
# 스냅숏
# ---------------------------------------------------------------------------


def clash_mask_for(slots: Iterable[Slot], schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE) -> int:
    """실제 시각이 겹치는 같은 요일 교시까지 넓힌 충돌 마스크(parser.build_courses와 같은 규칙)."""
    mask = 0
    for day, period in slots:
        for other in schedule.overlapping(day, period):
            mask |= 1 << slot_bit(day, other)
    return mask


def course_to_dict(course: Course) -> dict[str, Any]:
    """강좌 → 저장용 사전(스냅숏)."""
    return {
        "code": course.code,
        "section": course.section,
        "name": course.name,
        "credits": course.credits,
        "category": course.category.value,
        "category_raw": course.category_raw,
        "dept": course.dept,
        "professor": course.professor,
        "room": course.room,
        "slots": [list(slot) for slot in sorted(course.slots)],
        "status": course.time_status.name,
        "remote": course.remote,
        "campus": course.campus,
        "area": course.area,
        "grade": sorted(course.grade),
        "source": course.source,
    }


def _slot(item: object) -> Slot:
    if not isinstance(item, (list, tuple)) or len(item) != len(("요일", "교시")):
        raise ValueError(f"수업 칸 형식이 잘못됐습니다: {item!r}")
    day, period = item
    if isinstance(day, bool) or isinstance(period, bool) or not isinstance(day, int) or not isinstance(period, int):
        raise ValueError(f"수업 칸 형식이 잘못됐습니다: {item!r}")
    if not 0 <= day < len(config.DAYS) or not config.MIN_PERIOD <= period <= config.MAX_PERIOD:
        raise ValueError(f"수업 칸 범위를 벗어났습니다: {item!r}")
    return (day, period)


def _credits(value: object, limit: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"학점 형식이 잘못됐습니다: {value!r}")
    if not 0 <= float(value) <= limit:
        raise ValueError(f"학점 범위를 벗어났습니다: {value!r}")
    return float(value)


def course_from_dict(data: Mapping[str, Any], schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE) -> Course:
    """스냅숏 → 강좌. 저장 파일·공유 코드에서 오므로 형식을 검사한다.

    Raises:
        ValueError: 필수 값이 없거나 형식·범위가 틀릴 때.
    """
    if not isinstance(data, Mapping):
        raise ValueError("강좌 정보 형식이 잘못됐습니다.")
    code, name = clean_text(data.get("code")), clean_text(data.get("name"))
    if not code or not name:
        raise ValueError("과목코드와 과목명이 필요합니다.")
    raw_slots = data.get("slots") or []
    if not isinstance(raw_slots, (list, tuple)):
        raise ValueError("수업 칸 형식이 잘못됐습니다.")
    slots = frozenset(_slot(item) for item in raw_slots)
    status_name = data.get("status")
    status = TimeStatus[status_name] if isinstance(status_name, str) and status_name in TimeStatus.__members__ else None
    if slots:
        status = TimeStatus.SCHEDULED
    elif status in (None, TimeStatus.SCHEDULED):
        status = TimeStatus.EMPTY
    category_raw = clean_text(data.get("category_raw"))
    category_value = data.get("category")
    if category_value in {c.value for c in Category}:
        category = Category(category_value)
    else:
        category = normalize_category(category_raw)[0]
    raw_grade = data.get("grade") or []
    grade = frozenset(
        g for g in (raw_grade if isinstance(raw_grade, (list, tuple)) else [])
        if isinstance(g, int) and not isinstance(g, bool) and 0 <= g <= config.GRADE_MAX
    )
    return Course(
        code=code,
        section=clean_text(data.get("section")) or config.CUSTOM_SECTION,
        name=name,
        credits=_credits(data.get("credits", 0), config.COURSE_MAX_CREDITS),
        category=category,
        category_raw=category_raw,
        dept=clean_text(data.get("dept")),
        grade=grade,
        professor=clean_text(data.get("professor")),
        slots=slots,
        time_mask=slots_to_mask(slots),
        is_online=status is not TimeStatus.SCHEDULED,
        raw_time=format_slots(slots) or status.value,
        room=clean_text(data.get("room")),
        time_status=status,
        remote=bool(data.get("remote")) or status is TimeStatus.ONLINE,
        campus=clean_text(data.get("campus")),
        conflict_mask=clash_mask_for(slots, schedule),
        source=clean_text(data.get("source")),
        area=clean_text(data.get("area")),
    )


# ---------------------------------------------------------------------------
# 직접 추가한 강좌
# ---------------------------------------------------------------------------


def is_custom(course: Course) -> bool:
    """직접 추가한 강좌인지."""
    return course.source == config.CUSTOM_SOURCE


def next_custom_code(existing_codes: Iterable[str]) -> str:
    """비어 있는 가장 작은 '직접NNN' 코드."""
    used = {int(m.group(1)) for code in existing_codes if (m := _CUSTOM_CODE.match(code))}
    number = 1
    while number in used:
        number += 1
    return f"{config.CUSTOM_CODE_PREFIX}{number:0{config.CUSTOM_CODE_DIGITS}d}"


def make_custom_course(
    code: str,
    name: str,
    credits: float,
    category_raw: str,
    slots: Iterable[Slot],
    room: str = "",
    professor: str = "",
    remote: bool = False,
    schedule: PeriodSchedule = DEFAULT_PERIOD_SCHEDULE,
) -> Course:
    """엑셀에 없는 강좌를 직접 만든다. 수업 칸이 없으면 원격(remote) 또는 시간 없음.

    Raises:
        ValueError: 과목명이 비었거나 학점·수업 칸이 범위를 벗어날 때.
    """
    name = clean_text(name)
    if not name:
        raise ValueError("과목명을 입력해 주세요.")
    credits = _credits(credits, config.CUSTOM_MAX_CREDITS)
    slot_set = frozenset(_slot(slot) for slot in slots)
    if slot_set:
        status = TimeStatus.SCHEDULED
    else:
        status = TimeStatus.ONLINE if remote else TimeStatus.EMPTY
    category_raw = clean_text(category_raw)
    return Course(
        code=code,
        section=config.CUSTOM_SECTION,
        name=name,
        credits=credits,
        category=normalize_category(category_raw)[0],
        category_raw=category_raw,
        dept="",
        grade=frozenset(),
        professor=clean_text(professor),
        slots=slot_set,
        time_mask=slots_to_mask(slot_set),
        is_online=status is not TimeStatus.SCHEDULED,
        raw_time=format_slots(slot_set) or status.value,
        room=clean_text(room),
        time_status=status,
        remote=remote or status is TimeStatus.ONLINE,
        conflict_mask=clash_mask_for(slot_set, schedule),
        source=config.CUSTOM_SOURCE,
    )


# ---------------------------------------------------------------------------
# 저장한 시간표
# ---------------------------------------------------------------------------


@dataclass
class SavedTimetable:
    """저장한 내 시간표 하나(강좌는 스냅숏으로 보관)."""

    id: str
    name: str
    courses: list[dict[str, Any]] = field(default_factory=list)
    memo: str = ""
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def new(cls, name: str, courses: Sequence[Course], memo: str = "") -> "SavedTimetable":
        """새 시간표."""
        now = _now()
        return cls(uuid.uuid4().hex[:12], clean_text(name) or config.TIMETABLE_NAME_PREFIX,
                   [course_to_dict(c) for c in courses], clean_text(memo), now, now)

    def with_courses(self, courses: Sequence[Course], name: str | None = None) -> "SavedTimetable":
        """강좌(와 이름)를 바꾼 사본."""
        return SavedTimetable(
            self.id, clean_text(name) if name is not None else self.name,
            [course_to_dict(c) for c in courses], self.memo, self.created_at, _now(),
        )

    def to_dict(self) -> dict[str, Any]:
        """저장용 사전."""
        return {
            "id": self.id, "name": self.name, "courses": self.courses, "memo": self.memo,
            "created_at": self.created_at, "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SavedTimetable":
        """저장 파일 → 시간표. 강좌 스냅숏은 읽을 때(resolve_courses) 검사한다."""
        courses = data.get("courses") if isinstance(data.get("courses"), list) else []
        return cls(
            clean_text(data.get("id")) or uuid.uuid4().hex[:12],
            clean_text(data.get("name")) or config.TIMETABLE_NAME_PREFIX,
            [c for c in courses if isinstance(c, dict)],
            clean_text(data.get("memo")),
            clean_text(data.get("created_at")),
            clean_text(data.get("updated_at")),
        )


def default_timetable_name(existing: Iterable[str]) -> str:
    """'시간표 A', '시간표 B', … 중 아직 없는 이름."""
    names = set(existing)
    for index in range(26 * 26):
        letter = chr(ord("A") + index % 26) * (index // 26 + 1)
        candidate = f"{config.TIMETABLE_NAME_PREFIX} {letter}"
        if candidate not in names:
            return candidate
    return f"{config.TIMETABLE_NAME_PREFIX} {len(names) + 1}"


def resolve_courses(
    snapshots: Sequence[Mapping[str, Any]], catalog: Mapping[tuple[str, str], Course]
) -> tuple[list[Course], list[str]]:
    """저장한 스냅숏을 현재 학기 데이터로 되살린다.

    Returns:
        (강좌 목록, 안내 문구). 학기 데이터에 같은 (과목코드, 분반)이 있으면 그 강좌를 쓰고
        강의시간·강의실이 바뀌었으면 알린다. 없으면 저장할 때의 정보로 보여 주고 알린다.
        형식이 깨진 스냅숏은 건너뛰고 알린다.
    """
    courses: list[Course] = []
    notes: list[str] = []
    seen: set[tuple[str, str]] = set()
    for snapshot in snapshots:
        try:
            stored = course_from_dict(snapshot)
        except ValueError as error:
            notes.append(f"읽지 못한 과목을 건너뛰었습니다: {error}")
            continue
        if stored.key in seen:
            continue
        seen.add(stored.key)
        current = catalog.get(stored.key)
        if current is None:
            courses.append(stored)
            where = "직접 추가 목록" if is_custom(stored) else "지금 학기 데이터"
            notes.append(f"{stored.name}({stored.code}-{stored.section}): {where}에 없어 저장할 때의 정보로 보여 줍니다.")
            continue
        courses.append(current)
        before, after = format_slots(stored.slots) or stored.time_status.value, format_slots(current.slots) or current.time_status.value
        if before != after:
            notes.append(f"{current.name}({current.code}-{current.section}): 강의시간이 바뀌었습니다 ({before} → {after}).")
        elif stored.room and current.room and stored.room != current.room:
            notes.append(f"{current.name}({current.code}-{current.section}): 강의실이 바뀌었습니다 ({stored.room} → {current.room}).")
    return courses, notes


# ---------------------------------------------------------------------------
# 과목 추가·교체·빼기
# ---------------------------------------------------------------------------


def is_ocu(course: Course) -> bool:
    """타대학(OCU) 과목인지."""
    return course.name.startswith(config.OCU_NAME_PREFIX)


def find_conflicts(courses: Sequence[Course], candidate: Course) -> list[Course]:
    """candidate와 시간이 겹치거나 과목코드가 같은 강좌."""
    return [
        c for c in courses
        if c.key != candidate.key and (c.code == candidate.code or c.conflicts_with(candidate) or candidate.conflicts_with(c))
    ]


def addable_courses(
    current: Sequence[Course], catalog: Iterable[Course], max_credits: float | None = None
) -> list[Course]:
    """지금 시간표에 더 넣을 수 있는 강좌: 시간이 겹치지 않고, 같은 과목이 없고, (주면) 학점 상한 안.

    타대학(OCU)은 학기당 1과목이라 이미 있으면 다른 OCU는 뺀다.
    """
    codes = {c.code for c in current}
    mask = clash = 0
    for course in current:
        mask |= course.time_mask
        clash |= course.clash_mask
    credits = sum(c.credits for c in current)
    has_ocu = any(is_ocu(c) for c in current)
    result = []
    for course in catalog:
        if course.code in codes or course.clash_mask & mask or course.time_mask & clash:
            continue
        if max_credits is not None and credits + course.credits > max_credits:
            continue
        if has_ocu and is_ocu(course):
            continue
        result.append(course)
    return result


@dataclass(frozen=True)
class SwapOption:
    """교체 후보 하나."""

    course: Course
    kind: str  # KIND_SECTION(같은 과목 다른 분반) / KIND_COURSE(다른 과목)


def swap_options(
    current: Sequence[Course], target: Course, catalog: Iterable[Course], max_credits: float | None = None
) -> list[SwapOption]:
    """target을 빼면 그 자리에 넣을 수 있는 강좌. 같은 과목의 다른 분반을 앞에 둔다."""
    rest = [c for c in current if c.key != target.key]
    options = [
        SwapOption(course, KIND_SECTION if course.code == target.code else KIND_COURSE)
        for course in addable_courses(rest, catalog, max_credits)
        if course.key != target.key
    ]
    options.sort(key=lambda o: (o.kind != KIND_SECTION, o.course.name, o.course.section))
    return options


def _clash_message(course: Course, clashes: Sequence[Course]) -> str:
    """더할 수 없는 이유: 같은 과목의 다른 분반이면 그렇게, 아니면 무엇과 시간이 겹치는지."""
    same = [c for c in clashes if c.code == course.code]
    if same:
        return f"{course.name} {course.section}반: 같은 과목의 {same[0].section}반이 이미 있습니다(분반은 하나만)."
    names = ", ".join(f"{c.name}({format_slots(c.slots) or c.time_status.value})" for c in clashes)
    return f"{course.name}은(는) {names}와(과) 겹칩니다."


def add_courses(current: Sequence[Course], new: Iterable[Course]) -> list[Course]:
    """강좌를 더한다.

    Raises:
        ValueError: 시간이 겹치거나 같은 과목이 이미 있을 때(무엇과 겹치는지 알려 줌).
    """
    result = list(current)
    for course in new:
        if any(c.key == course.key for c in result):
            continue
        clashes = find_conflicts(result, course)
        if clashes:
            raise ValueError(_clash_message(course, clashes))
        result.append(course)
    return result


@dataclass(frozen=True)
class AdditionCheck:
    """여러 강좌를 한꺼번에 더하기 전 검사 결과.

    Attributes:
        ok: 고른 순서대로 더해도 되는 강좌(앞에서 받은 강좌와도 겹치지 않음).
        skipped: 더하면 안 되는 강좌와 이유.
        total: 지금 시간표에 ok를 더한 총 학점.
    """

    ok: tuple[Course, ...]
    skipped: tuple[tuple[Course, str], ...]
    total: float

    @property
    def clean(self) -> bool:
        """고른 강좌를 모두 더할 수 있는지."""
        return not self.skipped


def check_additions(
    current: Sequence[Course], picked: Iterable[Course], max_credits: float | None = None
) -> AdditionCheck:
    """고른 강좌를 차례로 검사한다: 이미 있음, 같은 과목 다른 분반(시간표 안·고른 것끼리), 시간 겹침,
    타대학(OCU) 학기당 1과목, 학점 상한. 문제없는 강좌만 ok에 모은다."""
    accepted = list(current)
    total = sum(c.credits for c in current)
    ok: list[Course] = []
    skipped: list[tuple[Course, str]] = []
    for course in picked:
        if any(c.key == course.key for c in accepted):
            if not any(c.key == course.key for c in ok):
                skipped.append((course, "이미 시간표에 있습니다."))
            continue
        same = next((c for c in accepted if c.code == course.code), None)
        if same is not None:
            where = "함께 고른" if same in ok else "시간표에 있는"
            skipped.append((course, f"같은 과목의 {same.section}반과 겹칩니다({where} 분반, 분반은 하나만)."))
            continue
        clashes = [c for c in accepted if c.conflicts_with(course) or course.conflicts_with(c)]
        if clashes:
            names = ", ".join(f"{c.name}({format_slots(c.slots) or c.time_status.value})" for c in clashes)
            skipped.append((course, f"{names}와(과) 시간이 겹칩니다."))
            continue
        if is_ocu(course) and any(is_ocu(c) for c in accepted):
            skipped.append((course, f"타대학(OCU) 과목은 학기당 1과목({config.REG_OCU_MAX_CREDITS:g}학점)까지입니다."))
            continue
        if max_credits is not None and total + course.credits > max_credits:
            skipped.append((course, f"학점 상한 {max_credits:g}학점을 넘습니다(지금까지 {total:g}학점 + {course.credits:g}학점)."))
            continue
        accepted.append(course)
        ok.append(course)
        total += course.credits
    return AdditionCheck(tuple(ok), tuple(skipped), total)


def pick_key(course: Course) -> str:
    """담은 과목 목록에 쓰는 강좌 키 "과목코드|분반"."""
    return f"{course.code}|{course.section}"


def update_picks(
    picks: Sequence[str], shown: Sequence[str], previous: Iterable[int], current: Iterable[int]
) -> list[str]:
    """표의 체크가 바뀐 만큼만 담은 목록을 고친다(검색어를 바꿔 표가 달라져도 담은 강좌는 남는다).

    Args:
        picks: 지금까지 담은 키(순서 유지).
        shown: 표의 행 순서대로 강좌 키.
        previous: 바뀌기 전 체크한 행 번호.
        current: 지금 체크한 행 번호.
    """
    before = {shown[i] for i in previous if 0 <= i < len(shown)}
    after = {shown[i] for i in current if 0 <= i < len(shown)}
    result = [key for key in picks if not (key in before and key not in after)]
    for index in sorted({i for i in current if 0 <= i < len(shown)}):
        key = shown[index]
        if key not in before and key not in result:
            result.append(key)
    return result


def remove_courses(current: Sequence[Course], keys: Iterable[tuple[str, str]]) -> list[Course]:
    """강좌를 뺀다."""
    drop = set(keys)
    return [c for c in current if c.key not in drop]


def swap_course(current: Sequence[Course], old_key: tuple[str, str], new: Course) -> list[Course]:
    """old_key 강좌를 new로 바꾼다(겹치면 ValueError)."""
    return add_courses(remove_courses(current, [old_key]), [new])


@dataclass(frozen=True)
class CreditSummary:
    """학점 합계(학점 계산)."""

    total: float
    major: float
    general: float
    other: float
    count: int
    unscheduled: int


def credit_summary(courses: Sequence[Course]) -> CreditSummary:
    """시간표의 학점을 전공·교양·기타로 나눠 더한다."""
    def total(category: Category) -> float:
        return sum(c.credits for c in courses if c.category is category)

    return CreditSummary(
        sum(c.credits for c in courses), total(Category.MAJOR), total(Category.GENERAL), total(Category.OTHER),
        len(courses), sum(1 for c in courses if c.is_online),
    )


# ---------------------------------------------------------------------------
# 공유 코드
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SharedTimetable:
    """공유 코드·공유 파일에서 읽은 시간표."""

    name: str
    semester: str
    courses: tuple[Course, ...]


_SHARE_FIELDS = ("code", "section", "name", "credits", "category", "category_raw", "professor", "room",
                 "slots", "status", "remote", "area")


def share_payload(name: str, semester_label: str, courses: Sequence[Course]) -> dict[str, Any]:
    """공유할 내용(교수·강의실 등 시간표에 보이는 정보만)."""
    return {
        "v": config.SHARE_VERSION,
        "name": clean_text(name),
        "semester": clean_text(semester_label),
        "courses": [{k: course_to_dict(c)[k] for k in _SHARE_FIELDS} for c in courses],
    }


def encode_share(name: str, semester_label: str, courses: Sequence[Course]) -> str:
    """공유 코드(링크에도 넣을 수 있는 글자)."""
    raw = json.dumps(share_payload(name, semester_label, courses), ensure_ascii=False, separators=(",", ":"))
    packed = zlib.compress(raw.encode("utf-8"), config.SHARE_ZLIB_LEVEL)
    return base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")


def share_file_bytes(name: str, semester_label: str, courses: Sequence[Course]) -> bytes:
    """공유 파일(.json) 내용."""
    payload = share_payload(name, semester_label, courses)
    return json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")


def _payload_from_code(code: str) -> bytes:
    if config.SHARE_QUERY_PARAM + "=" in code:  # 링크를 통째로 붙여 넣은 경우
        values = parse_qs(urlparse(code).query).get(config.SHARE_QUERY_PARAM) or parse_qs(code.split("?", 1)[-1]).get(
            config.SHARE_QUERY_PARAM
        )
        if not values:
            raise ValueError("링크에서 공유 코드를 찾지 못했습니다.")
        code = values[0]
    code = "".join(code.split())
    if len(code) > config.SHARE_MAX_CODE_LENGTH:
        raise ValueError("공유 코드가 너무 깁니다.")
    try:
        packed = base64.urlsafe_b64decode(code + "=" * (-len(code) % 4))
        inflater = zlib.decompressobj()
        raw = inflater.decompress(packed, config.SHARE_MAX_JSON_BYTES + 1)
    except (binascii.Error, ValueError, zlib.error) as error:
        raise ValueError("공유 코드 형식이 아닙니다.") from error
    if len(raw) > config.SHARE_MAX_JSON_BYTES or inflater.unconsumed_tail:
        raise ValueError("공유 코드가 너무 큽니다.")
    return raw


def decode_share(data: str | bytes) -> SharedTimetable:
    """공유 코드(글자)·공유 링크·공유 파일(bytes) → 시간표.

    Raises:
        ValueError: 형식이 틀리거나 너무 크거나 강좌 정보가 잘못됐을 때.
    """
    if isinstance(data, bytes):
        if len(data) > config.SHARE_MAX_JSON_BYTES:
            raise ValueError("공유 파일이 너무 큽니다.")
        raw = data
    else:
        text = data.strip()
        if not text:
            raise ValueError("공유 코드를 붙여 넣어 주세요.")
        raw = text.encode("utf-8") if text.startswith("{") else _payload_from_code(text)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("공유 내용을 읽지 못했습니다.") from error
    if not isinstance(payload, dict) or payload.get("v") != config.SHARE_VERSION:
        raise ValueError("이 프로그램의 공유 코드가 아니거나 버전이 다릅니다.")
    items = payload.get("courses")
    if not isinstance(items, list) or len(items) > config.SHARE_MAX_COURSES:
        raise ValueError("공유된 강좌 목록이 잘못됐습니다.")
    courses: dict[tuple[str, str], Course] = {}
    for item in items:
        course = course_from_dict(item)
        courses.setdefault(course.key, course)
    return SharedTimetable(
        clean_text(payload.get("name")) or "공유받은 시간표", clean_text(payload.get("semester")),
        tuple(courses.values()),
    )
