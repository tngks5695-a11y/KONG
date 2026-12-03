"""Phase 4: 점수 기반 탐색(branch and bound), 원격 강좌 상한, 탐색 단계 테스트."""

from __future__ import annotations

import random
from dataclasses import replace
from pathlib import Path

import pytest

from tests.course_factory import MON, TUE, WED, block, group, make_course
from timetable import config, solver
from timetable.filters import CourseGroup, FilterOptions, apply_filters
from timetable.loader import load_course_table
from timetable.mock_data import generate_sections, write_variant_a
from timetable.models import Category, Course
from timetable.parser import build_courses
from timetable.scorer import ScoreOptions, Scorer
from timetable.models import slot_bit as solver_slot_bit
from timetable.solver import SolveResult, SolverOptions, order_groups, solve, violations


def _random_groups(rng: random.Random, count: int) -> list[CourseGroup]:
    groups = []
    for g in range(count):
        category = rng.choice([Category.MAJOR, Category.GENERAL, Category.GENERAL])
        credits = rng.choice([1, 2, 3, 3, 3])
        sections = []
        for s in range(rng.randint(1, 3)):
            if rng.random() < 0.08:
                slots = ()
            else:
                day, first = rng.randrange(6), rng.randint(0, 10)
                slots = block(day, first, min(config.MAX_PERIOD, first + rng.randint(0, 2)))
            sections.append(make_course(f"G{g:02d}", f"0{s + 1}", credits, category, slots))
        groups.append(CourseGroup(f"G{g:02d}", tuple(sections), rng.random() < 0.05, len(sections)))
    return groups


def listing(result: SolveResult) -> list[tuple]:
    return [(c.keys, c.score) for c in result.combinations]


# ---------------------------------------------------------------------------
# branch and bound: 결과가 완전탐색과 똑같아야 한다
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(30))
def test_branch_and_bound_matches_exhaustive(seed: int) -> None:
    rng = random.Random(seed)
    groups = _random_groups(rng, rng.randint(4, 11))
    weights = {k: rng.choice([0, 0.5, 1, 2, 3]) for k in config.SCORE_KEYS}
    scorer = Scorer(ScoreOptions(
        weights=weights,
        consecutive_mode=rng.choice([config.CONSECUTIVE_MINIMIZE, config.CONSECUTIVE_MAX_RUN]),
        max_consecutive=rng.choice([1, 2, 3]),
        gap_excludes_lunch=rng.random() < 0.5,
    ))
    low = rng.choice([3, 6, 9])
    for merge in (False, True):
        options = SolverOptions(
            min_credits=low, max_credits=low + rng.choice([0, 3, 6]), top_k=rng.choice([1, 3, 10]),
            merge_section_variants=merge, max_online_courses=rng.choice([None, 0, 1, 2]),
        )
        pruned = solve(groups, options, scorer=scorer)
        full = solve(groups, replace(options, prune_score=False), scorer=scorer)
        assert listing(pruned) == listing(full)
        assert pruned.nodes <= full.nodes
        assert full.score_pruned == 0
        for combo in pruned.combinations:
            assert violations(combo.courses, options) == []
            assert combo.breakdown is not None and combo.breakdown.total == combo.score
            assert combo.score == pytest.approx(scorer(combo.courses))


@pytest.fixture(scope="module")
def mock50_groups(tmp_path_factory: pytest.TempPathFactory) -> list[CourseGroup]:
    path = tmp_path_factory.mktemp("mock") / "small.xlsx"
    write_variant_a(generate_sections(config.MOCK_SMALL_SIZE), path)
    courses = build_courses(load_course_table(path).table).courses
    return apply_filters(courses, FilterOptions(departments=frozenset({"컴퓨터공학과"}), grades=frozenset({2}))).groups


def test_branch_and_bound_on_mock_data(mock50_groups: list[CourseGroup]) -> None:
    options = SolverOptions(min_credits=15, max_credits=18, top_k=20)
    scorer = Scorer()
    pruned = solve(mock50_groups, options, scorer=scorer)
    full = solve(mock50_groups, replace(options, prune_score=False), scorer=scorer)
    assert listing(pruned) == listing(full)
    assert pruned.score_pruned > 0 and pruned.nodes < full.nodes / 5
    assert full.exhaustive and not pruned.exhaustive
    scores = [c.score for c in pruned.combinations]
    assert scores == sorted(scores, reverse=True)


# ---------------------------------------------------------------------------
# 전공 먼저 순서와 2단계 탐색
# ---------------------------------------------------------------------------


def test_majors_first_order() -> None:
    groups = [
        group(make_course("G1", category=Category.GENERAL, slots={(MON, 1)})),
        group(make_course("M1", category=Category.MAJOR, credits=2, slots={(MON, 2)})),
        group(make_course("G2", category=Category.GENERAL, slots={(MON, 3)})),
        group(make_course("M2", category=Category.MAJOR, slots={(MON, 4)})),
    ]
    codes = [g.code for g in order_groups(groups, solver.ORDER_LARGEST_CREDITS, majors_first=True)]
    assert codes == ["M2", "M1", "G1", "G2"]


def test_majors_first_gives_same_scores(mock50_groups: list[CourseGroup]) -> None:
    options = SolverOptions(min_credits=15, max_credits=18, min_major_credits=9, top_k=20)
    scorer = Scorer()
    auto = solve(mock50_groups, options, scorer=scorer)  # 전공 최소가 있으니 전공 먼저(1단계)
    interleaved = solve(mock50_groups, replace(options, majors_first=False), scorer=scorer)
    assert auto.phases == 1 and not auto.timed_out
    assert [c.score for c in auto.combinations] == [c.score for c in interleaved.combinations]
    assert all(c.major_credits >= 9 for c in auto.combinations)


def test_second_phase_continues_with_found_results(
    mock50_groups: list[CourseGroup], monkeypatch: pytest.MonkeyPatch
) -> None:
    """1단계(전공 먼저)가 시간 몫을 다 쓰면 2단계(섞인 순서)가 이어서 찾고, 중복 없이 같은 점수를 낸다."""
    options = SolverOptions(min_credits=15, max_credits=18, min_major_credits=9, top_k=20, timeout_sec=60)
    scorer = Scorer()
    expected = solve(mock50_groups, replace(options, timeout_sec=None), scorer=scorer)
    monkeypatch.setattr(solver, "PRIMARY_PHASE_SHARE", 1e-9)  # 1단계는 사실상 바로 시간 초과
    monkeypatch.setattr(config, "SOLVER_TIME_CHECK_MASK", 0)  # 노드마다 시간 확인
    result = solve(mock50_groups, options, scorer=scorer)
    assert result.phases == 2 and not result.timed_out
    assert [c.score for c in result.combinations] == [c.score for c in expected.combinations]
    assert len({c.keys for c in result.combinations}) == len(result.combinations)  # 중복 없음


@pytest.mark.parametrize("merge", [False, True])
def test_dedup_after_phase_switch(merge: bool) -> None:
    """2단계에서 1단계가 찾은 조합을 다시 만나도 한 번만 남는다(직접 _TopK 검사)."""
    top = solver._TopK(3, solver._merge_key(SolverOptions(merge_section_variants=merge)))
    first = [make_course("A", "01", slots={(MON, 1)}), make_course("B", "01", slots={(TUE, 1)})]
    top.offer(4.0, first)
    top.enable_dedup()
    top.offer(4.0, list(reversed(first)))  # 같은 조합, 다른 순서
    top.offer(3.0, [make_course("C", "01", slots={(WED, 1)})])
    assert [e[0] for e in top.entries()] == [4.0, 3.0]


# ---------------------------------------------------------------------------
# 원격(수업 칸 없는) 강좌 상한
# ---------------------------------------------------------------------------

ONLINE_GROUPS = [
    group(make_course(f"R{i}", category=Category.GENERAL, slots=())) for i in range(4)
] + [
    group(make_course("M1", slots=block(MON, 1, 3))),
    group(make_course("M2", slots=block(TUE, 1, 3))),
    group(make_course("M3", slots=block(WED, 1, 3))),
]


@pytest.mark.parametrize("cap", [0, 1, 2, None])
def test_online_cap(cap: int | None) -> None:
    options = SolverOptions(min_credits=9, max_credits=12, max_online_courses=cap, top_k=1000)
    result = solve(ONLINE_GROUPS, options, scorer=Scorer())
    assert result.combinations
    online_counts = {len(c.unscheduled) for c in result.combinations}
    limit = 4 if cap is None else cap
    assert max(online_counts) == min(limit, 4)
    assert all(violations(c.courses, options) == [] for c in result.combinations)


def test_scorer_prefers_online_courses_without_cap() -> None:
    """상한이 없으면 원격 강좌가 등교 일수를 줄여 1위를 차지한다(상한을 둔 이유)."""
    options = SolverOptions(min_credits=9, max_credits=9, max_online_courses=None, top_k=1)
    best = solve(ONLINE_GROUPS, options, scorer=Scorer()).combinations[0]
    assert len(best.unscheduled) == 3 and best.breakdown.item("days").raw == 0
    capped = solve(ONLINE_GROUPS, replace(options, max_online_courses=2), scorer=Scorer()).combinations[0]
    assert len(capped.unscheduled) == 2


def test_required_online_over_cap_is_reported() -> None:
    groups = [group(make_course(f"R{i}", category=Category.GENERAL, slots=()), required=True) for i in range(3)]
    result = solve(groups, SolverOptions(min_credits=0, max_credits=12, max_online_courses=2))
    assert result.combinations == [] and any("수업 칸 없는 강좌" in p for p in result.problems)


def test_default_online_cap_is_two() -> None:
    assert SolverOptions().max_online_courses == config.DEFAULT_MAX_ONLINE_COURSES == 2
    with pytest.raises(ValueError):
        solve(ONLINE_GROUPS, SolverOptions(max_online_courses=-1))


def test_g1_like_scored_end_to_end(g1_like_xlsx: Path) -> None:
    courses = build_courses(load_course_table(g1_like_xlsx).table).courses
    filtered = apply_filters(courses, FilterOptions(departments=frozenset({"교육학과"}), grades=frozenset({3})))
    result = solve(filtered.groups, SolverOptions(min_credits=6, max_credits=9, top_k=5), scorer=Scorer())
    assert result.combinations
    top = result.combinations[0]
    assert top.breakdown.total == top.score and 0 <= top.breakdown.percent <= 100


def test_saturday_day_and_night_periods_conflict() -> None:
    """토 5교시(13:00-13:50)와 토 10교시(13:00-13:45)는 교시 번호가 달라도 함께 들 수 없다."""
    schedule = config.DEFAULT_PERIOD_SCHEDULE
    sat = config.SATURDAY_INDEX

    def course(code: str, period: int, category: Category = Category.MAJOR) -> Course:
        base = make_course(code, slots={(sat, period)}, category=category)
        clash = 0
        for q in schedule.overlapping(sat, period):
            clash |= 1 << solver_slot_bit(sat, q)
        return replace(base, conflict_mask=clash)

    groups = [group(course("DAY5", 5)), group(course("NIGHT10", 10)), group(course("NIGHT11", 11))]
    options = SolverOptions(min_credits=6, max_credits=6, top_k=100)
    result = solve(groups, options, scorer=Scorer())
    combos = {frozenset(c.codes) for c in result.combinations}
    assert combos == {frozenset({"DAY5", "NIGHT11"}), frozenset({"NIGHT10", "NIGHT11"})}
    assert violations([groups[0].sections[0], groups[1].sections[0]], options) != []


# ---------------------------------------------------------------------------
# 진행 상황 알림(화면 진행 막대)
# ---------------------------------------------------------------------------


def test_progress_reports_while_searching(mock50_groups: list[CourseGroup], monkeypatch: pytest.MonkeyPatch) -> None:
    """탐색 중 진행 상황(지난 시간·조합 수·지금 1위 점수)을 넘기고, 결과는 진행 알림이 없을 때와 같다."""
    options = SolverOptions(min_credits=15, max_credits=18, min_major_credits=9, top_k=20, timeout_sec=60)
    scorer = Scorer()
    expected = solve(mock50_groups, options, scorer=scorer)
    monkeypatch.setattr(config, "SOLVER_TIME_CHECK_MASK", 0)  # 노드마다 시각 확인
    monkeypatch.setattr(config, "SOLVER_PROGRESS_INTERVAL_SEC", 0.0)  # 확인할 때마다 알림
    seen: list[solver.SearchProgress] = []
    result = solve(mock50_groups, options, scorer=scorer, progress=seen.append)
    assert [c.score for c in result.combinations] == [c.score for c in expected.combinations]
    assert seen and seen[-1].nodes <= result.nodes and seen[-1].solutions <= result.solutions
    assert all(a.elapsed_sec <= b.elapsed_sec and a.nodes <= b.nodes for a, b in zip(seen, seen[1:]))
    scores = [p.best_score for p in seen if p.best_score is not None]
    assert scores == sorted(scores) and scores[-1] <= result.combinations[0].score + 1e-9
    assert {p.phase for p in seen} <= {1, 2}


def test_no_progress_without_callback(mock50_groups: list[CourseGroup]) -> None:
    """진행 알림을 주지 않으면 시간 제한이 없을 때 시각도 보지 않는다(기존과 같은 결과)."""
    options = SolverOptions(min_credits=15, max_credits=18, min_major_credits=9, top_k=5)
    assert listing(solve(mock50_groups, options, scorer=Scorer())) == listing(
        solve(mock50_groups, options, scorer=Scorer(), progress=None))
