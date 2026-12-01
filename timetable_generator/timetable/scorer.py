"""시간표 선호도 점수.

score = Σ wᵢ·fᵢ. 각 fᵢ는 0~1(높을수록 좋음)이고 가중치 wᵢ는 사용자가 정한다.

| 항목 | 원값 | fᵢ (config 값으로 정규화) | 과목을 더 넣으면 |
|---|---|---|---|
| 등교 일수 | 수업 있는 요일 수 | 1일 이하 1, 5일 이상 0, 사이는 직선 | 나빠지거나 같음 |
| 우주공강 | 하루 첫 수업~마지막 수업 사이 빈 교시 합 (점심 교시 1칸은 제외) | 0칸 1, 10칸 이상 0 | 좋아질 수도 있음 |
| 연강 | minimize: 서로 다른 수업이 쉬는 교시 없이 이어지는 횟수 / max_run: N교시를 넘는 연속 수업 교시 수 | 0 → 1, 5 이상 → 0 | 나빠지거나 같음 |
| 점심시간 | 점심 교시(4·5교시)가 모두 차서 점심을 못 먹는 날 수 | 0일 1, 5일 이상 0 | 나빠지거나 같음 |
| 이른 수업 | 0·1교시에 수업이 있는 날 수 | 0일 1, 5일 이상 0 | 나빠지거나 같음 |

'나빠지거나 같음' 항목은 부분 조합의 현재 값이 완성 조합 값의 상한이다. 우주공강은 상한을 1로 둔다.
그래서 ``upper_bound``는 어떤 완성 조합의 점수보다도 크거나 같고, 솔버가 이것으로 가지를 친다
(branch and bound). 수업 칸이 없는 강좌(원격 등)는 어느 항목에도 영향을 주지 않는다.

모든 계산은 Course.time_mask(요일당 PERIODS_PER_DAY비트)에 대한 정수 비트 연산이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

import pandas as pd

from timetable import config
from timetable.models import Course

PER_DAY = config.PERIODS_PER_DAY
N_DAYS = len(config.DAYS)
DAY_FULL = (1 << PER_DAY) - 1
#: 요일마다 첫 칸(로컬 교시 인덱스 0)만 켠 마스크.
DAY_HEADS = sum(1 << (d * PER_DAY) for d in range(N_DAYS))
#: section_features의 feat 값에서 이른 수업 요일 비트가 시작하는 위치.
EARLY_SHIFT = N_DAYS
DAY_FIELD = (1 << N_DAYS) - 1


def _local_bits(periods: Iterable[int]) -> int:
    """하루 안의 교시 집합 → 로컬 비트마스크(비트 i = MIN_PERIOD + i교시)."""
    mask = 0
    for period in periods:
        mask |= 1 << (period - config.MIN_PERIOD)
    return mask


def _window_starts(length: int) -> int:
    """길이 ``length``의 연속 칸이 요일 경계를 넘지 않고 시작할 수 있는 비트 위치."""
    per_day = (1 << (PER_DAY - length + 1)) - 1 if length <= PER_DAY else 0
    return sum(per_day << (d * PER_DAY) for d in range(N_DAYS))


def _clip01(value: float) -> float:
    return 0.0 if value < 0 else 1.0 if value > 1 else value


@dataclass(frozen=True)
class ScoreOptions:
    """점수 설정.

    Attributes:
        weights: 항목별 가중치(config.SCORE_KEYS → 0 이상).
        consecutive_mode: 'minimize' 또는 'max_run'.
        max_consecutive: max_run 모드의 허용 연속 교시 N.
        lunch_periods: 점심시간 교시(하나라도 비면 점심 가능).
        early_periods: 이른 수업 교시.
        gap_excludes_lunch: 우주공강을 셀 때 비어 있는 점심 교시 1칸은 빼기.
    """

    weights: Mapping[str, float] = field(default_factory=lambda: dict(config.DEFAULT_SCORE_WEIGHTS))
    consecutive_mode: str = config.DEFAULT_CONSECUTIVE_MODE
    max_consecutive: int = config.DEFAULT_MAX_CONSECUTIVE
    lunch_periods: frozenset[int] = frozenset(config.LUNCH_PERIODS)
    early_periods: frozenset[int] = frozenset(config.EARLY_PERIODS)
    gap_excludes_lunch: bool = True

    def weight(self, key: str) -> float:
        """항목 가중치(지정 안 했으면 기본값)."""
        return float(self.weights.get(key, config.DEFAULT_SCORE_WEIGHTS[key]))

    def validate(self) -> None:
        """잘못된 설정이면 ValueError."""
        unknown = set(self.weights) - set(config.SCORE_KEYS)
        if unknown:
            raise ValueError(f"알 수 없는 점수 항목: {sorted(unknown)}")
        if any(self.weight(k) < 0 for k in config.SCORE_KEYS):
            raise ValueError("가중치는 0 이상이어야 합니다.")
        if self.consecutive_mode not in (config.CONSECUTIVE_MINIMIZE, config.CONSECUTIVE_MAX_RUN):
            raise ValueError(f"연강 방식은 minimize 또는 max_run이어야 합니다: {self.consecutive_mode}")
        if self.max_consecutive < 1:
            raise ValueError("허용 연속 교시는 1 이상이어야 합니다.")
        valid = range(config.MIN_PERIOD, config.MAX_PERIOD + 1)
        for name, periods in (("점심", self.lunch_periods), ("이른 수업", self.early_periods)):
            if any(p not in valid for p in periods):
                raise ValueError(f"{name} 교시가 지원 범위({valid.start}~{valid.stop - 1}) 밖입니다.")


@dataclass(frozen=True)
class ScoreItem:
    """점수 항목 하나의 세부 값."""

    key: str
    label: str
    raw: float  # 원값(일수, 칸 수, 횟수)
    raw_text: str
    value: float  # fᵢ (0~1)
    weight: float

    @property
    def weighted(self) -> float:
        """wᵢ·fᵢ."""
        return self.value * self.weight


@dataclass(frozen=True)
class ScoreBreakdown:
    """조합 하나의 항목별 점수."""

    items: tuple[ScoreItem, ...]
    total: float

    @property
    def max_total(self) -> float:
        """가능한 최고 점수(가중치 합)."""
        return sum(item.weight for item in self.items)

    @property
    def percent(self) -> float:
        """최고 점수 대비 비율(0~100). 가중치가 모두 0이면 0."""
        return 100.0 * self.total / self.max_total if self.max_total else 0.0

    def item(self, key: str) -> ScoreItem:
        """항목 키로 찾기."""
        return next(i for i in self.items if i.key == key)

    def to_frame(self) -> pd.DataFrame:
        """표(항목, 원값, 정규화 점수, 가중치, 가중 점수)."""
        return pd.DataFrame(
            [
                {"항목": i.label, "원값": i.raw_text, "점수(0~1)": round(i.value, 3),
                 "가중치": i.weight, "가중 점수": round(i.weighted, 3)}
                for i in self.items
            ]
        )


class Scorer:
    """선호도 점수 계산기. 솔버가 잎(leaf)마다 ``evaluate``, 노드마다 ``upper_bound``를 부른다."""

    def __init__(self, options: ScoreOptions | None = None) -> None:
        self.options = options or ScoreOptions()
        self.options.validate()
        o = self.options
        self.weights = tuple(o.weight(k) for k in config.SCORE_KEYS)
        self._lunch_shifts = tuple(p - config.MIN_PERIOD for p in sorted(o.lunch_periods))
        self._lunch_local = _local_bits(o.lunch_periods)
        self._early_local = _local_bits(o.early_periods)
        self._adjacent = _window_starts(2)
        self._max_run = o.consecutive_mode == config.CONSECUTIVE_MAX_RUN
        self._run_shifts = range(o.max_consecutive + 1)
        self._run_window = _window_starts(o.max_consecutive + 1)
        span = config.SCORE_DAYS_WORST - config.SCORE_DAYS_BEST
        self._f_days = tuple(
            _clip01((config.SCORE_DAYS_WORST - k) / span) for k in range(N_DAYS + 1)
        )
        self._f_day_count = tuple(
            _clip01(1 - k / config.SCORE_DAY_COUNT_CAP) for k in range(N_DAYS + 1)
        )
        gap_max = PER_DAY * N_DAYS
        self._f_gaps = tuple(_clip01(1 - k / config.SCORE_GAP_CAP) for k in range(gap_max + 1))
        self._f_consecutive = tuple(
            _clip01(1 - k / config.SCORE_CONSECUTIVE_CAP) for k in range(gap_max + 1)
        )
        #: 등교 일수가 d일에서 하루 늘 때 점수가 최소 얼마나 깎이는지(w_days·(f[d] - f[d+1])).
        self.new_day_penalty = tuple(
            self.weights[0] * (self._f_days[d] - self._f_days[d + 1]) if d < N_DAYS else 0.0
            for d in range(N_DAYS + 1)
        )

    # -- 분반 단위 사전 계산 ------------------------------------------------

    def section_features(self, course: Course) -> tuple[int, int]:
        """(feat, self_adjacent). feat = 수업 요일 비트 | 이른 수업 요일 비트 << EARLY_SHIFT.

        self_adjacent는 이 강좌 자신의 칸끼리 맞닿은 수(같은 수업의 연속 교시는 연강이 아님).
        여러 강좌의 feat를 OR하고 self_adjacent를 더하면 조합의 값이 된다.
        """
        mask = course.time_mask
        days = early = 0
        for d in range(N_DAYS):
            bits = (mask >> (d * PER_DAY)) & DAY_FULL
            if bits:
                days |= 1 << d
                if bits & self._early_local:
                    early |= 1 << d
        return days | early << EARLY_SHIFT, (mask & (mask >> 1) & self._adjacent).bit_count()

    # -- 원값 ------------------------------------------------------------

    def _consecutive_raw(self, mask: int, self_adjacent: int) -> int:
        if self._max_run:
            run = mask
            for k in self._run_shifts:
                run &= mask >> k
            return (run & self._run_window).bit_count()
        # 겹치는 강좌가 있는(어차피 무효인) 부분 조합에서 음수가 되지 않게 0으로 자른다.
        return max(0, (mask & (mask >> 1) & self._adjacent).bit_count() - self_adjacent)

    def _lunch_blocked(self, mask: int) -> int:
        if not self._lunch_shifts:
            return 0
        heads = DAY_HEADS
        for shift in self._lunch_shifts:
            heads &= mask >> shift
        return heads.bit_count()

    def _gaps(self, mask: int, feat: int) -> int:
        total = 0
        lunch = self._lunch_local if self.options.gap_excludes_lunch else 0
        day_bits = feat & DAY_FIELD
        while day_bits:
            d = (day_bits & -day_bits).bit_length() - 1
            day_bits &= day_bits - 1
            bits = (mask >> (d * PER_DAY)) & DAY_FULL
            if bits & (bits - 1):  # 수업 칸 2개 이상
                low = (bits & -bits).bit_length() - 1
                span = (1 << bits.bit_length()) - (1 << low)
                empty = span & ~bits
                total += empty.bit_count() - (1 if empty & lunch else 0)
        return total

    # -- 솔버가 쓰는 빠른 경로 -------------------------------------------

    def evaluate(self, mask: int, feat: int, self_adjacent: int) -> float:
        """완성 조합의 점수."""
        w_days, w_gaps, w_cons, w_lunch, w_early = self.weights
        return (
            w_days * self._f_days[(feat & DAY_FIELD).bit_count()]
            + w_gaps * self._f_gaps[self._gaps(mask, feat)]
            + w_cons * self._f_consecutive[self._consecutive_raw(mask, self_adjacent)]
            + w_lunch * self._f_day_count[self._lunch_blocked(mask)]
            + w_early * self._f_day_count[(feat >> EARLY_SHIFT).bit_count()]
        )

    def upper_bound(self, mask: int, feat: int, self_adjacent: int) -> float:
        """부분 조합에 무엇을 더해도 넘을 수 없는 점수 상한(우주공강은 1로 가정)."""
        w_days, w_gaps, w_cons, w_lunch, w_early = self.weights
        return (
            w_days * self._f_days[(feat & DAY_FIELD).bit_count()]
            + w_gaps
            + w_cons * self._f_consecutive[self._consecutive_raw(mask, self_adjacent)]
            + w_lunch * self._f_day_count[self._lunch_blocked(mask)]
            + w_early * self._f_day_count[(feat >> EARLY_SHIFT).bit_count()]
        )

    # -- 강좌 목록 단위 --------------------------------------------------

    def state(self, courses: Iterable[Course]) -> tuple[int, int, int]:
        """강좌 목록 → (mask, feat, self_adjacent)."""
        mask = feat = adjacent = 0
        for course in courses:
            mask |= course.time_mask
            f, a = self.section_features(course)
            feat |= f
            adjacent += a
        return mask, feat, adjacent

    def __call__(self, courses: Sequence[Course]) -> float:
        """조합 점수(솔버의 score_fn으로도 쓸 수 있음)."""
        return self.evaluate(*self.state(courses))

    def breakdown(self, courses: Sequence[Course]) -> ScoreBreakdown:
        """항목별 세부 점수."""
        mask, feat, adjacent = self.state(courses)
        days = (feat & DAY_FIELD).bit_count()
        gaps = self._gaps(mask, feat)
        consecutive = self._consecutive_raw(mask, adjacent)
        lunch = self._lunch_blocked(mask)
        early = (feat >> EARLY_SHIFT).bit_count()
        if self._max_run:
            consecutive_text = f"{self.options.max_consecutive}교시 초과 {consecutive}교시"
        else:
            consecutive_text = f"{consecutive}회"
        rows = (
            ("days", days, f"{days}일", self._f_days[days]),
            ("gaps", gaps, f"{gaps}교시", self._f_gaps[gaps]),
            ("consecutive", consecutive, consecutive_text, self._f_consecutive[consecutive]),
            ("lunch", lunch, f"점심 없는 날 {lunch}일", self._f_day_count[lunch]),
            ("early", early, f"{early}일", self._f_day_count[early]),
        )
        items = tuple(
            ScoreItem(key, config.SCORE_LABELS[key], raw, text, value, weight)
            for (key, raw, text, value), weight in zip(rows, self.weights)
        )
        return ScoreBreakdown(items, self.evaluate(mask, feat, adjacent))
