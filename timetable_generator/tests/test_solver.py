"""Phase 3: 조합 탐색(솔버) 테스트.

손으로 정답을 구한 소형 데이터(5그룹, 7분반):

    A 3학점 전공  A-01 월1-3 / A-02 화1-3
    B 3학점 전공  B-01 월2-4            (A-01과 겹침)
    C 3학점 교양  C-01 수1-3
    D 2학점 교양  D-01 화2-3 / D-02 목1-2 (D-01은 A-02와 겹침)
    E 1학점 교양  E-01 원격(수업 칸 없음)

학점 8~9에서 가능한 조합(손 계산):
    9학점: A2B1C1, A2B1D2E1, A1C1D1E1, A1C1D2E1, A2C1D2E1, B1C1D1E1, B1C1D2E1
    8학점: A2B1D2, A1C1D1, A1C1D2, A2C1D2, B1C1D1, B1C1D2          → 총 13개
"""

from __future__ import annotations

import itertools
import random
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from tests.course_factory import MON, THU, TUE, WED, block, group, make_course
from timetable import config
from timetable.filters import CourseGroup, FilterOptions, apply_filters
from timetable.loader import load_course_table
from timetable.models import Category, Course
from timetable.parser import build_courses
from timetable.solver import (
    GROUP_ORDERS,
    ORDER_FEWEST_SECTIONS,
    ORDER_INPUT,
    ORDER_LARGEST_CREDITS,
    SolveResult,
    SolverOptions,
    order_groups,
    solve,
    violations,
)

A1 = make_course("A", "01", 3, Category.MAJOR, block(MON, 1, 3))
A2 = make_course("A", "02", 3, Category.MAJOR, block(TUE, 1, 3))
B1 = make_course("B", "01", 3, Category.MAJOR, block(MON, 2, 4))
C1 = make_course("C", "01", 3, Category.GENERAL, block(WED, 1, 3))
D1 = make_course("D", "01", 2, Category.GENERAL, block(TUE, 2, 3))
D2 = make_course("D", "02", 2, Category.GENERAL, block(THU, 1, 2))
E1 = make_course("E", "01", 1, Category.GENERAL, ())


def hand_groups(required: set[str] = frozenset()) -> list[CourseGroup]:
    """손 계산 예제 그룹."""
    return [
        group(A1, A2, required="A" in required),
        group(B1, required="B" in required),
        group(C1, required="C" in required),
        group(D1, D2, required="D" in required),
        group(E1, required="E" in required),
    ]


def combo(text: str) -> frozenset[tuple[str, str]]:
    """"A2B1C1" → {(A,02),(B,01),(C,01)}."""
    return frozenset((text[i], f"0{text[i + 1]}") for i in range(0, len(text), 2))


HAND_9 = {combo(t) for t in ("A2B1C1", "A2B1D2E1", "A1C1D1E1", "A1C1D2E1", "A2C1D2E1", "B1C1D1E1", "B1C1D2E1")}
HAND_8 = {combo(t) for t in ("A2B1D2", "A1C1D1", "A1C1D2", "A2C1D2", "B1C1D1", "B1C1D2")}
HAND_ALL = HAND_9 | HAND_8
HAND_OPTIONS = SolverOptions(min_credits=8, max_credits=9, top_k=100)


def result_set(result: SolveResult) -> set[frozenset[tuple[str, str]]]:
    return {frozenset(c.keys) for c in result.combinations}


def assert_all_valid(result: SolveResult, options: SolverOptions) -> None:
    """생성된 모든 조합: 시간 중복 0, 그룹 중복 0, 학점 범위 등 제약 준수."""
    for c in result.combinations:
        assert violations(c.courses, options) == [], c.keys
        assert len(set(c.codes)) == len(c.codes)
        mask = 0
        for course in c.courses:
            assert mask & course.time_mask == 0
            mask |= course.time_mask
        assert options.min_credits <= c.credits <= options.max_credits


# ---------------------------------------------------------------------------
# 손 계산 정답과 비교
# ---------------------------------------------------------------------------


def test_hand_example_matches() -> None:
    result = solve(hand_groups(), HAND_OPTIONS)
    assert result_set(result) == HAND_ALL
    assert result.solutions == 13 and not result.timed_out and result.problems == []
    assert_all_valid(result, HAND_OPTIONS)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"min_credits": 9}, HAND_9),
        ({"max_credits": 8}, HAND_8),
        ({"max_courses": 3}, {combo("A2B1C1")} | HAND_8),
        ({"min_major_credits": 6}, {combo("A2B1C1"), combo("A2B1D2E1"), combo("A2B1D2")}),
        ({"max_general_credits": 3}, {combo("A2B1C1"), combo("A2B1D2E1"), combo("A2B1D2")}),
    ],
)
def test_hand_example_constraints(changes: dict, expected: set) -> None:
    options = replace(HAND_OPTIONS, **changes)
    result = solve(hand_groups(), options)
    assert result_set(result) == expected
    assert_all_valid(result, options)


def test_required_course_always_included() -> None:
    result = solve(hand_groups(required={"B"}), HAND_OPTIONS)
    assert result_set(result) == {s for s in HAND_ALL if ("B", "01") in s}
    assert len(result.combinations) == 7


def test_pinned_section_through_filter() -> None:
    courses = [A1, A2, B1, C1, D1, D2, E1]
    filtered = apply_filters(courses, FilterOptions(pinned_sections={"A": frozenset({"02"})}))
    result = solve(filtered.groups, HAND_OPTIONS)
    assert result_set(result) == {s for s in HAND_ALL if ("A", "02") in s}
    assert len(result.combinations) == 5


def test_online_course_never_conflicts() -> None:
    result = solve(hand_groups(), HAND_OPTIONS)
    with_e = [c for c in result.combinations if "E" in c.codes]
    assert with_e and all(c.unscheduled == (E1,) for c in with_e)


# ---------------------------------------------------------------------------
# 상위 K개, 점수, 동점
# ---------------------------------------------------------------------------

WEIGHTS = {c.key: 2.0**i for i, c in enumerate((A1, A2, B1, C1, D1, D2, E1))}


def weighted(courses: Sequence[Course]) -> float:
    """조합마다 점수가 모두 다른 테스트용 점수."""
    return sum(WEIGHTS[c.key] for c in courses)


@pytest.mark.parametrize("k", [1, 3, 5, 13, 50])
def test_top_k_keeps_highest_scores(k: int) -> None:
    result = solve(hand_groups(), replace(HAND_OPTIONS, top_k=k), score_fn=weighted)
    expected = sorted(HAND_ALL, key=lambda s: -sum(WEIGHTS[x] for x in s))[:k]
    assert [frozenset(c.keys) for c in result.combinations] == expected
    assert result.solutions == 13  # 상위 K개로 자르기 전 개수
    scores = [c.score for c in result.combinations]
    assert scores == sorted(scores, reverse=True)


def test_default_score_is_credits_and_ties_keep_first_found() -> None:
    result = solve(hand_groups(), replace(HAND_OPTIONS, top_k=3))
    assert all(c.score == c.credits == 9 for c in result.combinations)
    again = solve(hand_groups(), replace(HAND_OPTIONS, top_k=3))
    assert [c.keys for c in result.combinations] == [c.keys for c in again.combinations]  # 결정적


# ---------------------------------------------------------------------------
# 가지치기 on/off, 정렬 기준: 결과 집합은 같아야 한다
# ---------------------------------------------------------------------------

FLAG_SETS = list(itertools.product([True, False], repeat=3))


@pytest.mark.parametrize("flags", FLAG_SETS, ids=lambda f: "".join("1" if x else "0" for x in f))
@pytest.mark.parametrize("order", GROUP_ORDERS)
def test_pruning_and_order_do_not_change_results(flags: tuple[bool, bool, bool], order: str) -> None:
    options = replace(
        HAND_OPTIONS, prune_credit_upper=flags[0], prune_credit_lower=flags[1], prune_conflict=flags[2],
        group_order=order,
    )
    result = solve(hand_groups(), options)
    assert result_set(result) == HAND_ALL and result.solutions == 13


def test_pruning_reduces_nodes() -> None:
    on = solve(hand_groups(), HAND_OPTIONS)
    off = solve(hand_groups(), HAND_OPTIONS.without_pruning())
    assert on.nodes < off.nodes
    # 가지치기를 모두 끄면 트리 전체: 그룹마다 (분반 수 + 1)갈래 → 노드 수 = 1 + Σ 깊이별 곱
    widths = [len(g.sections) + 1 for g in order_groups(hand_groups(), HAND_OPTIONS.group_order)]
    full_tree = 1 + sum(itertools.accumulate(widths, lambda a, b: a * b))
    assert off.nodes == full_tree


def test_order_groups() -> None:
    groups = hand_groups(required={"D"})
    assert [g.code for g in order_groups(groups, ORDER_FEWEST_SECTIONS)] == ["D", "B", "C", "E", "A"]
    assert [g.code for g in order_groups(groups, ORDER_LARGEST_CREDITS)] == ["D", "B", "C", "A", "E"]
    assert [g.code for g in order_groups(groups, ORDER_INPUT)] == ["D", "A", "B", "C", "E"]


def _random_groups(rng: random.Random) -> list[CourseGroup]:
    groups = []
    for g in range(rng.randint(3, 7)):
        category = rng.choice([Category.MAJOR, Category.MAJOR, Category.GENERAL, Category.OTHER])
        credits = rng.choice([1, 2, 3, 3])
        sections = []
        for s in range(rng.randint(1, 3)):
            day, first = rng.randrange(5), rng.randint(0, 8)
            slots = () if rng.random() < 0.1 else block(day, first, first + rng.randint(0, 2))
            sections.append(make_course(f"G{g}", f"0{s + 1}", credits, category, slots))
        groups.append(CourseGroup(f"G{g}", tuple(sections), rng.random() < 0.15, len(sections)))
    return groups


def _brute_force(groups: list[CourseGroup], options: SolverOptions) -> set:
    found = set()
    choices = [([] if g.required else [None]) + list(g.sections) for g in groups]
    for pick in itertools.product(*choices):
        courses = [c for c in pick if c is not None]
        if not violations(courses, options):
            found.add(frozenset(c.key for c in courses))
    return found


@pytest.mark.parametrize("seed", range(40))
def test_matches_brute_force_on_random_instances(seed: int) -> None:
    rng = random.Random(seed)
    groups = _random_groups(rng)
    low = rng.choice([0, 3, 5, 6])
    options = SolverOptions(
        min_credits=low, max_credits=low + rng.choice([0, 2, 3, 5]), top_k=10**6,
        min_major_credits=rng.choice([0, 0, 3]), max_general_credits=rng.choice([None, None, 3]),
        max_courses=rng.choice([None, None, 2, 3]),
    )
    expected = _brute_force(groups, options)
    for flags in FLAG_SETS:
        result = solve(groups, replace(options, prune_credit_upper=flags[0], prune_credit_lower=flags[1],
                                       prune_conflict=flags[2]))
        assert result_set(result) == expected
        assert result.solutions == len(expected)
        assert_all_valid(result, options)


# ---------------------------------------------------------------------------
# 분반만 다른 조합 묶기
# ---------------------------------------------------------------------------


def test_merge_section_variants() -> None:
    result = solve(hand_groups(), replace(HAND_OPTIONS, merge_section_variants=True))
    variants = {frozenset(c.codes): c.variant_count for c in result.combinations}
    assert variants == {
        frozenset("ACDE"): 3, frozenset("ACD"): 3, frozenset("BCDE"): 2, frozenset("BCD"): 2,
        frozenset("ABC"): 1, frozenset("ABDE"): 1, frozenset("ABD"): 1,
    }
    assert sum(variants.values()) == result.solutions == 13


def test_merge_keeps_best_variant_and_distinct_sets_in_top_k() -> None:
    options = replace(HAND_OPTIONS, merge_section_variants=True, top_k=2)
    result = solve(hand_groups(), options, score_fn=weighted)
    best_by_set: dict[frozenset, tuple[float, frozenset]] = {}
    for s in HAND_ALL:
        codes = frozenset(code for code, _ in s)
        score = sum(WEIGHTS[x] for x in s)
        if codes not in best_by_set or score > best_by_set[codes][0]:
            best_by_set[codes] = (score, s)
    expected = sorted(best_by_set.values(), key=lambda t: -t[0])[:2]
    assert [frozenset(c.keys) for c in result.combinations] == [s for _, s in expected]
    assert len({c.codes for c in result.combinations}) == 2


# ---------------------------------------------------------------------------
# 시간 제한, 실패 사유, 잘못된 입력
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def mock200_groups(tmp_path_factory: pytest.TempPathFactory) -> list[CourseGroup]:
    from timetable.mock_data import generate_sections, write_variant_b

    path = tmp_path_factory.mktemp("mock") / "large.xlsx"
    write_variant_b(generate_sections(config.MOCK_LARGE_SIZE), path)
    courses = build_courses(load_course_table(path).table).courses
    options = FilterOptions(departments=frozenset({"컴퓨터공학과"}), grades=frozenset({2}))
    return apply_filters(courses, options).groups


def test_timeout_returns_valid_partial_results(mock200_groups: list[CourseGroup]) -> None:
    options = SolverOptions(min_credits=15, max_credits=18, timeout_sec=0.3, top_k=20)
    result = solve(mock200_groups, options)
    assert result.timed_out
    assert 0 < len(result.combinations) <= 20
    assert_all_valid(result, options)
    assert result.elapsed_sec < 0.3 + 1.0


def test_results_on_mock_data_respect_filters(mock200_groups: list[CourseGroup]) -> None:
    options = SolverOptions(min_credits=12, max_credits=15, max_general_credits=3, top_k=50)
    result = solve(mock200_groups, options)
    assert not result.timed_out and result.solutions > 0
    assert_all_valid(result, options)
    allowed = {c.key for g in mock200_groups for c in g.sections}
    assert all(set(c.keys) <= allowed for c in result.combinations)


def test_required_conflict_is_explained() -> None:
    groups = [group(A1, required=True), group(B1, required=True), group(C1), group(D2)]
    result = solve(groups, HAND_OPTIONS)
    assert result.combinations == [] and result.solutions == 0
    assert any("필수 과목끼리" in p for p in result.problems)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (SolverOptions(min_credits=20, max_credits=25), "최대 12학점(전공·기타 6 + 교양 6)"),
        (SolverOptions(min_credits=10, max_credits=12, max_general_credits=3), "교양 상한 3"),
        (SolverOptions(min_credits=10, max_credits=12, max_courses=3), "최대 3과목"),
        (SolverOptions(min_credits=0, max_credits=2), "최대 학점"),
        (SolverOptions(min_credits=0, max_credits=9, max_courses=1), "최대 과목 수"),
        (SolverOptions(min_credits=0, max_credits=12, min_major_credits=9), "전공 최소 학점"),
    ],
)
def test_prechecks(options: SolverOptions, message: str) -> None:
    groups = hand_groups(required={"A", "C"})
    result = solve(groups, options)
    assert result.combinations == [] and any(message in p for p in result.problems)
    assert result.nodes == 0  # 탐색 전에 걸러짐


def test_empty_input() -> None:
    result = solve([], HAND_OPTIONS)
    assert result.combinations == [] and "후보 강좌가 없습니다" in result.problems[0]


@pytest.mark.parametrize(
    "changes",
    [{"min_credits": 10, "max_credits": 9}, {"top_k": 0}, {"max_courses": 0}, {"timeout_sec": 0},
     {"group_order": "random"}, {"max_general_credits": -1}],
)
def test_invalid_options(changes: dict) -> None:
    with pytest.raises(ValueError):
        solve(hand_groups(), replace(HAND_OPTIONS, **changes))


def test_g1_like_end_to_end(g1_like_xlsx: Path) -> None:
    courses = build_courses(load_course_table(g1_like_xlsx).table).courses
    filtered = apply_filters(courses, FilterOptions(departments=frozenset({"교육학과"}), grades=frozenset({3})))
    options = SolverOptions(min_credits=6, max_credits=9, top_k=100)
    result = solve(filtered.groups, options)
    assert result.solutions > 0
    assert_all_valid(result, options)
    # 원격(시간 없음) 강좌는 충돌 검사에서 빠지고 결과에 따로 표시된다.
    remote = [c for c in result.combinations if c.unscheduled]
    assert remote and all(u.is_online for c in remote for u in c.unscheduled)
