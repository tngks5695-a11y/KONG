"""학점(평점) 계산기: 학기별·전체 평점평균, 취득 학점, 목표 평점까지 필요한 평균.

규칙 [가정, config]: 4.5 만점(A+ 4.5 … D0 1.0, F 0). P·S는 학점만 인정하고 평점에서 뺀다.
NP·U는 학점도 평점도 없다. 재이수 과목 성적은 A0(A°)까지만 인정한다(2026-2 수강신청 안내문).
재이수하면 예전 성적은 삭제되므로 그 기록은 '계산 포함'을 끄면 된다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable, Mapping, Sequence

import pandas as pd

from timetable import config
from timetable.mytable import clean_text

GRADE_CHOICES: tuple[str, ...] = ("", *config.GRADE_POINTS, *config.PASS_GRADES, *config.NO_CREDIT_GRADES)


@dataclass
class GradeRecord:
    """과목 하나의 성적."""

    semester: str
    name: str
    credits: float
    grade: str = ""  # "" = 아직 성적 없음(예정)
    kind: str = config.GPA_KINDS[0]
    retake: bool = False
    include: bool = True
    code: str = ""  # 과목코드(있으면 졸업 요건 영역을 정확히 찾는다)
    area: str = ""  # 졸업 요건 영역(config.GRADUATION_AREAS). 빈 값이면 자동 분류

    def to_dict(self) -> dict[str, Any]:
        """저장용 사전."""
        return asdict(self)


def record_from_dict(data: Mapping[str, Any]) -> GradeRecord:
    """저장 파일·표 → 성적 기록(형식이 틀린 값은 기본값으로).

    Raises:
        ValueError: 학점이 숫자가 아니거나 범위를 벗어날 때.
    """
    credits = data.get("credits", 0)
    try:
        credits = float(credits) if credits not in (None, "") else 0.0
    except (TypeError, ValueError) as error:
        raise ValueError(f"학점 형식이 잘못됐습니다: {credits!r}") from error
    if not 0 <= credits <= config.COURSE_MAX_CREDITS:
        raise ValueError(f"학점 범위를 벗어났습니다: {credits}")
    grade = data.get("grade") if data.get("grade") in GRADE_CHOICES else ""
    kind = data.get("kind") if data.get("kind") in config.GPA_KINDS else config.GPA_KINDS[0]
    include = data.get("include")
    area = data.get("area") if data.get("area") in config.GRADUATION_AREAS else ""
    return GradeRecord(
        clean_text(data.get("semester")), clean_text(data.get("name")), credits, grade, kind,
        bool(data.get("retake")), True if include is None else bool(include),
        clean_text(data.get("code")), area,
    )


def grade_points(record: GradeRecord) -> float | None:
    """평점(평점에 넣지 않는 성적이면 None). 재이수는 A0까지만."""
    if record.grade not in config.GRADE_POINTS:
        return None
    points = config.GRADE_POINTS[record.grade]
    if record.retake:
        points = min(points, config.GRADE_POINTS[config.RETAKE_MAX_GRADE])
    return points


@dataclass(frozen=True)
class GpaStats:
    """평점 통계."""

    planned: float  # 성적이 아직 없는 학점(예정)
    attempted: float  # 성적이 나온 학점
    earned: float  # 취득 학점(F·NP·U 제외)
    gpa_credits: float  # 평점에 들어가는 학점
    points: float  # Σ 학점 × 평점
    major_gpa_credits: float
    major_points: float

    @property
    def gpa(self) -> float | None:
        """평점평균."""
        return self.points / self.gpa_credits if self.gpa_credits else None

    @property
    def major_gpa(self) -> float | None:
        """전공 평점평균."""
        return self.major_points / self.major_gpa_credits if self.major_gpa_credits else None


def gpa_stats(records: Iterable[GradeRecord]) -> GpaStats:
    """'계산 포함'인 기록으로 통계를 낸다."""
    planned = attempted = earned = gpa_credits = points = major_credits = major_points = 0.0
    for record in records:
        if not record.include:
            continue
        if not record.grade:
            planned += record.credits
            continue
        attempted += record.credits
        if record.grade not in config.FAILING_GRADES and record.grade not in config.NO_CREDIT_GRADES:
            earned += record.credits
        value = grade_points(record)
        if value is None:
            continue
        gpa_credits += record.credits
        points += record.credits * value
        if record.kind == config.GPA_KINDS[0]:
            major_credits += record.credits
            major_points += record.credits * value
    return GpaStats(planned, attempted, earned, gpa_credits, points, major_credits, major_points)


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def semester_frame(records: Sequence[GradeRecord]) -> pd.DataFrame:
    """학기별·전체 요약 표."""
    order: list[str] = []
    for record in records:
        if record.semester not in order:
            order.append(record.semester)
    rows = []
    for semester in [*order, None]:
        chosen = [r for r in records if semester is None or r.semester == semester]
        stats = gpa_stats(chosen)
        rows.append(
            {
                "학기": "전체" if semester is None else (semester or "(학기 없음)"),
                "성적 나온 학점": stats.attempted,
                "취득 학점": stats.earned,
                "예정 학점": stats.planned,
                "평점평균": _round(stats.gpa),
                "전공 평점평균": _round(stats.major_gpa),
            }
        )
    return pd.DataFrame(rows, columns=["학기", "성적 나온 학점", "취득 학점", "예정 학점", "평점평균", "전공 평점평균"])


def needed_average(stats: GpaStats, target: float, remaining_credits: float) -> float | None:
    """앞으로 들을 학점에서 받아야 하는 평균 평점(목표 평점을 맞추려면). 남은 학점이 0이면 None.

    결과가 GPA_MAX보다 크면 그 학점으로는 목표에 닿을 수 없다는 뜻이다.
    """
    if remaining_credits <= 0:
        return None
    total = stats.gpa_credits + remaining_credits
    return max(0.0, (target * total - stats.points) / remaining_credits)


def records_frame(records: Sequence[GradeRecord]) -> pd.DataFrame:
    """편집 표에 넣을 기록."""
    columns = ["학기", "과목명", "과목코드", "학점", "성적", "구분", "졸업 영역", "재이수", "계산 포함"]
    rows = [
        {"학기": r.semester, "과목명": r.name, "과목코드": r.code, "학점": r.credits, "성적": r.grade, "구분": r.kind,
         "졸업 영역": r.area, "재이수": r.retake, "계산 포함": r.include}
        for r in records
    ]
    return pd.DataFrame(rows, columns=columns)


def records_from_frame(frame: pd.DataFrame) -> tuple[list[GradeRecord], list[str]]:
    """편집 표 → 기록. 과목명과 학점이 모두 빈 줄은 버리고, 잘못된 줄은 알려 준다."""
    records: list[GradeRecord] = []
    problems: list[str] = []
    for index, row in enumerate(frame.to_dict("records"), start=1):
        name = row.get("과목명")
        credits = row.get("학점")
        if (name is None or str(name).strip() in ("", "nan", "None")) and (credits is None or pd.isna(credits)):
            continue
        try:
            records.append(
                record_from_dict(
                    {
                        "semester": "" if pd.isna(row.get("학기")) else row.get("학기"),
                        "name": "" if name is None or pd.isna(name) else name,
                        "credits": 0 if credits is None or pd.isna(credits) else credits,
                        "grade": row.get("성적") or "",
                        "kind": row.get("구분"),
                        "retake": bool(row.get("재이수")) if not pd.isna(row.get("재이수")) else False,
                        "include": bool(row.get("계산 포함")) if not pd.isna(row.get("계산 포함")) else True,
                        "code": "" if row.get("과목코드") is None or pd.isna(row.get("과목코드")) else row.get("과목코드"),
                        "area": row.get("졸업 영역") or "",
                    }
                )
            )
        except ValueError as error:
            problems.append(f"{index}번째 줄: {error}")
    return records, problems
