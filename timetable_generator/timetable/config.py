"""시간표 생성기 전역 설정.

컬럼 매핑, 교시 시각표, 정규화 규칙, mock 데이터 파라미터 등 코드 곳곳에서 쓰는
상수를 이 모듈에 모은다. 다른 모듈은 숫자/문자열 리터럴 대신 여기 값을 참조한다.

[가정] 표시가 붙은 항목은 실제 포털 엑셀을 받기 전까지의 가정값이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final, Mapping

# ---------------------------------------------------------------------------
# 1. 요일 / 교시
# ---------------------------------------------------------------------------

#: 요일 순서. 인덱스가 곧 day_index 이며 time_mask 비트 배치에 쓰인다.
DAYS: Final[tuple[str, ...]] = ("월", "화", "수", "목", "금", "토", "일")

#: 주간 교시 수 [가정] 1~9교시 = 주간(mock 생성에만 사용). 실제 데이터는 '주야 구분' 컬럼을 쓴다.
DAY_PERIOD_COUNT: Final[int] = 9

#: 야간 교시 문자 표기 → 교시 번호 [가정] A=10교시(18:00)부터 연속.
#: 실제 포털(G1) 데이터는 10~15교시를 숫자로 적으므로 이 표기는 다른 형식 대비용이다.
NIGHT_PERIOD_LABELS: Final[Mapping[str, int]] = MappingProxyType(
    {"A": 10, "B": 11, "C": 12, "D": 13}
)

#: 지원하는 교시 범위. 실제 데이터에 0교시(예: "토0 토1 토2")와 15교시까지 있다.
MIN_PERIOD: Final[int] = 0
MAX_PERIOD: Final[int] = 15

#: 하루 교시 칸 수. time_mask 비트 위치 = day_index * PERIODS_PER_DAY + (period - MIN_PERIOD).
#: MIN_PERIOD=1이면 요구사항의 day_index * MAX_PERIOD + (period - 1)과 같다.
#: 0교시가 있으면 원래 식은 (월, 0교시)가 전날 마지막 교시 비트와 겹치므로 일반화했다.
PERIODS_PER_DAY: Final[int] = MAX_PERIOD - MIN_PERIOD + 1

MINUTES_PER_HOUR: Final[int] = 60


def hhmm_to_minutes(text: str) -> int:
    """"HH:MM" 문자열을 자정 기준 분(minute)으로 바꾼다."""
    hours, minutes = text.split(":")
    return int(hours) * MINUTES_PER_HOUR + int(minutes)


def minutes_to_hhmm(total: int) -> str:
    """자정 기준 분(minute)을 "HH:MM" 문자열로 바꾼다."""
    return f"{total // MINUTES_PER_HOUR:02d}:{total % MINUTES_PER_HOUR:02d}"


PeriodTimes = Mapping[int, tuple[str, str]]
"""교시 → ("HH:MM" 시작, "HH:MM" 끝)."""


@dataclass(frozen=True)
class PeriodSchedule:
    """교시별 시작/종료 시각표.

    ``times``에 적힌 교시는 그 시각을, 없는 교시는 ``first_period_start``(1교시 시작)부터
    ``class_minutes`` 수업 + ``break_minutes`` 휴식 간격으로 계산한다. ``day_times``는 요일별
    예외(예: 토요일 야간 교시는 오후에 열림)다. 같은 요일 안에서 서로 다른 교시의 실제 시각이
    겹칠 수 있으므로(토 5교시 13:00-13:50과 토 10교시 13:00-13:45) 시간 충돌은 ``overlapping``으로
    판정한다.
    """

    first_period_start: str = "09:00"  # 1교시 시작
    class_minutes: int = 50
    break_minutes: int = 10
    min_period: int = MIN_PERIOD
    max_period: int = MAX_PERIOD
    times: PeriodTimes = field(default_factory=dict)
    day_times: Mapping[int, PeriodTimes] = field(default_factory=dict)

    def interval(self, period: int, day: int | None = None) -> tuple[int, int]:
        """``period`` 교시의 (시작, 끝) 시각(자정 기준 분). ``day``를 주면 요일별 예외를 쓴다."""
        if day is not None and period in self.day_times.get(day, {}):
            start, end = self.day_times[day][period]
            return hhmm_to_minutes(start), hhmm_to_minutes(end)
        if period in self.times:
            start, end = self.times[period]
            return hhmm_to_minutes(start), hhmm_to_minutes(end)
        step = self.class_minutes + self.break_minutes
        start_minutes = hhmm_to_minutes(self.first_period_start) + (period - 1) * step
        return start_minutes, start_minutes + self.class_minutes

    def start_minutes(self, period: int, day: int | None = None) -> int:
        """``period`` 교시의 시작 시각(분)."""
        return self.interval(period, day)[0]

    def end_minutes(self, period: int, day: int | None = None) -> int:
        """``period`` 교시의 수업 종료 시각(분)."""
        return self.interval(period, day)[1]

    def periods(self) -> range:
        """지원하는 교시 번호 범위(min_period..max_period)."""
        return range(self.min_period, self.max_period + 1)

    def periods_overlapping(self, start: int, end: int, day: int | None = None) -> list[int]:
        """[start, end) 시각(분)과 조금이라도 겹치는 교시 목록.

        교시 경계와 맞지 않는 시각(예: 10:30~11:45)은 겹치는 교시를 모두 차지한 것으로 본다
        (충돌 검사에서 놓치지 않는 보수적 규칙).
        """
        found = []
        for period in self.periods():
            p_start, p_end = self.interval(period, day)
            if p_start < end and p_end > start:
                found.append(period)
        return found

    def overlapping(self, day: int, period: int) -> list[int]:
        """같은 요일에서 ``period`` 교시와 실제 시각이 겹치는 교시(자기 자신 포함)."""
        return self.periods_overlapping(*self.interval(period, day), day)

    def label(self, period: int, day: int | None = None) -> str:
        """교시 표시용 문자열. 예: ``"1교시 09:00-09:50"``."""
        start, end = self.interval(period, day)
        return f"{period}교시 {minutes_to_hhmm(start)}-{minutes_to_hhmm(end)}"


#: 국립공주대학교 2026학년도 2학기 수강신청 안내문 'XIII. 강의시간' 표.
#: 0~9교시: 50분 수업 + 10분 휴식(08:00부터). 10~14교시(야간): 45분 수업 + 5분 휴식(18:00부터).
#: 15교시는 표에 없어 같은 간격으로 이어 붙였다 [추정].
KNU_PERIOD_TIMES: Final[PeriodTimes] = MappingProxyType(
    {
        0: ("08:00", "08:50"), 1: ("09:00", "09:50"), 2: ("10:00", "10:50"), 3: ("11:00", "11:50"),
        4: ("12:00", "12:50"), 5: ("13:00", "13:50"), 6: ("14:00", "14:50"), 7: ("15:00", "15:50"),
        8: ("16:00", "16:50"), 9: ("17:00", "17:50"),
        10: ("18:00", "18:45"), 11: ("18:50", "19:35"), 12: ("19:40", "20:25"), 13: ("20:30", "21:15"),
        14: ("21:20", "22:05"), 15: ("22:10", "22:55"),
    }
)
#: 같은 안내문: 토요일 야간 교시(10~14교시)는 13:00부터 45분 수업 + 5분 휴식. 15교시는 [추정].
KNU_SATURDAY_NIGHT_TIMES: Final[PeriodTimes] = MappingProxyType(
    {
        10: ("13:00", "13:45"), 11: ("13:50", "14:35"), 12: ("14:40", "15:25"), 13: ("15:30", "16:15"),
        14: ("16:20", "17:05"), 15: ("17:10", "17:55"),
    }
)
SATURDAY_INDEX: Final[int] = DAYS.index("토")

DEFAULT_PERIOD_SCHEDULE: Final[PeriodSchedule] = PeriodSchedule(
    times=KNU_PERIOD_TIMES, day_times=MappingProxyType({SATURDAY_INDEX: KNU_SATURDAY_NIGHT_TIMES})
)

# ---------------------------------------------------------------------------
# 2. 표준 필드와 컬럼 매핑
# ---------------------------------------------------------------------------

#: 표준 필드 키(코드 내부 이름) 순서.
STANDARD_FIELDS: Final[tuple[str, ...]] = (
    "code",
    "section",
    "name",
    "credits",
    "category",
    "dept",
    "grade",
    "professor",
    "time",
    "room",
    "delivery",
    "online_flag",
    "campus",
    "day_night",
    "curriculum",
    "notes",
)

#: 표준 필드의 한글 표시명.
FIELD_LABELS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "code": "과목코드",
        "section": "분반",
        "name": "과목명",
        "credits": "학점",
        "category": "이수구분",
        "dept": "개설학과",
        "grade": "대상학년",
        "professor": "교수",
        "time": "강의시간",
        "room": "강의실",
        "delivery": "수업방식",
        "online_flag": "원격강의(Y/N)",
        "campus": "캠퍼스",
        "day_night": "주야구분",
        "curriculum": "교육과정구분",
        "notes": "수강참고사항",
    }
)

#: 반드시 매핑되어야 하는 필드. 나머지는 없으면 기본값으로 채운다.
REQUIRED_FIELDS: Final[tuple[str, ...]] = ("code", "name", "credits", "time")

#: 표준 필드별 동의어. 앞에 있을수록 우선한다(동점일 때 tie-break).
#: 비교 전 normalize_header()로 공백 제거, 소문자화, 전각→반각(NFKC) 처리한다.
COLUMN_SYNONYMS: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "code": (
            "과목코드", "학수번호", "교과목번호", "교과목코드", "과목번호",
            "학정번호", "학수코드", "강좌코드", "coursecode", "course code", "code",
        ),
        "section": (
            "분반", "분반번호", "분반코드", "강좌분반", "반", "section", "sec",
        ),
        "name": (
            "과목명", "교과목명", "강좌명", "강의명", "교과목", "과목",
            "coursename", "course name", "title", "name",
        ),
        "credits": (
            "학점", "이수학점", "학점수", "학점-이론-실습", "학-이-실", "학-강-실",
            "credit", "credits",
        ),
        "category": (
            "이수구분", "이수구분명", "과목구분", "교과구분", "이수", "구분",
            "category", "type",
        ),
        "dept": (
            "개설학과", "개설전공", "개설학부", "주관학과", "개설학과전공",
            "학과", "전공", "소속", "department", "dept",
        ),
        "grade": (
            "대상학년", "학년", "수강학년", "개설학년", "권장학년", "grade", "year",
        ),
        "professor": (
            "교수", "교수명", "담당교수", "담당교원", "강의교수", "교강사",
            "교원명", "강사", "professor", "instructor",
        ),
        "time": (
            "강의시간", "수업시간", "요일및시간", "요일/시간", "요일및교시",
            "요일/교시", "강의시간/강의실", "강의시간표", "시간표", "시간",
            "time", "schedule",
        ),
        "room": (
            "강의실", "강의장소", "장소", "호실", "강의실호실", "room", "classroom",
        ),
        "delivery": (
            "수업방식", "강의방식", "수업형태", "강의형태", "수업유형", "강의유형",
            "수업방법", "delivery", "mode",
        ),
        # Y/N 표시 컬럼(값이 FLAG_TRUE_VALUES면 원격 강의). 예: G1 포털의 "원격 강의".
        "online_flag": (
            "원격강의", "원격여부", "원격수업", "온라인강의", "이러닝", "online",
        ),
        "campus": (
            "개설캠퍼스", "캠퍼스", "강의캠퍼스", "소재지", "campus",
        ),
        "day_night": (
            "주야구분", "주야", "주/야", "주야간", "주야간구분", "daynight",
        ),
        "curriculum": (
            "교육과정구분", "교육과정", "교양영역구분", "교양영역", "영역구분", "영역",
            "curriculum",
        ),
        "notes": (
            "수강참고사항", "참고사항", "수강제한사항", "수강제한", "비고", "remark",
            "remarks", "note", "notes",
        ),
    }
)

#: 사용자가 직접 지정하는 매핑(표준필드 → 실제 컬럼명). 자동 탐지보다 우선한다.
#: 예: {"time": "강의시간(강의실)"}
COLUMN_MAPPING_OVERRIDES: Final[Mapping[str, str]] = MappingProxyType({})

#: 매칭 방식별 점수. 높을수록 우선.
MATCH_SCORE_OVERRIDE: Final[int] = 4
MATCH_SCORE_EXACT: Final[int] = 3
MATCH_SCORE_BASE: Final[int] = 2  # 괄호 안 내용을 지운 헤더가 동의어와 일치
MATCH_SCORE_PARTIAL: Final[int] = 1  # 헤더가 동의어를 포함

#: 부분 일치(포함) 판정에 쓸 동의어의 최소 길이. "반", "구분" 같은 짧은 말의 오탐 방지.
PARTIAL_MATCH_MIN_LEN: Final[int] = 3

#: 헤더 행을 찾기 위해 위에서부터 훑을 행 수(제목·조회조건 행이 위에 있을 수 있음).
HEADER_SCAN_ROWS: Final[int] = 15

#: 헤더 행으로 인정할 최소 동의어 일치 셀 수.
HEADER_MIN_MATCHES: Final[int] = 3

# ---------------------------------------------------------------------------
# 3. 값 정규화 규칙
# ---------------------------------------------------------------------------

#: 분반 컬럼이 없을 때 과목코드 셀에서 코드와 분반을 분리하는 패턴. 예: "CSE2010-01".
#: 코드 부분에 숫자가 하나 이상 있어야 한다("GED-101" 같은 코드를 잘못 쪼개지 않도록).
CODE_SECTION_PATTERN: Final[str] = (
    r"^(?P<code>[A-Za-z0-9]*\d[A-Za-z0-9]*)[-_ .](?P<section>\d{1,3})$"
)

#: 숫자 분반을 이 자릿수로 0 채움. 1 → "01". [가정]
SECTION_PAD_WIDTH: Final[int] = 2

#: 학점 셀에서 첫 숫자를 학점으로 읽는다. "3", "3.0", "3-3-0", "3(3)", "3학점" 모두 3.
CREDIT_PATTERN: Final[str] = r"(\d+(?:\.\d+)?)"

#: 대상학년이 '전체'임을 뜻하는 표기. 빈 값도 전체로 취급한다.
GRADE_ALL_TOKENS: Final[frozenset[str]] = frozenset(
    {"전체", "전학년", "공통", "전체학년", "all", "0", "-"}
)

#: 유효 학년 범위(포함). 5·6학년은 건축·약학 등 6년제 고려.
MIN_GRADE: Final[int] = 1
MAX_GRADE: Final[int] = 6

#: 이수구분 정규화 값(models.Category의 값과 동일한 문자열).
CATEGORY_MAJOR: Final[str] = "MAJOR"
CATEGORY_GENERAL: Final[str] = "GENERAL"
CATEGORY_OTHER: Final[str] = "OTHER"

#: 이수구분 원문(공백 제거) → 정규화 값. 정확히 일치하는 표기를 먼저 본다.
CATEGORY_EXACT: Final[Mapping[str, str]] = MappingProxyType(
    {
        # 전공
        "전필": CATEGORY_MAJOR, "전선": CATEGORY_MAJOR, "전기": CATEGORY_MAJOR,
        "전심": CATEGORY_MAJOR, "전공": CATEGORY_MAJOR, "전공필수": CATEGORY_MAJOR,
        "전공선택": CATEGORY_MAJOR, "전공기초": CATEGORY_MAJOR, "전공심화": CATEGORY_MAJOR,
        "전공핵심": CATEGORY_MAJOR, "복전": CATEGORY_MAJOR,
        # 교양
        "교필": CATEGORY_GENERAL, "교선": CATEGORY_GENERAL, "교양": CATEGORY_GENERAL,
        "교양필수": CATEGORY_GENERAL, "교양선택": CATEGORY_GENERAL,
        "기교": CATEGORY_GENERAL, "기초교양": CATEGORY_GENERAL,
        "핵교": CATEGORY_GENERAL, "핵심교양": CATEGORY_GENERAL,
        "균교": CATEGORY_GENERAL, "균형교양": CATEGORY_GENERAL,
        "일교": CATEGORY_GENERAL, "일반교양": CATEGORY_GENERAL,
        "공교": CATEGORY_GENERAL, "공통교양": CATEGORY_GENERAL,
        # 전공도 교양도 아닌 것 [가정]
        "일선": CATEGORY_OTHER, "일반선택": CATEGORY_OTHER,
        "자선": CATEGORY_OTHER, "자유선택": CATEGORY_OTHER,
        "교직": CATEGORY_OTHER, "교직이론": CATEGORY_OTHER,
        # 실제 포털(G1)에서 확인한 표기
        "교직과목": CATEGORY_OTHER, "일반교육학": CATEGORY_OTHER, "교육실습": CATEGORY_OTHER,
        "연계전공": CATEGORY_MAJOR, "복수전공선택": CATEGORY_MAJOR, "융합전공": CATEGORY_MAJOR,
        "부전공": CATEGORY_MAJOR,
    }
)

#: 정확 일치가 없을 때 앞에서부터 적용하는 (포함어, 정규화 값) 규칙.
CATEGORY_CONTAINS_RULES: Final[tuple[tuple[str, str], ...]] = (
    ("교직", CATEGORY_OTHER),
    ("교양", CATEGORY_GENERAL),
    ("전공", CATEGORY_MAJOR),
)

#: 포함 규칙도 없을 때 적용하는 (접두어, 정규화 값) 규칙. 예: "전탐" → MAJOR.
#: "교" 접두 규칙은 두지 않는다: 실제 데이터의 "교육실습"(교직)을 교양으로 잘못 분류했다.
CATEGORY_PREFIX_RULES: Final[tuple[tuple[str, str], ...]] = (
    ("전", CATEGORY_MAJOR),
)

#: 이수구분 컬럼이 없거나 값이 비었을 때의 정규화 값.
CATEGORY_DEFAULT: Final[str] = CATEGORY_OTHER

#: 수업방식 값에 이 단어가 있으면 원격 강의로 본다(소문자 비교).
ONLINE_DELIVERY_KEYWORDS: Final[tuple[str, ...]] = (
    "원격", "온라인", "비대면", "사이버", "이러닝", "e-러닝", "online", "remote",
)

#: 원격 키워드가 있어도 대면 시간이 있는 혼합형 표기(원격으로 보지 않음).
BLENDED_DELIVERY_KEYWORDS: Final[tuple[str, ...]] = ("혼합", "블렌디드", "blended", "hybrid")

#: Y/N 표시 컬럼에서 '예'로 볼 값(공백 제거·소문자 비교).
FLAG_TRUE_VALUES: Final[frozenset[str]] = frozenset(
    {"y", "yes", "o", "○", "●", "◎", "v", "√", "예", "1", "true", "t"}
)

#: 한 강좌가 여러 행에 나뉘어 있을 때 강의시간·강의실·교수를 합치는 구분자.
#: 같은 강의시간이 반복되면(공동 강의: 교수만 다른 행) 강의시간은 한 번만 남긴다.
MULTI_ROW_TIME_JOINER: Final[str] = " / "
MULTI_ROW_ROOM_JOINER: Final[str] = ", "
MULTI_ROW_PROFESSOR_JOINER: Final[str] = ", "

#: CSV를 열 때 차례로 시도할 글자 인코딩(엑셀 한글 CSV는 보통 CP949).
CSV_ENCODINGS: Final[tuple[str, ...]] = ("utf-8-sig", "cp949", "euc-kr")
#: .hwp(한글 바이너리)를 읽을 때 쓰는 선택 도구(pyhwp)의 명령과 시간 제한(초).
HWP5PROC_COMMAND: Final[str] = "hwp5proc"
HWP5PROC_TIMEOUT_SEC: Final[int] = 180
#: 9자리 '과목번호'(예: 200389702)는 앞 7자리가 과목코드, 뒤 2자리가 분반이다(국립공주대 학과 시간표).
CODE_SECTION_DIGITS_PATTERN: Final[str] = r"^(?P<code>\d{7})(?P<section>\d{2})$"

#: 표준 필드에 매핑되지 않은 컬럼도 행마다 extra 사전으로 보존한다(UI 상세 보기용).
KEEP_EXTRA_COLUMNS: Final[bool] = True

#: 문제 행 리포트에 원문 일부를 보여 줄 때의 최대 글자 수.
ISSUE_PREVIEW_CHARS: Final[int] = 40

# ---------------------------------------------------------------------------
# 3-1. 강의시간 파서
# ---------------------------------------------------------------------------

#: 요일 뒤에 붙어도 되는 접미사. "월요일 1,2교시".
DAY_SUFFIX: Final[str] = "요일"
#: 교시 숫자 뒤에 붙어도 되는 접미사. "1교시", "1-3교시".
PERIOD_SUFFIX: Final[str] = "교시"

#: 강의시간 문자열 전체가 이런 말뿐이면 '원격' (시간 없음, 충돌 검사 제외).
TIME_ONLINE_KEYWORDS: Final[tuple[str, ...]] = (
    "원격", "온라인", "비대면", "사이버", "이러닝", "e-러닝", "online", "cyber", "remote",
)
#: 강의시간 문자열 전체가 이런 말뿐이면 '미정'.
TIME_TBA_KEYWORDS: Final[tuple[str, ...]] = (
    "미정", "추후", "별도", "협의", "공지", "tba", "tbd", "없음",
)

# ---------------------------------------------------------------------------
# 4. mock 데이터
# ---------------------------------------------------------------------------

MOCK_SEED: Final[int] = 20260301
MOCK_SMALL_SIZE: Final[int] = 50
MOCK_LARGE_SIZE: Final[int] = 200
MOCK_SMALL_FILENAME: Final[str] = "mock_courses_50.xlsx"
MOCK_LARGE_FILENAME: Final[str] = "mock_courses_200.xlsx"

#: 시간 미정/원격 강좌 비율, 의도적으로 깨진 강의시간 비율, 야간 분반 비율.
MOCK_ONLINE_RATIO: Final[float] = 0.07
MOCK_MALFORMED_RATIO: Final[float] = 0.03
MOCK_NIGHT_RATIO: Final[float] = 0.05
MOCK_SATURDAY_RATIO: Final[float] = 0.02
#: 0교시를 쓰는 분반 비율(실제 데이터의 "토0 토1 토2" 같은 경우).
MOCK_EARLY_RATIO: Final[float] = 0.02
#: 그룹당 분반 수 후보와 가중치.
MOCK_SECTION_COUNTS: Final[tuple[int, ...]] = (1, 2, 3, 4)
MOCK_SECTION_WEIGHTS: Final[tuple[float, ...]] = (0.40, 0.35, 0.18, 0.07)
#: 대형 파일에서 반복 헤더 행(페이지 구분)을 넣을 데이터 행 간격.
MOCK_REPEAT_HEADER_EVERY: Final[int] = 100

# ---------------------------------------------------------------------------
# 4-1. 학기별 데이터 보관함
# ---------------------------------------------------------------------------

#: 학기별로 올린 파일을 보관하는 폴더. 환경 변수 TIMETABLE_HOME으로 바꿀 수 있다.
DATA_HOME_ENV: Final[str] = "TIMETABLE_HOME"
DEFAULT_DATA_HOME_NAME: Final[str] = ".timetable_generator"
SEMESTERS_DIR: Final[str] = "semesters"
SEMESTER_META_FILE: Final[str] = "meta.json"
SEMESTER_FILES_DIR: Final[str] = "files"
#: 올린 파일 이름이 비었거나 점뿐일 때 쓰는 보관용 이름.
UPLOAD_FALLBACK_NAME: Final[str] = "upload"
#: Windows에서 파일 이름으로 쓸 수 없는 장치 이름(확장자가 붙어도 안 됨). 이 이름이면 앞에 '_'를 붙여 보관한다.
WINDOWS_RESERVED_NAMES: Final[frozenset[str]] = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})

#: 파일 이름에서 학기를 알아내는 패턴(앞에서부터). year·term(1/2) 또는 year·season.
SEMESTER_PATTERNS: Final[tuple[str, ...]] = (
    r"(?P<year>20\d{2})\s*학년도\s*(?P<term>[12])\s*학기",
    r"(?P<year>20\d{2})\s*년\s*(?P<term>[12])\s*학기",
    r"(?P<year>20\d{2})\s*학년도\s*(?P<season>하계|여름|동계|겨울)",
    r"(?P<year>20\d{2})[-._\s]+(?P<term>[12])(?!\d)",
)
SEASON_NAMES: Final[Mapping[str, str]] = MappingProxyType(
    {"하계": "여름", "여름": "여름", "동계": "겨울", "겨울": "겨울"}
)

#: 교양 편성표(교과목코드 → 교양영역) 파일을 알아보는 영역 컬럼 동의어.
AREA_COLUMN_SYNONYMS: Final[tuple[str, ...]] = ("교양영역구분", "교양영역", "영역구분", "영역")

# ---------------------------------------------------------------------------
# 5. 사전 필터
# ---------------------------------------------------------------------------

#: 원격 강좌 등 캠퍼스와 무관한 강좌의 캠퍼스 표기(실제 데이터: "공통").
COMMON_CAMPUSES: Final[frozenset[str]] = frozenset({"공통"})
#: 주야 구분에서 야간을 뜻하는 값.
NIGHT_LABEL: Final[str] = "야간"
#: 야간 포함 여부 자동 판단: 선택 학과 전공 분반 중 야간 비율이 이 값 이상이면 야간 포함.
#: (실제 데이터에서 야간 과정은 "경영학과"처럼 이름만으로 구분되는 별도 학과다.)
AUTO_NIGHT_RATIO: Final[float] = 0.5

# ---------------------------------------------------------------------------
# 6. 조합 탐색
# ---------------------------------------------------------------------------

#: 학점 범위 기본값. 최대 18학점은 학칙 기준학점과 같고, 최소 15학점은 화면 기본 선호값이다
#: (학칙 최저는 아래 REG_MIN_CREDITS).
DEFAULT_MIN_CREDITS: Final[float] = 15
DEFAULT_MAX_CREDITS: Final[float] = 18

#: 국립공주대학교 2026학년도 2학기 수강신청 안내문 '6. 유의 사항' 학점 규정(화면 경고용).
REG_MIN_CREDITS: Final[float] = 10  # 최저 신청 학점
REG_MIN_CREDITS_SENIOR: Final[float] = 3  # 4학년 이상(건축학과 5학년 이상)
#: 최저 신청 학점이 REG_MIN_CREDITS_SENIOR로 줄어드는 학년(이 학년 이상).
SENIOR_GRADE: Final[int] = 4
REG_MAX_CREDITS: Final[float] = 18  # 기준학점: 졸업 120~140학점 학과
REG_MAX_CREDITS_160: Final[float] = 20  # 졸업 160학점 학과
REG_CARRYOVER_MAX: Final[float] = 3  # 학점이월: 직전 학기 미사용분 최대 3학점
REG_MAX_WITH_CARRYOVER: Final[float] = 24  # 이월 포함 최대(건축학과 26)
REG_ACADEMIC_WARNING_PENALTY: Final[float] = 3  # 직전 학기 학사경고자는 최대 학점에서 3학점 제한
#: 한국열린사이버대(OCU) 개설 과목(목록의 "(타)" 과목): 2017학년도 입학자부터 학기당 3학점, 졸업까지 9학점.
REG_OCU_MAX_CREDITS: Final[float] = 3
OCU_NAME_PREFIX: Final[str] = "(타)"
DEFAULT_TOP_K: Final[int] = 50
#: UI에서 쓸 탐색 시간 제한 기본값(초). 솔버 자체 기본값은 무제한(None).
DEFAULT_TIMEOUT_SEC: Final[float] = 10.0
#: 선택 그룹 정렬 기준 기본값(solver.GROUP_ORDERS 중 하나). 노드 수 측정으로 정한다.
DEFAULT_GROUP_ORDER: Final[str] = "largest_credits"
#: 시간표 모양이 같은 조합 묶기: 교양 대안을 셀 최대 개수와 결과에 담아 둘 개수.
LAYOUT_ALTERNATIVES_LIMIT: Final[int] = 500
LAYOUT_ALTERNATIVES_KEPT: Final[int] = 40
#: OCU("(타)") 과목을 한 그룹으로 묶을 때의 그룹 코드(한 조합에 1과목 = 3학점까지).
OCU_GROUP_CODE: Final[str] = "OCU(타대학)"
#: 이 노드 수마다 시간 제한을 확인한다(2의 거듭제곱 - 1 마스크).
SOLVER_TIME_CHECK_MASK: Final[int] = 4095
#: 탐색 진행 상황을 화면에 알리는 간격(초).
SOLVER_PROGRESS_INTERVAL_SEC: Final[float] = 0.5
#: '더 오래 찾기': 시간 제한에 걸렸을 때 다시 찾는 시간(초). 지금 제한의 몇 배와 이 값 중 큰 쪽을 쓴다.
EXTENDED_TIMEOUT_SEC: Final[float] = 60.0
EXTENDED_TIMEOUT_FACTOR: Final[float] = 3.0
#: 한 조합에 넣을 수 있는 '수업 칸 없는 강좌'(원격·시간 없음·미정) 최대 수.
#: 원격 강좌는 등교 일수·공강 점수를 깎지 않아 점수만으로는 계속 끼어들기 때문에 둔다. None이면 제한 없음.
DEFAULT_MAX_ONLINE_COURSES: Final[int] = 2

# ---------------------------------------------------------------------------
# 7. 선호도 점수 (score = Σ wᵢ·fᵢ, 각 fᵢ는 0~1, 높을수록 좋음)
# ---------------------------------------------------------------------------

#: 점수 항목 순서와 표시명.
SCORE_KEYS: Final[tuple[str, ...]] = ("days", "gaps", "consecutive", "lunch", "early")
SCORE_LABELS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "days": "등교 일수",
        "gaps": "우주공강",
        "consecutive": "연강",
        "lunch": "점심시간",
        "early": "이른 수업",
    }
)
#: 가중치 기본값(사용자가 조정). [가정] 모두 1로 시작.
DEFAULT_SCORE_WEIGHTS: Final[Mapping[str, float]] = MappingProxyType(
    {"days": 1.0, "gaps": 1.0, "consecutive": 1.0, "lunch": 1.0, "early": 1.0}
)

#: 등교 일수 정규화: 이 일수 이하면 1, SCORE_DAYS_WORST 이상이면 0, 사이는 직선. [가정]
SCORE_DAYS_BEST: Final[int] = 1
SCORE_DAYS_WORST: Final[int] = 5
#: 우주공강(주당 빈 교시 합) 정규화: 0이면 1, 이 값 이상이면 0. [가정]
SCORE_GAP_CAP: Final[int] = 10
#: 연강 정규화(이어지는 수업 횟수 또는 초과 교시 수): 0이면 1, 이 값 이상이면 0. [가정]
SCORE_CONSECUTIVE_CAP: Final[int] = 5
#: 점심 못 먹는 날 수·이른 수업 날 수 정규화: 0일이면 1, 이 일수 이상이면 0.
SCORE_DAY_COUNT_CAP: Final[int] = 5

#: 점심시간 교시 [가정] 1교시 09:00 기준 4교시(12:00)·5교시(13:00). 이 중 하나라도 비면 점심 가능.
LUNCH_PERIODS: Final[tuple[int, ...]] = (4, 5)
#: 이른 수업으로 볼 교시(0교시 포함).
EARLY_PERIODS: Final[tuple[int, ...]] = (0, 1)

#: 연강 방식: 'minimize' = 서로 다른 수업이 쉬는 교시 없이 이어지는 횟수를 줄임,
#: 'max_run' = 연속 수업이 N교시를 넘는 만큼 감점.
CONSECUTIVE_MINIMIZE: Final[str] = "minimize"
CONSECUTIVE_MAX_RUN: Final[str] = "max_run"
DEFAULT_CONSECUTIVE_MODE: Final[str] = CONSECUTIVE_MINIMIZE
DEFAULT_MAX_CONSECUTIVE: Final[int] = 3

# ---------------------------------------------------------------------------
# 8. 화면·내보내기
# ---------------------------------------------------------------------------

#: 시간표 칸 색(과목마다 차례로). 밝은 배경 + 검은 글자로 읽기 쉽게.
COURSE_COLORS: Final[tuple[str, ...]] = (
    "FFD6E0", "D6EAF8", "D5F5E3", "FCF3CF", "E8DAEF", "FDEBD0",
    "D1F2EB", "FADBD8", "D4E6F1", "F9E79F", "ABEBC6", "F5CBA7",
)
#: 시간표에 항상 보여 줄 요일(월~금)과 교시 범위(1~9교시). 수업이 있으면 토·일, 0교시, 야간까지 늘린다.
GRID_BASE_DAYS: Final[int] = 5
GRID_BASE_FIRST_PERIOD: Final[int] = 1
GRID_BASE_LAST_PERIOD: Final[int] = 9
#: 엑셀 시트 이름 최대 길이(엑셀 제한).
EXCEL_SHEET_NAME_MAX: Final[int] = 31

#: 데이터 확인 탭에서 미리 보여 줄 행 수.
PREVIEW_ROWS: Final[int] = 300

#: 사이드바 숫자 칸의 처음 값·간격·최댓값. 저장해 둔 조건을 불러올 때도 이 범위로 검사한다.
DEFAULT_MIN_MAJOR: Final[float] = 9.0
CREDIT_STEP: Final[float] = 0.5
CREDIT_FIELD_MAX: Final[float] = 24.0  # 전공 최소 학점·교양 최대 학점 칸의 최댓값
WEIGHT_MAX: Final[float] = 5.0
WEIGHT_STEP: Final[float] = 0.5
MAX_TOP_K: Final[int] = 100  # '결과 개수' 칸의 최댓값
MAX_TIMEOUT: Final[int] = 120  # '탐색 시간 제한(초)' 칸의 최댓값
MAX_ONLINE_LIMIT: Final[int] = 10  # '원격·시간 없는 강좌 최대 수' 칸의 최댓값
MAX_COURSES_LIMIT: Final[int] = 12  # '최대 과목 수' 칸의 최댓값
MAX_RUN_LIMIT: Final[int] = 8  # '허용 연속 교시 N' 칸의 최댓값
#: 엑셀로 내보낼 시간표를 처음에 몇 개 골라 둘지(보이는 결과의 앞에서부터).
EXPORT_DEFAULT_COUNT: Final[int] = 5
#: 단계 안내에 이름을 보여 줄 학과 수(나머지는 '외 n개').
GUIDE_DEPTS_SHOWN: Final[int] = 2
#: 읽은 학기 데이터를 메모리에 남겨 둘 개수(학기를 오갈 때 다시 읽지 않게).
CATALOG_CACHE_ENTRIES: Final[int] = 8
#: 표를 스크롤 없이 다 보이게 할 때의 줄 높이(Streamlit 표 기본값)와 여백(px).
TABLE_ROW_PX: Final[int] = 35
TABLE_PAD_PX: Final[int] = 3

# ---------------------------------------------------------------------------
# 9. 내 시간표·공유·일정·평점 (Phase 6)
# ---------------------------------------------------------------------------

#: 보관함 파일. 학기 폴더 안: 직접 추가한 강좌·내 시간표·일정. 보관함 루트: 바로가기 링크·평점 기록.
PLANNER_FILE: Final[str] = "planner.json"
SETTINGS_FILE: Final[str] = "settings.json"
GPA_FILE: Final[str] = "gpa.json"

#: 수강신청 바로가기 기본 링크(화면에서 바꿀 수 있음).
#: 2026학년도 2학기 수강신청 안내문: "우리 대학교 홈페이지 『수강신청 바로가기』에 접속한 후 수강 신청".
#: 학교 공지도 포털 검색 대신 대표 홈페이지를 거쳐 접속하라고 안내하므로 홈페이지를 기본으로 둔다.
DEFAULT_LINKS: Final[tuple[tuple[str, str], ...]] = (
    ("수강신청 바로가기 (학교 홈페이지)", "https://www.kongju.ac.kr/"),
)
#: 바로가기 링크로 받을 주소 형식(그 밖의 형식은 저장하지 않음).
LINK_SCHEMES: Final[tuple[str, ...]] = ("https://", "http://")

#: 직접 추가한 강좌: 과목코드 = 앞부분 + 일련번호(예: "직접001"), 분반은 하나.
CUSTOM_CODE_PREFIX: Final[str] = "직접"
CUSTOM_CODE_DIGITS: Final[int] = 3
CUSTOM_SECTION: Final[str] = "01"
CUSTOM_SOURCE: Final[str] = "직접 추가"
#: 직접 추가할 때 고르는 이수구분(전공·교양·기타 판별은 CATEGORY_* 규칙을 그대로 쓴다).
CUSTOM_CATEGORY_CHOICES: Final[tuple[str, ...]] = (
    "전공필수", "전공선택", "전공기초", "교양필수", "교양선택", "일반선택", "교직", "기타",
)
CUSTOM_DEFAULT_CREDITS: Final[float] = 3.0
CUSTOM_MAX_CREDITS: Final[float] = 12.0
#: 저장·공유 코드로 받는 강좌 한 개의 최대 학점(현장실습 18학점 등을 포함하는 넉넉한 상한).
COURSE_MAX_CREDITS: Final[float] = 30.0
#: 저장·공유 코드로 받는 대상학년 최대값.
GRADE_MAX: Final[int] = 6
#: 이름·강의실·교수 등 글자 칸 최대 길이(저장·공유 코드 모두).
TEXT_FIELD_MAX: Final[int] = 100

#: 편집 되돌리기 최대 단계.
EDIT_HISTORY_MAX: Final[int] = 30
#: 내 시간표 이름 기본값 앞부분(시간표 A, 시간표 B, …).
TIMETABLE_NAME_PREFIX: Final[str] = "시간표"

#: 공유 코드: JSON → zlib → base64url. 링크로도 쓸 수 있게 ?share=코드.
SHARE_VERSION: Final[int] = 1
SHARE_QUERY_PARAM: Final[str] = "share"
SHARE_MAX_CODE_LENGTH: Final[int] = 20_000
SHARE_MAX_JSON_BYTES: Final[int] = 200_000
SHARE_MAX_COURSES: Final[int] = 40
SHARE_ZLIB_LEVEL: Final[int] = 9

#: 비교할 수 있는 시간표 수와 비교 화면에서 처음 골라 둘 수.
COMPARE_MAX: Final[int] = 4
COMPARE_DEFAULT: Final[int] = 2

#: 공강 추출 기본 범위: 월~금, 1~9교시.
FREE_DEFAULT_DAYS: Final[int] = 5
FREE_DEFAULT_FIRST: Final[int] = 1
FREE_DEFAULT_LAST: Final[int] = 9
FREE_CELL_COLOR: Final[str] = "E3F6E8"

#: 시험·과제 일정 종류와 '곧 다가옴' 기준(일).
EVENT_KINDS: Final[tuple[str, ...]] = ("시험", "과제", "퀴즈", "발표", "기타")
DDAY_SOON_DAYS: Final[int] = 7

#: 캘린더(.ics) 내보내기 기본 학기 기간 [가정]: 1학기 3월 2일·2학기 9월 1일부터 15주
#: (2026-2 안내문의 '한 학기 총 15주'). 화면에서 바꿀 수 있다.
SEMESTER_WEEKS: Final[int] = 15
SEMESTER_START_DATES: Final[Mapping[str, tuple[int, int]]] = MappingProxyType({"1": (3, 2), "2": (9, 1)})
CALENDAR_PRODID: Final[str] = "-//timetable_generator//KO"

#: 평점 4.5 만점 [가정: 안내문에 A°(A0) 표기와 '재이수 성적은 A° 이하' 규정이 있음].
GRADE_POINTS: Final[Mapping[str, float]] = MappingProxyType(
    {"A+": 4.5, "A0": 4.0, "B+": 3.5, "B0": 3.0, "C+": 2.5, "C0": 2.0, "D+": 1.5, "D0": 1.0, "F": 0.0}
)
#: 학점은 인정하지만 평점에는 넣지 않는 성적(P, 사회봉사 S 등).
PASS_GRADES: Final[tuple[str, ...]] = ("P", "S")
#: 학점도 평점도 없는 성적.
NO_CREDIT_GRADES: Final[tuple[str, ...]] = ("NP", "U")
#: 취득 학점에서 빼는 평점 성적.
FAILING_GRADES: Final[tuple[str, ...]] = ("F",)
GPA_MAX: Final[float] = 4.5
#: 목표 평점 계산 칸: 평점이 아직 없을 때 목표의 처음 값과 간격, '앞으로 평점을 받을 학점'의 최댓값·처음 값·간격.
GPA_TARGET_DEFAULT: Final[float] = 3.5
GPA_TARGET_STEP: Final[float] = 0.05
GPA_REMAINING_MAX: Final[float] = 200.0
GPA_REMAINING_DEFAULT: Final[float] = 18.0
GPA_REMAINING_STEP: Final[float] = 1.0
#: 2018학년도 2학기부터 재이수 교과목 성적은 A° 이하(2026-2 수강신청 안내문).
RETAKE_MAX_GRADE: Final[str] = "A0"
GPA_KINDS: Final[tuple[str, ...]] = ("전공", "교양", "기타")

#: 내 시간표 화면: 추가·교체 후보 표에 한 번에 보여 줄 최대 행 수(검색으로 좁힌다).
EDITOR_CANDIDATE_ROWS: Final[int] = 300
#: 직접 추가 화면에서 고를 수 있는 교시 범위(0교시~14교시).
CUSTOM_GRID_LAST_PERIOD: Final[int] = 14
#: 시험·과제 일정 기본 날짜(오늘부터 며칠 뒤).
EVENT_DEFAULT_DAYS_AHEAD: Final[int] = 7
#: 비교 화면에서 고를 수 있는 탐색 결과 순위 수.
COMPARE_RESULT_RANKS: Final[int] = 10

# ---------------------------------------------------------------------------
# 10. 교육과정·졸업 요건 (Phase 7)
# ---------------------------------------------------------------------------

#: 편람에서 뽑은 교육과정 데이터 폴더(프로젝트 data/ 아래).
CURRICULUM_DIR_NAME: Final[str] = "curriculum"
#: 입학년도·학과별 교육과정표 모음(키 '<입학년도>|<학과>'). 없는 해는 2026 편람 과목표로 추정.
#: 파일 이름을 영문으로 둬서 어떤 압축 도구로 풀어도 깨지지 않게 한다.
CURRICULUM_EXACT_FILE: Final[str] = "department_curricula.json"
#: 학과 전공과목표가 들어 있는 편람 연도(2026학년도 적용).
CURRICULUM_BASE_YEAR: Final[int] = 2026
#: 성적 기록의 '영역' 칸에 고를 수 있는 졸업 요건 영역(빈 값이면 자동 분류).
GRADUATION_AREAS: Final[tuple[str, ...]] = (
    "기초교양필수", "기초교양선택", "균형교양", "소양교양필수", "소양교양선택", "교양기타",
    "전공필수", "전공선택", "전공기초", "콜라주", "전공핵심", "전공심화", "교직", "일반선택", "공유대학",
)
#: 이 학년도 입학자부터 교양 영역을 '교육과정구분·교양영역'으로 가린다(그 전은 21~24학년도 구분).
GENERAL_AREA_RULE_YEAR: Final[int] = 2025
#: 졸업 요건 값을 직접 고칠 때 받는 최대 학점(그 밖은 버림).
REQUIREMENT_VALUE_MAX: Final[int] = 300
#: 교양 총 이수학점 기준을 넘긴 학점은 일반선택으로 이만큼까지만 인정(학사운영규정 제31조 제3항, 편람 공통 p9).
GENERAL_EXCESS_TO_ELECTIVE: Final[float] = 3.0
#: 2025학년도 입학자부터 기초교양필수로 보는 교양영역(편람 공통 p9: 사고와표현·디지털리터러시·자기설계).
BASIC_REQUIRED_AREAS: Final[tuple[str, ...]] = ("사고와표현", "디지털리터러시", "자기설계")

# ---------------------------------------------------------------------------
# 11. 선택·검색 보완, 내 정보 (Phase 8)
# ---------------------------------------------------------------------------

#: 과목 선택 목록 라벨 끝에 붙이는 담당교수 수(분반마다 다르면 앞의 몇 명 + '외 n명').
#: 라벨에 교수 이름이 있어야 선택 칸에 교수 이름을 입력해 찾을 수 있다.
LABEL_PROFESSORS_MAX: Final[int] = 2
#: 시간표 만들기의 개설강좌 표에 한 번에 보여 줄 최대 행 수(검색으로 좁힌다).
CATALOG_TABLE_ROWS: Final[int] = 300
#: 입학년도 선택 범위: 올해부터 몇 해 전까지. 저장값으로 받는 입학년도 범위(그 밖은 버림).
ADMISSION_YEARS_BACK: Final[int] = 10
ADMISSION_YEAR_RANGE: Final[tuple[int, int]] = (1950, 2100)
#: 학년 자동 계산 상한의 기본값(고른 학과 전공의 대상학년을 모를 때). 4년제 기준.
DEFAULT_PROGRAM_YEARS: Final[int] = 4
#: 학과 이름을 비교할 때 지우는 끝 표시(학기 파일의 '간호학과(주)'처럼 주간·야간을 붙인 이름).
DEPT_NAME_SUFFIXES: Final[tuple[str, ...]] = ("(주)", "(야)")
#: 저장하는 '내 학과'(개설학과 이름) 최대 개수.
MY_DEPARTMENTS_MAX: Final[int] = 10
#: 학기마다 저장해 두는 '반드시 넣을·뺄·이미 들은 과목' 목록 하나의 최대 과목 수.
SAVED_CODES_MAX: Final[int] = 100

# ---------------------------------------------------------------------------
# 12. 화면 보완: 휴대폰, 결과 미리보기, 색 테마 (Phase 9)
# ---------------------------------------------------------------------------

#: 이 폭(px)보다 좁은 화면(휴대폰)에서는 시간표 글자·교시 칸을 줄인다.
NARROW_SCREEN_PX: Final[int] = 640
#: 시간표 만들기 결과를 그림으로 미리 볼 개수와 한 줄에 놓을 개수.
RESULT_PREVIEW_COUNT: Final[int] = 6
RESULT_PREVIEW_COLUMNS: Final[int] = 3
#: 시간표 색 테마(이름 → 과목 색 차례). 화면·그림(PNG)·인쇄·엑셀에 같이 쓴다. 글자는 검은색이라 밝은 색만 둔다.
COLOR_THEMES: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType({
    "기본": COURSE_COLORS,
    "파스텔": ("FDE2E4", "E2ECE9", "DFE7FD", "FFF1E6", "E8E8E4", "F0EFEB", "FAD2E1", "BEE1E6", "CDDAFD", "EDDCD2",
             "D8E2DC", "FFE5D9"),
    "선명": ("FF9AA2", "7FD8BE", "A0C4FF", "FFD670", "C3A6FF", "FFB563", "9BF6FF", "FFADAD", "B9FBC0", "FDFFB6",
            "BDB2FF", "FFC6FF"),
    "흑백(인쇄용)": ("EEEEEE", "D9D9D9", "F7F7F7", "E4E4E4", "CFCFCF", "F2F2F2"),
})
DEFAULT_COLOR_THEME: Final[str] = "기본"
