"""시간표 조합 탐색(백트래킹 + 가지치기 + 상위 K개 유지).

탐색 트리:
    필수 과목 그룹을 먼저 배치하고(분반 중 1개, '선택 안 함' 없음), 나머지 그룹은 정렬 기준
    순서대로 '분반 중 1개' 또는 '선택 안 함'으로 분기한다. 노드 = dfs 호출 1회.

가지치기(``SolverOptions.prune_*``로 각각 끌 수 있음 → 성능 비교용):
    1. 학점 상한(prune_credit_upper): 분반을 넣으면 최대 학점·교양 최대 학점·최대 과목 수를
       넘는 가지는 즉시 중단. 남은 그룹 중 어느 분반도 더 넣을 수 없으면(학점 또는 과목 수가 꽉 참)
       나머지는 모두 '선택 안 함'이므로 바로 잎(leaf)으로 판정한다.
    2. 학점 하한(prune_credit_lower): 현재 학점 + 남은 그룹 최대 학점 합(suffix sum, 교양 상한과
       과목 수 상한을 반영)이 최소 학점에 못 미치면 중단. 전공 최소 학점도 같은 방식.
    3. 시간 충돌(prune_conflict): (현재 mask & 후보 mask) != 0이면 그 분반은 건너뜀.
    끈 가지치기의 조건은 잎에서 검사하므로 결과 집합은 항상 같다.

결과:
    점수(score_fn, Phase 4에서 선호도 점수로 교체. 기본은 총학점) 상위 K개를 min-heap으로 유지한다.
    동점이면 먼저 찾은 조합을 남긴다. ``merge_section_variants``를 켜면 과목 구성이 같고 분반만 다른
    조합을 하나로 묶어(가장 높은 점수의 분반 조합을 대표로) 서로 다른 과목 구성 상위 K개를 고른다.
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

ORDER_FEWEST_SECTIONS = "fewest_sections"
ORDER_LARGEST_CREDITS = "largest_credits"
ORDER_INPUT = "input"
GROUP_ORDERS = (ORDER_FEWEST_SECTIONS, ORDER_LARGEST_CREDITS, ORDER_INPUT)

ScoreFn = Callable[[Sequence[Course]], float]

#: 재귀 깊이 = 그룹 수 + 여유분. 호출하는 쪽(Streamlit, pytest 등)의 스택 깊이를 넉넉히 감안한다.
#: Python 3.11+는 파이썬 함수 재귀가 C 스택을 쓰지 않아 한도를 올려도 안전하다.
RECURSION_MARGIN = 1000


@dataclass(frozen=True)
class SolverOptions:
    """탐색 조건.

    Attributes:
        min_credits, max_credits: 총학점 범위(포함).
        min_major_credits: 전공 최소 학점(0이면 제약 없음).
        max_general_credits: 교양 최대 학점(None이면 제약 없음).
        max_courses: 최대 과목 수(None이면 제약 없음).
        top_k: 남길 결과 수.
        timeout_sec: 탐색 시간 제한(초). None이면 무제한. 넘으면 그때까지의 상위 K개를 돌려준다.
        group_order: 선택 그룹 정렬 기준(GROUP_ORDERS).
        prune_credit_upper, prune_credit_lower, prune_conflict: 가지치기 on/off.
        merge_section_variants: 과목 구성이 같고 분반만 다른 조합을 하나로 묶기.
    """

    min_credits: float = config.DEFAULT_MIN_CREDITS
    max_credits: float = config.DEFAULT_MAX_CREDITS
    min_major_credits: float = 0.0
    max_general_credits: float | None = None
    max_courses: int | None = None
    top_k: int = config.DEFAULT_TOP_K
    timeout_sec: float | None = None
    group_order: str = config.DEFAULT_GROUP_ORDER
    prune_credit_upper: bool = True
    prune_credit_lower: bool = True
    prune_conflict: bool = True
    merge_section_variants: bool = False

    def validate(self) -> None:
        """조건이 모순이면 ValueError."""
        if self.min_credits < 0 or self.max_credits < self.min_credits:
            raise ValueError(f"학점 범위가 잘못됐습니다: {self.min_credits}~{self.max_credits}")
        if self.top_k < 1:
            raise ValueError("결과 개수(top_k)는 1 이상이어야 합니다.")
        if self.max_courses is not None and self.max_courses < 1:
            raise ValueError("최대 과목 수는 1 이상이어야 합니다.")
        if self.max_general_credits is not None and self.max_general_credits < 0:
            raise ValueError("교양 최대 학점은 0 이상이어야 합니다.")
        if self.timeout_sec is not None and self.timeout_sec <= 0:
            raise ValueError("시간 제한은 0보다 커야 합니다.")
        if self.group_order not in GROUP_ORDERS:
            raise ValueError(f"그룹 정렬 기준은 {GROUP_ORDERS} 중 하나여야 합니다.")

    def without_pruning(self) -> "SolverOptions":
        """가지치기를 모두 끈 복사본(성능 비교용)."""
        return replace(self, prune_credit_upper=False, prune_credit_lower=False, prune_conflict=False)


@dataclass(frozen=True)
class Combination:
    """시간표 조합 하나."""

    courses: tuple[Course, ...]  # 과목코드 순
    score: float
    variant_count: int = 1  # merge_section_variants일 때, 같은 과목 구성의 분반 조합 수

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
    solutions: int  # 조건을 만족한 조합 수(분반 조합 단위, 상위 K개로 자르기 전)
    elapsed_sec: float
    timed_out: bool
    group_count: int
    problems: list[str] = field(default_factory=list)


class _SearchTimeout(Exception):
    """탐색 시간 제한 초과(내부용)."""


# ---------------------------------------------------------------------------
# 준비
# ---------------------------------------------------------------------------


def order_groups(groups: Sequence[CourseGroup], strategy: str) -> list[CourseGroup]:
    """필수 그룹(분반 수 적은 순)을 앞에, 나머지를 정렬 기준대로 뒤에 놓는다."""
    required = sorted((g for g in groups if g.required), key=lambda g: (len(g.sections), g.code))
    optional = [g for g in groups if not g.required]
    if strategy == ORDER_FEWEST_SECTIONS:
        optional.sort(key=lambda g: (len(g.sections), -g.max_credits, g.code))
    elif strategy == ORDER_LARGEST_CREDITS:
        optional.sort(key=lambda g: (-g.max_credits, len(g.sections), g.code))
    elif strategy != ORDER_INPUT:
        raise ValueError(f"알 수 없는 정렬 기준: {strategy}")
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
            if mask & course.time_mask:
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


# ---------------------------------------------------------------------------
# 탐색
# ---------------------------------------------------------------------------


def solve(
    groups: Sequence[CourseGroup],
    options: SolverOptions = SolverOptions(),
    score_fn: ScoreFn | None = None,
) -> SolveResult:
    """조건을 모두 만족하는 조합을 찾아 점수 상위 K개를 돌려준다.

    Args:
        groups: 필터를 거친 과목 그룹(filters.apply_filters 결과).
        options: 탐색 조건.
        score_fn: 조합(강좌 목록) → 점수. 높을수록 좋다. None이면 총학점.
    """
    options.validate()
    start = time.perf_counter()
    problems = _precheck(groups, options)
    ordered = order_groups(groups, options.group_order)
    n = len(ordered)
    n_required = sum(1 for g in ordered if g.required)

    sections = [
        tuple(
            (c.time_mask, c.credits, c.category is Category.MAJOR, c.category is Category.GENERAL, c)
            for c in g.sections
        )
        for g in ordered
    ]
    is_required = [g.required for g in ordered]
    suf_major = _suffix_sums([_category_max(g, Category.MAJOR) for g in ordered])
    suf_general = _suffix_sums([_category_max(g, Category.GENERAL) for g in ordered])
    suf_other = _suffix_sums([_category_max(g, Category.GENERAL, invert=True) for g in ordered])
    suf_max_single = [0.0] * (n + 1)
    suf_min_section = [math.inf] * (n + 1)
    for i in range(n - 1, -1, -1):
        suf_max_single[i] = max(suf_max_single[i + 1], ordered[i].max_credits)
        suf_min_section[i] = min(suf_min_section[i + 1], ordered[i].min_credits)

    suf_total = [a + b for a, b in zip(suf_other, suf_general)]
    min_cr, max_cr = options.min_credits, options.max_credits
    min_major = options.min_major_credits
    need_major = min_major > 0
    cap_general = options.max_general_credits is not None
    max_gen = options.max_general_credits if cap_general else math.inf
    has_max_n = options.max_courses is not None
    max_n = options.max_courses if has_max_n else n + 1
    p_upper, p_lower, p_conflict = (
        options.prune_credit_upper,
        options.prune_credit_lower,
        options.prune_conflict,
    )
    top_k, merge = options.top_k, options.merge_section_variants
    deadline = None if options.timeout_sec is None else start + options.timeout_sec
    check_mask = config.SOLVER_TIME_CHECK_MASK

    chosen: list[Course] = []
    heap: list[tuple] = []
    best: dict[frozenset[str], tuple] = {}  # merge 모드: 과목 구성 → 현재 대표 항목
    sequence = itertools.count()
    nodes = 0
    solutions = 0

    def offer(score: float) -> None:
        """조합 하나를 상위 K개 후보로 제시한다."""
        order = -next(sequence)  # 동점이면 먼저 찾은 조합이 이긴다
        if not merge:
            if len(heap) < top_k:
                heapq.heappush(heap, (score, order, tuple(chosen)))
            elif (score, order) > heap[0][:2]:
                heapq.heapreplace(heap, (score, order, tuple(chosen)))
            return
        key = frozenset(c.code for c in chosen)
        current = best.get(key)
        if current is not None:
            if score > current[0]:
                entry = (score, order, key, tuple(chosen))
                best[key] = entry
                heapq.heappush(heap, entry)  # 예전 항목은 stale로 남김(lazy deletion)
            return
        entry = (score, order, key, tuple(chosen))
        if len(best) < top_k:
            best[key] = entry
            heapq.heappush(heap, entry)
            return
        while best.get(heap[0][2]) is not heap[0]:
            heapq.heappop(heap)
        if (score, order) > heap[0][:2]:
            evicted = heapq.heappop(heap)
            del best[evicted[2]]
            best[key] = entry
            heapq.heappush(heap, entry)

    def leaf(cr: float, major: float, general: float, count: int, conflict: bool) -> None:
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
        ):
            return
        solutions += 1
        offer(cr if score_fn is None else score_fn(chosen))

    def dfs(i: int, mask: int, cr: float, major: float, general: float, count: int, conflict: bool) -> None:
        nonlocal nodes
        nodes += 1
        if deadline is not None and not nodes & check_mask and time.perf_counter() > deadline:
            raise _SearchTimeout
        if p_lower:
            rest = suf_other[i] + min(suf_general[i], max_gen - general) if cap_general else suf_total[i]
            if has_max_n:
                rest = min(rest, (max_n - count) * suf_max_single[i])
            if cr + rest < min_cr or (need_major and major + suf_major[i] < min_major):
                return
        if i == n:
            leaf(cr, major, general, count, conflict)
            return
        if p_upper and i >= n_required and (count >= max_n or cr + suf_min_section[i] > max_cr):
            leaf(cr, major, general, count, conflict)  # 남은 선택 그룹은 모두 '선택 안 함'뿐
            return
        for smask, scr, is_major, is_general, course in sections[i]:
            ncr = cr + scr
            ngen = general + scr if is_general else general
            if p_upper and (ncr > max_cr or ngen > max_gen or count >= max_n):
                continue
            hit = smask & mask
            if hit and p_conflict:
                continue
            chosen.append(course)
            dfs(i + 1, mask | smask, ncr, major + scr if is_major else major, ngen, count + 1, conflict or hit != 0)
            chosen.pop()
        if not is_required[i]:
            dfs(i + 1, mask, cr, major, general, count, conflict)

    timed_out = False
    if not problems:
        try:
            with _recursion_limit(n + RECURSION_MARGIN):
                dfs(0, 0, 0.0, 0.0, 0.0, 0, False)
        except _SearchTimeout:
            timed_out = True

    entries = list(best.values()) if merge else heap
    entries = sorted(entries, key=lambda e: (-e[0], -e[1]))
    by_code = {g.code: g for g in ordered}
    combinations = [
        Combination(
            tuple(sorted(e[-1], key=lambda c: c.code)),
            e[0],
            count_variants(by_code, e[2], options) if merge else 1,
        )
        for e in entries
    ]
    if not problems and solutions == 0 and not timed_out:
        problems.append("조건을 모두 만족하는 조합이 없습니다.")
        conflict_note = _required_conflict(ordered)
        if conflict_note:
            problems.append(conflict_note)
    return SolveResult(
        combinations=combinations,
        nodes=nodes,
        solutions=solutions,
        elapsed_sec=time.perf_counter() - start,
        timed_out=timed_out,
        group_count=n,
        problems=problems,
    )


def violations(courses: Sequence[Course], options: SolverOptions) -> list[str]:
    """조합이 어긴 제약 목록(빈 목록이면 유효). 테스트·검증용."""
    found: list[str] = []
    codes = [c.code for c in courses]
    if len(codes) != len(set(codes)):
        found.append("같은 과목코드 중복")
    mask = 0
    for course in courses:
        if mask & course.time_mask:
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
    if not courses:
        found.append("빈 조합")
    return found


def count_variants(
    groups_by_code: dict[str, CourseGroup], codes: frozenset[str], options: SolverOptions
) -> int:
    """과목 구성 ``codes``로 만들 수 있는 유효한 분반 조합 수."""
    count = 0
    for choice in itertools.product(*(groups_by_code[code].sections for code in sorted(codes))):
        if not violations(choice, options):
            count += 1
    return count


# ---------------------------------------------------------------------------
# 명령행
# ---------------------------------------------------------------------------


def _codes(text: str | None) -> frozenset[str]:
    return frozenset(t.strip().upper() for t in (text or "").split(",") if t.strip())


def main(argv: list[str] | None = None) -> None:
    """명령행 진입점: 엑셀 → 필터 → 탐색 → 상위 조합 출력."""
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
        top_k=args.top,
        timeout_sec=args.timeout,
        group_order=args.order,
        merge_section_variants=args.merge,
    )
    result = solve(filtered.groups, options)
    status = "시간 제한으로 중단(지금까지 찾은 결과)" if result.timed_out else "완료"
    print(
        f"[탐색] {status}: 노드 {result.nodes:,}개, 조합 {result.solutions:,}개, "
        f"{result.elapsed_sec:.2f}초"
    )
    for problem in result.problems:
        print(f"  ! {problem}")
    for rank, combo in enumerate(result.combinations, start=1):
        extra = f", 분반 조합 {combo.variant_count}개" if options.merge_section_variants else ""
        print(f"\n#{rank} 점수 {combo.score:g} / {combo.credits:g}학점(전공 {combo.major_credits:g}){extra}")
        for c in combo.courses:
            when = format_slots(c.slots) or c.time_status.value
            print(f"   {c.code}-{c.section} {c.name} ({c.credits:g}, {c.category_raw}) {when}")


if __name__ == "__main__":
    main()
