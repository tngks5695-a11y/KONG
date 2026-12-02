"""시간표 조합 탐색(백트래킹 + 가지치기 + 상위 K개 유지).

탐색 트리:
    필수 과목 그룹을 먼저 배치하고(분반 중 1개, '선택 안 함' 없음), 나머지 그룹은 정렬 기준
    순서대로 '분반 중 1개' 또는 '선택 안 함'으로 분기한다. 노드 = dfs 호출 1회.

가지치기(``SolverOptions.prune_*``로 각각 끌 수 있음 → 성능 비교용):
    1. 학점 상한(prune_credit_upper): 분반을 넣으면 최대 학점·교양 최대 학점·최대 과목 수·원격
       최대 수를 넘는 가지는 즉시 중단. 남은 그룹 중 어느 분반도 더 넣을 수 없으면(학점 또는 과목
       수가 꽉 참) 나머지는 모두 '선택 안 함'이므로 바로 잎(leaf)으로 판정한다.
    2. 학점 하한(prune_credit_lower): 현재 학점 + 남은 그룹 최대 학점 합(suffix sum, 교양 상한과
       과목 수 상한을 반영)이 최소 학점에 못 미치면 중단. 전공 최소 학점도 같은 방식.
    3. 시간 충돌(prune_conflict): (현재 mask & 후보 mask) != 0이면 그 분반은 건너뜀.
    4. 점수 상한(prune_score, Scorer가 있을 때, branch and bound): 상위 K개가 찼고 부분 조합의
       점수 상한(Scorer.upper_bound)이 K번째 점수 이하이면 중단. 동점은 먼저 찾은 조합이 이기므로
       잘린 가지의 조합은 어차피 결과에 들어갈 수 없다 → 결과는 끈 경우와 같다.
       - 요일 고정: 등교일이 하루만 늘어도 상한이 K번째 점수 이하로 떨어지면, 이길 수 있는 완성
         조합은 지금 요일 안에만 수업을 더할 수 있다. 그 요일 안의 분반(원격 포함)으로 최소 학점을
         못 채우면 중단하고(요일 부분집합 128개별 suffix 합), 새 요일을 여는 분반은 건너뛰며,
         지금 요일 안에 넣을 분반이 있는 다음 그룹으로 바로 이동한다.
    끈 가지치기의 조건은 잎에서 검사하므로 결과 집합은 항상 같다.

탐색 순서와 시간 제한:
    전공 최소 학점이 있으면 전공 그룹을 먼저 탐색한다(전공 그룹을 지나면 전공 학점이 모자란 가지가
    곧바로 잘림). 이 순서는 끝까지 돌 때는 매우 빠르지만, 시간 제한에 걸리는 어려운 경우에는 한
    전공 조합 아래에 오래 머물러 중간 결과가 나쁠 수 있다. 그래서 시간 제한이 있으면 시간의
    ``PRIMARY_PHASE_SHARE``만 전공 먼저 순서로 돌고, 끝나지 않으면 남은 시간 동안 섞인 순서로 이어서
    찾는다(이미 찾은 상위 K개를 그대로 쓰고 같은 조합은 한 번만 넣음).

결과:
    점수(Scorer 또는 score_fn, 둘 다 없으면 총학점) 상위 K개를 min-heap으로 유지한다. 동점이면 먼저
    찾은 조합을 남긴다. ``merge_section_variants``를 켜면 과목 구성이 같고 분반만 다른 조합을 하나로
    묶어(가장 높은 점수의 분반 조합을 대표로) 서로 다른 과목 구성 상위 K개를 고른다.
"""

from __future__ import annotations

import argparse
import heapq
import itertools
import math
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterator, Sequence

from timetable import config
from timetable.filters import CourseGroup
from timetable.models import Category, Course
from timetable.scorer import DAY_FIELD, N_DAYS, ScoreBreakdown, ScoreOptions, Scorer

ORDER_FEWEST_SECTIONS = "fewest_sections"
ORDER_LARGEST_CREDITS = "largest_credits"
ORDER_INPUT = "input"
GROUP_ORDERS = (ORDER_FEWEST_SECTIONS, ORDER_LARGEST_CREDITS, ORDER_INPUT)

ScoreFn = Callable[[Sequence[Course]], float]

#: 재귀 깊이 = 그룹 수 + 여유분. 호출하는 쪽(Streamlit, pytest 등)의 스택 깊이를 넉넉히 감안한다.
#: Python 3.11+는 파이썬 함수 재귀가 C 스택을 쓰지 않아 한도를 올려도 안전하다.
RECURSION_MARGIN = 1000

#: 전공 먼저 순서에 쓸 시간 비율(시간 제한이 있고 전공 최소 학점이 있을 때). 실제 데이터 4개
#: 시나리오(시간표 모양 묶기 포함)에서 0.3은 끝까지 돌 수 있는 경우도 끊겼고, 0.5는 그 경우를
#: 끝내면서 나머지(시간 제한에 걸리는 경우)의 결과 점수는 같았다.
PRIMARY_PHASE_SHARE = 0.5


@dataclass(frozen=True)
class SolverOptions:
    """탐색 조건.

    Attributes:
        min_credits, max_credits: 총학점 범위(포함).
        min_major_credits: 전공 최소 학점(0이면 제약 없음).
        max_general_credits: 교양 최대 학점(None이면 제약 없음).
        max_courses: 최대 과목 수(None이면 제약 없음).
        max_online_courses: 수업 칸 없는 강좌(원격·시간 없음·미정) 최대 수(None이면 제약 없음).
        top_k: 남길 결과 수.
        timeout_sec: 탐색 시간 제한(초). None이면 무제한. 넘으면 그때까지의 상위 K개를 돌려준다.
        group_order: 선택 그룹 정렬 기준(GROUP_ORDERS).
        prune_credit_upper, prune_credit_lower, prune_conflict, prune_score: 가지치기 on/off.
        merge_section_variants: 과목 구성이 같고 분반만 다른 조합을 하나로 묶기.
        merge_same_layout: 시간표 모양(수업 칸)과 교양 아닌 과목이 같은 조합을 하나로 묶기.
            교양만 다른 조합이 상위 K개를 채우지 않게 하고, 교양 대안 목록을 함께 돌려준다.
        majors_first: 전공 그룹을 먼저 탐색. None이면 전공 최소 학점이 있을 때만 켠다.
    """

    min_credits: float = config.DEFAULT_MIN_CREDITS
    max_credits: float = config.DEFAULT_MAX_CREDITS
    min_major_credits: float = 0.0
    max_general_credits: float | None = None
    max_courses: int | None = None
    max_online_courses: int | None = config.DEFAULT_MAX_ONLINE_COURSES
    top_k: int = config.DEFAULT_TOP_K
    timeout_sec: float | None = None
    group_order: str = config.DEFAULT_GROUP_ORDER
    prune_credit_upper: bool = True
    prune_credit_lower: bool = True
    prune_conflict: bool = True
    prune_score: bool = True
    merge_section_variants: bool = False
    merge_same_layout: bool = False
    majors_first: bool | None = None

    def validate(self) -> None:
        """조건이 모순이면 ValueError."""
        if self.min_credits < 0 or self.max_credits < self.min_credits:
            raise ValueError(f"학점 범위가 잘못됐습니다: {self.min_credits}~{self.max_credits}")
        if self.top_k < 1:
            raise ValueError("결과 개수(top_k)는 1 이상이어야 합니다.")
        if self.max_courses is not None and self.max_courses < 1:
            raise ValueError("최대 과목 수는 1 이상이어야 합니다.")
        if self.max_online_courses is not None and self.max_online_courses < 0:
            raise ValueError("원격(수업 칸 없는) 강좌 최대 수는 0 이상이어야 합니다.")
        if self.max_general_credits is not None and self.max_general_credits < 0:
            raise ValueError("교양 최대 학점은 0 이상이어야 합니다.")
        if self.timeout_sec is not None and self.timeout_sec <= 0:
            raise ValueError("시간 제한은 0보다 커야 합니다.")
        if self.group_order not in GROUP_ORDERS:
            raise ValueError(f"그룹 정렬 기준은 {GROUP_ORDERS} 중 하나여야 합니다.")
        if self.merge_section_variants and self.merge_same_layout:
            raise ValueError("분반 묶기와 시간표 모양 묶기는 함께 쓸 수 없습니다.")

    def without_pruning(self) -> "SolverOptions":
        """가지치기를 모두 끈 복사본(성능 비교용)."""
        return replace(
            self, prune_credit_upper=False, prune_credit_lower=False, prune_conflict=False, prune_score=False
        )


@dataclass(frozen=True)
class Combination:
    """시간표 조합 하나."""

    courses: tuple[Course, ...]  # 과목코드 순
    score: float
    variant_count: int = 1  # 묶기 모드일 때 같은 묶음의 조합 수(분반 조합 수 또는 교양 대안 수)
    breakdown: ScoreBreakdown | None = None  # Scorer로 탐색했을 때 항목별 점수
    alternatives: tuple[tuple[Course, ...], ...] = ()  # merge_same_layout: 교양 대안(대표 포함)
    #: merge_same_layout: 대표 조합의 교양 칸마다 (칸 표시, 고를 과목 수, 같은 칸을 채울 수 있는 교양).
    #: 칸 표시는 "화5-7"처럼, 원격은 "원격".
    alternative_blocks: tuple[tuple[str, int, tuple[Course, ...]], ...] = ()

    @property
    def credits(self) -> float:
        """총학점."""
        return sum(c.credits for c in self.courses)

    @property
    def major_credits(self) -> float:
        """전공 학점."""
        return sum(c.credits for c in self.courses if c.category is Category.MAJOR)

    @property
    def general_credits(self) -> float:
        """교양 학점."""
        return sum(c.credits for c in self.courses if c.category is Category.GENERAL)

    @property
    def time_mask(self) -> int:
        """전체 수업 칸 비트마스크."""
        mask = 0
        for course in self.courses:
            mask |= course.time_mask
        return mask

    @property
    def codes(self) -> tuple[str, ...]:
        """과목코드(정렬)."""
        return tuple(c.code for c in self.courses)

    @property
    def keys(self) -> tuple[tuple[str, str], ...]:
        """(과목코드, 분반) 목록."""
        return tuple(c.key for c in self.courses)

    @property
    def scheduled(self) -> tuple[Course, ...]:
        """수업 칸이 있는 강좌."""
        return tuple(c for c in self.courses if not c.is_online)

    @property
    def unscheduled(self) -> tuple[Course, ...]:
        """수업 칸이 없는 강좌(원격 등). 결과에 따로 표시한다."""
        return tuple(c for c in self.courses if c.is_online)


@dataclass
class SolveResult:
    """``solve`` 결과."""

    combinations: list[Combination]
    nodes: int
    solutions: int  # 평가한 유효 조합 수(분반 조합 단위, 상위 K개로 자르기 전)
    elapsed_sec: float
    timed_out: bool
    group_count: int
    problems: list[str] = field(default_factory=list)
    score_pruned: int = 0  # 점수 상한으로 잘라 낸 가지 수
    phases: int = 0  # 탐색 단계 수(전공 먼저 → 섞인 순서로 이어 찾으면 2)

    @property
    def exhaustive(self) -> bool:
        """유효 조합을 빠짐없이 셌는지(시간 제한·점수 가지치기·단계 전환이 없었는지)."""
        return not self.timed_out and self.score_pruned == 0 and self.phases <= 1


class _SearchTimeout(Exception):
    """탐색 시간 제한 초과(내부용)."""


@dataclass(frozen=True)
class SearchProgress:
    """탐색 중간 상황(화면 진행 표시용). solve(progress=...)에 config.SOLVER_PROGRESS_INTERVAL_SEC마다 넘긴다."""

    elapsed_sec: float
    nodes: int
    solutions: int
    best_score: float | None  # 지금까지 찾은 가장 좋은 점수(아직 없으면 None)
    phase: int  # 몇 번째 탐색 단계인지(1부터)


ProgressFn = Callable[[SearchProgress], None]


@dataclass
class _Stats:
    """단계를 넘어 누적하는 탐색 통계."""

    nodes: int = 0
    solutions: int = 0
    score_pruned: int = 0


class _TopK:
    """점수 상위 K개 조합(min-heap). 동점이면 먼저 들어온 조합이 남는다.

    merge 모드에서는 과목 구성(과목코드 집합)마다 가장 점수가 높은 분반 조합 하나만 남긴다.
    ``threshold``는 K개가 찼을 때 새 조합이 넘어야 하는 점수(찼기 전에는 -∞)다.
    """

    def __init__(self, k: int, key_fn: Callable[[Sequence[Course], int], object] | None = None) -> None:
        self.k = k
        self.key_fn = key_fn
        self.merge = key_fn is not None
        self.heap: list[tuple] = []
        self.best: dict[frozenset[str], tuple] = {}
        self.sequence = itertools.count()
        self.threshold = -math.inf
        self.top_score = -math.inf  # 지금까지 제시된 가장 높은 점수(진행 표시용)
        self.dedup = False
        self.keys: set[frozenset[tuple[str, str]]] = set()

    @staticmethod
    def _key(courses: Sequence[Course]) -> frozenset[tuple[str, str]]:
        return frozenset(c.key for c in courses)

    def enable_dedup(self) -> None:
        """같은 조합을 다시 찾을 수 있는 단계로 넘어갈 때 호출(이후 중복은 무시)."""
        if not self.merge:
            self.keys = {self._key(entry[2]) for entry in self.heap}
        self.dedup = True

    def offer(self, score: float, chosen: Sequence[Course], mask: int = 0) -> None:
        """조합 하나를 상위 K개 후보로 제시한다. ``mask``는 조합의 수업 칸(묶기 키에 씀)."""
        if score > self.top_score:
            self.top_score = score
        order = -next(self.sequence)
        if self.merge:
            self._offer_merge(score, order, chosen, mask)
            return
        heap = self.heap
        if len(heap) >= self.k and (score, order) <= heap[0][:2]:
            return
        if self.dedup:
            key = self._key(chosen)
            if key in self.keys:
                return
            self.keys.add(key)
        entry = (score, order, tuple(chosen))
        if len(heap) < self.k:
            heapq.heappush(heap, entry)
        else:
            evicted = heapq.heapreplace(heap, entry)
            if self.dedup:
                self.keys.discard(self._key(evicted[2]))
        if len(heap) >= self.k:
            self.threshold = heap[0][0]

    def _offer_merge(self, score: float, order: int, chosen: Sequence[Course], mask: int) -> None:
        key = self.key_fn(chosen, mask)  # type: ignore[misc]
        best, heap = self.best, self.heap
        current = best.get(key)
        entry = (score, order, key, tuple(chosen))
        if current is not None:
            if score <= current[0]:
                return
            best[key] = entry
            heapq.heappush(heap, entry)  # 예전 항목은 stale로 남김(lazy deletion)
        elif len(best) < self.k:
            best[key] = entry
            heapq.heappush(heap, entry)
        else:
            self._drop_stale()
            if (score, order) <= heap[0][:2]:
                return
            del best[heapq.heappop(heap)[2]]
            best[key] = entry
            heapq.heappush(heap, entry)
        if len(best) >= self.k:
            self._drop_stale()
            self.threshold = heap[0][0]

    def _drop_stale(self) -> None:
        heap, best = self.heap, self.best
        while best.get(heap[0][2]) is not heap[0]:
            heapq.heappop(heap)

    def entries(self) -> list[tuple]:
        """(점수, 순서, ..., 강좌들) 항목을 점수 높은 순(동점은 먼저 찾은 순)으로."""
        items = list(self.best.values()) if self.merge else list(self.heap)
        return sorted(items, key=lambda e: (-e[0], -e[1]))


# ---------------------------------------------------------------------------
# 준비
# ---------------------------------------------------------------------------


def order_groups(
    groups: Sequence[CourseGroup], strategy: str, majors_first: bool = False
) -> list[CourseGroup]:
    """필수 그룹(분반 수 적은 순)을 앞에, 나머지를 정렬 기준대로 뒤에 놓는다.

    ``majors_first``면 선택 그룹 중 전공 그룹을 먼저(각각 정렬 기준대로) 놓는다.
    """
    required = sorted((g for g in groups if g.required), key=lambda g: (len(g.sections), g.code))
    optional = [g for g in groups if not g.required]
    if strategy == ORDER_FEWEST_SECTIONS:
        optional.sort(key=lambda g: (len(g.sections), -g.max_credits, g.code))
    elif strategy == ORDER_LARGEST_CREDITS:
        optional.sort(key=lambda g: (-g.max_credits, len(g.sections), g.code))
    elif strategy != ORDER_INPUT:
        raise ValueError(f"알 수 없는 정렬 기준: {strategy}")
    if majors_first:
        is_major = [any(c.category is Category.MAJOR for c in g.sections) for g in optional]
        optional = [g for g, m in zip(optional, is_major) if m] + [g for g, m in zip(optional, is_major) if not m]
    return required + optional


def _category_max(group: CourseGroup, wanted: Category | None, invert: bool = False) -> float:
    """그룹 분반 중 (해당 이수구분인 / 아닌) 분반의 최대 학점. 없으면 0."""
    values = [
        c.credits
        for c in group.sections
        if wanted is None or ((c.category is wanted) != invert)
    ]
    return max(values, default=0.0)


def _suffix_sums(values: Sequence[float]) -> list[float]:
    """values[i:]의 합 목록(길이 n+1)."""
    sums = [0.0] * (len(values) + 1)
    for i in range(len(values) - 1, -1, -1):
        sums[i] = sums[i + 1] + values[i]
    return sums


def _precheck(groups: Sequence[CourseGroup], options: SolverOptions) -> list[str]:
    """탐색 전에 알 수 있는 모순."""
    problems: list[str] = []
    if not groups:
        return ["후보 강좌가 없습니다(필터 조건을 확인하세요)."]
    required = [g for g in groups if g.required]
    required_min = sum(g.min_credits for g in required)
    if required_min > options.max_credits:
        problems.append(f"필수 과목 학점 합({required_min:g})이 최대 학점({options.max_credits:g})을 넘습니다.")
    if options.max_courses is not None and len(required) > options.max_courses:
        problems.append(f"필수 과목 수({len(required)})가 최대 과목 수({options.max_courses})를 넘습니다.")
    required_online = sum(1 for g in required if all(c.is_online for c in g.sections))
    if options.max_online_courses is not None and required_online > options.max_online_courses:
        problems.append(
            f"필수 과목 중 수업 칸 없는 강좌(원격 등) {required_online}개가 "
            f"최대 {options.max_online_courses}개를 넘습니다."
        )
    # 교양 상한·과목 수 상한을 반영한 최대 가능 학점
    general = sum(_category_max(g, Category.GENERAL) for g in groups)
    others = sum(_category_max(g, Category.GENERAL, invert=True) for g in groups)
    general_used = general if options.max_general_credits is None else min(general, options.max_general_credits)
    reachable = others + general_used
    if options.max_courses is not None:
        largest = sorted((g.max_credits for g in groups), reverse=True)[: options.max_courses]
        reachable = min(reachable, sum(largest))
    if reachable < options.min_credits:
        detail = f"전공·기타 {others:g} + 교양 {general_used:g}"
        if options.max_general_credits is not None and general > options.max_general_credits:
            detail += f", 교양 상한 {options.max_general_credits:g}"
        if options.max_courses is not None:
            detail += f", 최대 {options.max_courses}과목"
        problems.append(
            f"후보를 모두 넣어도 최대 {reachable:g}학점({detail})이라 최소 학점({options.min_credits:g})에 못 미칩니다."
        )
    major = sum(_category_max(g, Category.MAJOR) for g in groups)
    if major < options.min_major_credits:
        problems.append(
            f"전공 후보를 모두 넣어도 {major:g}학점이라 전공 최소 학점({options.min_major_credits:g})에 못 미칩니다."
        )
    return problems


def _required_conflict(groups: Sequence[CourseGroup]) -> str | None:
    """필수 과목끼리 어떤 분반을 골라도 겹치면 설명 문자열."""
    required = [g for g in groups if g.required]
    for choice in itertools.product(*(g.sections for g in required)):
        mask, ok = 0, True
        for course in choice:
            if mask & course.clash_mask:
                ok = False
                break
            mask |= course.time_mask
        if ok:
            return None
    names = ", ".join(f"{g.code} {g.name}" for g in required)
    return f"필수 과목끼리 어떤 분반을 골라도 시간이 겹칩니다: {names}"


@contextmanager
def _recursion_limit(depth: int) -> Iterator[None]:
    """필요하면 재귀 한도를 잠시 올린다."""
    old = sys.getrecursionlimit()
    if depth > old:
        sys.setrecursionlimit(depth)
    try:
        yield
    finally:
        sys.setrecursionlimit(old)


def _within_day_tables(
    sections: Sequence[tuple],
) -> tuple[list[list[float]], list[list[float]], list[list[int]]]:
    """요일 부분집합 D(요일 비트 0~2^N_DAYS-1)별 표 3개.

    Returns:
        other[i][D]: 그룹 i 이후, 요일이 D 안에만 있는 교양 아닌 분반(원격 포함)의 최대 학점 합.
        general[i][D]: 같은 조건의 교양 분반 최대 학점 합.
        next_within[i][D]: i 이후에서 요일이 D 안에만 있는 분반을 가진 첫 그룹(없으면 n).
    """
    subsets = 1 << N_DAYS
    n = len(sections)
    other = [[0.0] * subsets for _ in range(n + 1)]
    general = [[0.0] * subsets for _ in range(n + 1)]
    next_within = [[n] * subsets for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        best_other = [0.0] * subsets
        best_general = [0.0] * subsets
        has_section = [False] * subsets
        for _, credits, _, is_general, _, feat, _, _ in sections[i]:
            days = feat & DAY_FIELD
            target = best_general if is_general else best_other
            for subset in range(subsets):
                if not days & ~subset:
                    has_section[subset] = True
                    if credits > target[subset]:
                        target[subset] = credits
        for subset in range(subsets):
            other[i][subset] = other[i + 1][subset] + best_other[subset]
            general[i][subset] = general[i + 1][subset] + best_general[subset]
            next_within[i][subset] = i if has_section[subset] else next_within[i + 1][subset]
    return other, general, next_within


# ---------------------------------------------------------------------------
# 탐색
# ---------------------------------------------------------------------------


def _search(
    ordered: Sequence[CourseGroup],
    options: SolverOptions,
    scorer: Scorer | None,
    score_fn: ScoreFn | None,
    top: _TopK,
    stats: _Stats,
    deadline: float | None,
    progress: ProgressFn | None = None,
    start: float = 0.0,
    phase: int = 1,
) -> bool:
    """정해진 그룹 순서로 한 번 탐색한다. 끝까지 돌면 True, 시간 제한에 걸리면 False.

    progress를 주면 config.SOLVER_PROGRESS_INTERVAL_SEC마다 진행 상황(시작 ``start``부터 지난 시간,
    단계를 합친 노드·조합 수, 지금 1위 점수)을 넘긴다.
    """
    n = len(ordered)
    n_required = sum(1 for g in ordered if g.required)

    def features(course: Course) -> tuple[int, int]:
        return scorer.section_features(course) if scorer is not None else (0, 0)

    sections = [
        tuple(
            (
                c.time_mask,
                c.credits,
                c.category is Category.MAJOR,
                c.category is Category.GENERAL,
                c.is_online,
                *features(c),
                c,
            )
            for c in g.sections
        )
        for g in ordered
    ]
    # 시간 충돌은 '후보의 clash_mask & 고른 강좌들의 time_mask'로 본다(같은 요일 다른 교시라도
    # 실제 시각이 겹치면 충돌). 평일처럼 교시끼리 안 겹치면 clash_mask == time_mask.
    clash = [tuple(c.clash_mask for c in g.sections) for g in ordered]
    is_required = [g.required for g in ordered]
    suf_major = _suffix_sums([_category_max(g, Category.MAJOR) for g in ordered])
    suf_general = _suffix_sums([_category_max(g, Category.GENERAL) for g in ordered])
    suf_other = _suffix_sums([_category_max(g, Category.GENERAL, invert=True) for g in ordered])
    suf_total = [a + b for a, b in zip(suf_other, suf_general)]
    suf_max_single = [0.0] * (n + 1)
    suf_min_section = [math.inf] * (n + 1)
    for i in range(n - 1, -1, -1):
        suf_max_single[i] = max(suf_max_single[i + 1], ordered[i].max_credits)
        suf_min_section[i] = min(suf_min_section[i + 1], ordered[i].min_credits)

    min_cr, max_cr = options.min_credits, options.max_credits
    min_major = options.min_major_credits
    need_major = min_major > 0
    cap_general = options.max_general_credits is not None
    max_gen = options.max_general_credits if cap_general else math.inf
    has_max_n = options.max_courses is not None
    max_n = options.max_courses if has_max_n else n + 1
    max_online = n + 1 if options.max_online_courses is None else options.max_online_courses
    p_upper, p_lower, p_conflict = (
        options.prune_credit_upper,
        options.prune_credit_lower,
        options.prune_conflict,
    )
    use_scorer = scorer is not None
    evaluate = scorer.evaluate if scorer is not None else None
    upper_bound = scorer.upper_bound if scorer is not None else None
    p_score = use_scorer and options.prune_score
    new_day_penalty = scorer.new_day_penalty if scorer is not None else ()
    within_other, within_general, next_within = _within_day_tables(sections) if p_score else ([], [], [])
    check_mask = config.SOLVER_TIME_CHECK_MASK
    offer = top.offer
    watch = deadline is not None or progress is not None  # 시각을 볼 일이 있을 때만 perf_counter를 부른다
    next_report = [time.perf_counter() + config.SOLVER_PROGRESS_INTERVAL_SEC]

    chosen: list[Course] = []
    nodes = solutions = score_pruned = 0

    def report(now: float) -> None:
        next_report[0] = now + config.SOLVER_PROGRESS_INTERVAL_SEC
        best = top.top_score if top.top_score != -math.inf else None
        progress(SearchProgress(now - start, stats.nodes + nodes, stats.solutions + solutions, best, phase))  # type: ignore[misc]

    def leaf(
        mask: int, cr: float, major: float, general: float, count: int, online: int, feat: int,
        adjacent: int, conflict: bool,
    ) -> None:
        """모든 그룹을 정한 상태: 제약을 모두 만족하면 해로 기록."""
        nonlocal solutions
        if (
            conflict
            or count == 0
            or cr < min_cr
            or cr > max_cr
            or major < min_major
            or general > max_gen
            or count > max_n
            or online > max_online
        ):
            return
        solutions += 1
        if use_scorer:
            offer(evaluate(mask, feat, adjacent), chosen, mask)
        else:
            offer(cr if score_fn is None else score_fn(chosen), chosen, mask)

    def dfs(
        i: int, mask: int, cr: float, major: float, general: float, count: int, online: int,
        feat: int, adjacent: int, conflict: bool,
    ) -> None:
        nonlocal nodes, score_pruned
        nodes += 1
        if watch and not nodes & check_mask:
            now = time.perf_counter()
            if deadline is not None and now > deadline:
                raise _SearchTimeout
            if progress is not None and now >= next_report[0]:
                report(now)
        if p_lower:
            rest = suf_other[i] + min(suf_general[i], max_gen - general) if cap_general else suf_total[i]
            if has_max_n:
                rest = min(rest, (max_n - count) * suf_max_single[i])
            if cr + rest < min_cr or (need_major and major + suf_major[i] < min_major):
                return
        same_days = False  # True면 지금 요일 안의 분반만 더해 볼 가치가 있다
        threshold = top.threshold
        if p_score and threshold != -math.inf:
            bound = upper_bound(mask, feat, adjacent)
            if bound <= threshold:
                score_pruned += 1
                return
            days = feat & DAY_FIELD
            if bound - new_day_penalty[days.bit_count()] <= threshold:
                general_rest = within_general[i][days]
                if cap_general:
                    general_rest = min(general_rest, max_gen - general)
                if cr + within_other[i][days] + general_rest < min_cr:
                    score_pruned += 1
                    return
                same_days = True
        if i == n:
            leaf(mask, cr, major, general, count, online, feat, adjacent, conflict)
            return
        if p_upper and i >= n_required and (count >= max_n or cr + suf_min_section[i] > max_cr):
            # 남은 선택 그룹은 모두 '선택 안 함'뿐
            leaf(mask, cr, major, general, count, online, feat, adjacent, conflict)
            return
        if same_days and i >= n_required:
            jump = next_within[i][feat & DAY_FIELD]
            if jump > i:  # i..jump-1 그룹은 새 요일을 여는 분반뿐 → 모두 '선택 안 함'
                dfs(jump, mask, cr, major, general, count, online, feat, adjacent, conflict)
                return
        for (smask, scr, is_major, is_general, is_online, sfeat, sadjacent, course), sclash in zip(
            sections[i], clash[i]
        ):
            if same_days and sfeat & DAY_FIELD & ~feat:
                continue
            ncr = cr + scr
            ngen = general + scr if is_general else general
            nonline = online + is_online
            if p_upper and (ncr > max_cr or ngen > max_gen or count >= max_n or nonline > max_online):
                continue
            hit = sclash & mask
            if hit and p_conflict:
                continue
            chosen.append(course)
            dfs(
                i + 1, mask | smask, ncr, major + scr if is_major else major, ngen, count + 1, nonline,
                feat | sfeat, adjacent + sadjacent, conflict or hit != 0,
            )
            chosen.pop()
        if not is_required[i]:
            dfs(i + 1, mask, cr, major, general, count, online, feat, adjacent, conflict)

    try:
        dfs(0, 0, 0.0, 0.0, 0.0, 0, 0, 0, 0, False)
        return True
    except _SearchTimeout:
        return False
    finally:
        stats.nodes += nodes
        stats.solutions += solutions
        stats.score_pruned += score_pruned


def solve(
    groups: Sequence[CourseGroup],
    options: SolverOptions = SolverOptions(),
    score_fn: ScoreFn | None = None,
    scorer: Scorer | None = None,
    progress: ProgressFn | None = None,
) -> SolveResult:
    """조건을 모두 만족하는 조합을 찾아 점수 상위 K개를 돌려준다.

    Args:
        groups: 필터를 거친 과목 그룹(filters.apply_filters 결과).
        options: 탐색 조건.
        score_fn: 조합(강좌 목록) → 점수. 높을수록 좋다. scorer가 있으면 무시.
        scorer: 선호도 점수(scorer.Scorer). 점수 상한 가지치기와 항목별 점수가 켜진다.
            score_fn과 scorer가 모두 없으면 점수는 총학점.
        progress: 진행 상황을 받을 함수(화면 진행 표시). 탐색이 짧으면 한 번도 불리지 않을 수 있다.
    """
    options.validate()
    start = time.perf_counter()
    problems = _precheck(groups, options)
    top = _TopK(options.top_k, _merge_key(options))
    stats = _Stats()
    timed_out = False
    phases = 0

    if not problems:
        deadline = None if options.timeout_sec is None else start + options.timeout_sec
        if options.majors_first is None and options.min_major_credits > 0:
            if deadline is None:
                plan = [(True, None)]
            else:
                plan = [(True, start + options.timeout_sec * PRIMARY_PHASE_SHARE), (False, deadline)]
        else:
            plan = [(bool(options.majors_first), deadline)]
        with _recursion_limit(len(groups) + RECURSION_MARGIN):
            for index, (majors_first, phase_deadline) in enumerate(plan):
                phases += 1
                if index:
                    top.enable_dedup()
                ordered = order_groups(groups, options.group_order, majors_first)
                if _search(ordered, options, scorer, score_fn, top, stats, phase_deadline, progress, start, phases):
                    timed_out = False
                    break
                timed_out = True

    by_code = {c.code: g for g in groups for c in g.sections}
    combinations = []
    for entry in top.entries():
        courses = tuple(sorted(entry[-1], key=lambda c: c.code))
        count, alternatives, blocks = 1, (), ()
        if options.merge_section_variants:
            count = count_variants(by_code, frozenset(c.code for c in courses), options)
        elif options.merge_same_layout:
            count, alternatives = layout_alternatives(courses, groups, options)
            blocks = alternative_blocks(courses, groups)
        combinations.append(
            Combination(
                courses,
                entry[0],
                count,
                scorer.breakdown(courses) if scorer is not None else None,
                alternatives,
                blocks,
            )
        )
    if not problems and stats.solutions == 0 and not timed_out:
        problems.append("조건을 모두 만족하는 조합이 없습니다.")
        conflict_note = _required_conflict(groups)
        if conflict_note:
            problems.append(conflict_note)
    return SolveResult(
        combinations=combinations,
        nodes=stats.nodes,
        solutions=stats.solutions,
        elapsed_sec=time.perf_counter() - start,
        timed_out=timed_out,
        group_count=len(groups),
        problems=problems,
        score_pruned=stats.score_pruned,
        phases=phases,
    )


def violations(courses: Sequence[Course], options: SolverOptions) -> list[str]:
    """조합이 어긴 제약 목록(빈 목록이면 유효). 테스트·검증용."""
    found: list[str] = []
    codes = [c.code for c in courses]
    if len(codes) != len(set(codes)):
        found.append("같은 과목코드 중복")
    mask = 0
    for course in courses:
        if mask & course.clash_mask:
            found.append(f"시간 충돌: {course.code}-{course.section}")
        mask |= course.time_mask
    credits = sum(c.credits for c in courses)
    if not options.min_credits <= credits <= options.max_credits:
        found.append(f"학점 범위 밖: {credits:g}")
    major = sum(c.credits for c in courses if c.category is Category.MAJOR)
    if major < options.min_major_credits:
        found.append(f"전공 학점 부족: {major:g}")
    general = sum(c.credits for c in courses if c.category is Category.GENERAL)
    if options.max_general_credits is not None and general > options.max_general_credits:
        found.append(f"교양 학점 초과: {general:g}")
    if options.max_courses is not None and len(courses) > options.max_courses:
        found.append(f"과목 수 초과: {len(courses)}")
    online = sum(1 for c in courses if c.is_online)
    if options.max_online_courses is not None and online > options.max_online_courses:
        found.append(f"수업 칸 없는 강좌 수 초과: {online}")
    if not courses:
        found.append("빈 조합")
    return found


def count_variants(
    groups_by_code: dict[str, CourseGroup], codes: frozenset[str], options: SolverOptions
) -> int:
    """과목 구성 ``codes``로 만들 수 있는 유효한 분반 조합 수."""
    count = 0
    choices = [[s for s in groups_by_code[code].sections if s.code == code] for code in sorted(codes)]
    for choice in itertools.product(*choices):
        if not violations(choice, options):
            count += 1
    return count


def _merge_key(options: SolverOptions) -> Callable[[Sequence[Course], int], object] | None:
    """묶기 모드의 묶음 키."""
    if options.merge_section_variants:
        return lambda chosen, mask: frozenset(c.code for c in chosen)
    if options.merge_same_layout:
        return lambda chosen, mask: (
            mask,
            frozenset(c.key for c in chosen if c.category is not Category.GENERAL),
        )
    return None


def alternative_blocks(
    courses: Sequence[Course], groups: Sequence[CourseGroup]
) -> tuple[tuple[str, int, tuple[Course, ...]], ...]:
    """대표 조합의 교양 칸마다 같은 칸(요일·교시가 똑같음)을 채울 수 있는 교양 강좌 목록(표시용).

    원격 교양은 "원격" 한 칸으로 묶고, 대표 조합에 든 원격 교양 수를 '고를 과목 수'로 둔다.
    학점·상한까지 맞춘 정확한 대안 수는 layout_alternatives가 센다.
    """
    from timetable.parser import format_slots

    fixed = [c for c in courses if c.category is not Category.GENERAL]
    fixed_codes = {c.code for c in fixed}
    fixed_mask = 0
    for course in fixed:
        fixed_mask |= course.time_mask
    pool = [
        s for g in groups for s in g.sections
        if s.category is Category.GENERAL and s.code not in fixed_codes and not s.clash_mask & fixed_mask
    ]
    blocks: list[tuple[str, int, tuple[Course, ...]]] = []
    general = [c for c in courses if c.category is Category.GENERAL]
    for course in general:
        if course.is_online:
            continue
        options = {s.code: s for s in pool if s.time_mask == course.time_mask}
        blocks.append((format_slots(course.slots), 1, tuple(sorted(options.values(), key=lambda c: c.name))))
    online = sum(1 for c in general if c.is_online)
    if online:
        options = {s.code: s for s in pool if s.is_online}
        blocks.append(("원격", online, tuple(sorted(options.values(), key=lambda c: c.name))))
    return tuple(blocks)


def layout_alternatives(
    courses: Sequence[Course],
    groups: Sequence[CourseGroup],
    options: SolverOptions,
    limit: int = config.LAYOUT_ALTERNATIVES_LIMIT,
    kept: int = config.LAYOUT_ALTERNATIVES_KEPT,
) -> tuple[int, tuple[tuple[Course, ...], ...]]:
    """시간표 모양이 같은 교양 대안: 교양 아닌 과목은 그대로 두고, 같은 칸을 정확히 채우는
    교양 조합(원격 교양 포함)을 모두 센다. 반환: (개수(최대 limit), 앞의 kept개 대안)."""
    fixed = [c for c in courses if c.category is not Category.GENERAL]
    fixed_codes = {c.code for c in fixed}
    fixed_mask = 0
    for course in fixed:
        fixed_mask |= course.time_mask
    full_mask = 0
    for course in courses:
        full_mask |= course.time_mask
    target = full_mask & ~fixed_mask
    candidates: list[list[Course]] = []
    for group in groups:
        sections = [
            s for s in group.sections
            if s.category is Category.GENERAL
            and s.code not in fixed_codes
            and not s.time_mask & ~target
            and not s.clash_mask & fixed_mask
        ]
        if sections:
            candidates.append(sections)
    reach = [0] * (len(candidates) + 1)
    for i in range(len(candidates) - 1, -1, -1):
        union = 0
        for s in candidates[i]:
            union |= s.time_mask
        reach[i] = reach[i + 1] | union
    found: list[tuple[Course, ...]] = []
    count = 0
    chosen: list[Course] = []
    max_online = math.inf if options.max_online_courses is None else options.max_online_courses
    max_general = math.inf if options.max_general_credits is None else options.max_general_credits
    max_courses = math.inf if options.max_courses is None else options.max_courses
    base_credits = sum(c.credits for c in fixed)
    base_online = sum(1 for c in fixed if c.is_online)

    def dfs(i: int, remaining: int, used: int, credits: float, general: float, online: int) -> None:
        # 학점·교양 학점·원격 수·과목 수 상한을 넘는 가지는 바로 자른다(잎에서만 보면 원격 교양
        # 수십 개의 '넣기/빼기'가 2^n으로 늘어난다).
        nonlocal count
        if count >= limit or remaining & ~reach[i]:
            return
        if i == len(candidates):
            if not remaining and not violations([*fixed, *chosen], options):
                count += 1
                if len(found) < kept:
                    found.append(tuple(sorted(chosen, key=lambda c: c.code)))
            return
        for section in candidates[i]:
            if section.time_mask & ~remaining or section.clash_mask & used:
                continue
            new_credits = credits + section.credits
            new_online = online + section.is_online
            if (
                new_credits > options.max_credits
                or general + section.credits > max_general
                or new_online > max_online
                or len(fixed) + len(chosen) + 1 > max_courses
            ):
                continue
            chosen.append(section)
            dfs(i + 1, remaining & ~section.time_mask, used | section.time_mask, new_credits,
                general + section.credits, new_online)
            chosen.pop()
        dfs(i + 1, remaining, used, credits, general, online)

    dfs(0, target, fixed_mask, base_credits, 0.0, base_online)
    return count, tuple(found)


# ---------------------------------------------------------------------------
# 명령행
# ---------------------------------------------------------------------------


def _codes(text: str | None) -> frozenset[str]:
    return frozenset(t.strip().upper() for t in (text or "").split(",") if t.strip())


def main(argv: list[str] | None = None) -> None:
    """명령행 진입점: 엑셀 → 필터 → 탐색 → 상위 조합(항목별 점수 포함) 출력."""
    from timetable.filters import FilterOptions, apply_filters
    from timetable.loader import load_course_table
    from timetable.parser import build_courses, format_slots

    cli = argparse.ArgumentParser(description="시간표 조합 탐색")
    cli.add_argument("path", type=Path)
    cli.add_argument("--dept", action="append", default=[], help="개설학과(여러 번 지정 가능)")
    cli.add_argument("--grade", type=int, action="append", default=[])
    cli.add_argument("--min", type=float, default=config.DEFAULT_MIN_CREDITS, dest="min_credits")
    cli.add_argument("--max", type=float, default=config.DEFAULT_MAX_CREDITS, dest="max_credits")
    cli.add_argument("--min-major", type=float, default=0.0)
    cli.add_argument("--max-general", type=float, default=None)
    cli.add_argument("--max-courses", type=int, default=None)
    cli.add_argument("--max-online", type=int, default=config.DEFAULT_MAX_ONLINE_COURSES,
                     help="수업 칸 없는 강좌(원격 등) 최대 수. 음수면 제한 없음")
    cli.add_argument("--free-days", default="", help="공강 요일. 예: 금 또는 월,금")
    cli.add_argument("--avoid", default="", help="기피 교시. 예: 0,1,9")
    cli.add_argument("--require", default="", help="필수 과목코드(쉼표)")
    cli.add_argument("--exclude", default="", help="제외 과목코드(쉼표)")
    cli.add_argument("--night", choices=("auto", "yes", "no"), default="auto")
    cli.add_argument("--other", action="store_true", help="일반선택·교직 포함")
    cli.add_argument("--timeout", type=float, default=config.DEFAULT_TIMEOUT_SEC)
    cli.add_argument("--top", type=int, default=5)
    cli.add_argument("--order", choices=GROUP_ORDERS, default=config.DEFAULT_GROUP_ORDER)
    cli.add_argument("--merge", action="store_true", help="분반만 다른 조합 묶기")
    for key in config.SCORE_KEYS:
        cli.add_argument(f"--w-{key}", type=float, default=config.DEFAULT_SCORE_WEIGHTS[key],
                         help=f"{config.SCORE_LABELS[key]} 가중치")
    cli.add_argument("--consecutive", choices=(config.CONSECUTIVE_MINIMIZE, config.CONSECUTIVE_MAX_RUN),
                     default=config.DEFAULT_CONSECUTIVE_MODE)
    cli.add_argument("--max-run", type=int, default=config.DEFAULT_MAX_CONSECUTIVE,
                     help="연강 max_run 모드의 허용 연속 교시")
    args = cli.parse_args(argv)

    courses = build_courses(load_course_table(args.path).table).courses
    filter_options = FilterOptions(
        departments=frozenset(args.dept),
        grades=frozenset(args.grade),
        include_other=args.other,
        include_night={"auto": None, "yes": True, "no": False}[args.night],
        free_days=frozenset(config.DAYS.index(d.strip()) for d in args.free_days.split(",") if d.strip()),
        avoid_periods=frozenset(int(p) for p in args.avoid.split(",") if p.strip()),
        required_codes=_codes(args.require),
        excluded_codes=_codes(args.exclude),
    )
    filtered = apply_filters(courses, filter_options)
    print(
        f"[필터] 그룹 {len(filtered.groups)}개 / 분반 {filtered.section_count}개, 캠퍼스 "
        f"{sorted(filtered.campuses) if filtered.campuses else '전체'}, 야간 포함 {filtered.include_night}, "
        f"제거 {dict(filtered.removed_counts())}"
    )
    for problem in filtered.problems:
        print(f"  ! {problem}")
    options = SolverOptions(
        min_credits=args.min_credits,
        max_credits=args.max_credits,
        min_major_credits=args.min_major,
        max_general_credits=args.max_general,
        max_courses=args.max_courses,
        max_online_courses=None if args.max_online < 0 else args.max_online,
        top_k=args.top,
        timeout_sec=args.timeout,
        group_order=args.order,
        merge_section_variants=args.merge,
    )
    scorer = Scorer(
        ScoreOptions(
            weights={key: getattr(args, f"w_{key}") for key in config.SCORE_KEYS},
            consecutive_mode=args.consecutive,
            max_consecutive=args.max_run,
        )
    )
    result = solve(filtered.groups, options, scorer=scorer)
    status = "시간 제한으로 중단(지금까지 찾은 결과)" if result.timed_out else "완료"
    print(
        f"[탐색] {status}: 노드 {result.nodes:,}개, 평가한 조합 {result.solutions:,}개, "
        f"점수 가지치기 {result.score_pruned:,}회, {result.elapsed_sec:.2f}초"
    )
    for problem in result.problems:
        print(f"  ! {problem}")
    for rank, combo in enumerate(result.combinations, start=1):
        extra = f", 분반 조합 {combo.variant_count}개" if options.merge_section_variants else ""
        breakdown = combo.breakdown
        print(
            f"\n#{rank} {combo.score:.2f}점({breakdown.percent:.0f}%) / {combo.credits:g}학점"
            f"(전공 {combo.major_credits:g}){extra}"
        )
        print("   " + ", ".join(f"{i.label} {i.raw_text}({i.value:.2f})" for i in breakdown.items))
        for c in combo.courses:
            when = format_slots(c.slots) or c.time_status.value
            print(f"   {c.code}-{c.section} {c.name} ({c.credits:g}, {c.category_raw}) {when}")


if __name__ == "__main__":
    main()
