"""Phase 4: 선호도 점수 테스트."""

from __future__ import annotations

import random
from collections.abc import Iterable, Sequence

import pytest

from tests.course_factory import MON, SAT, TUE, WED, block, make_course
from timetable import config
from timetable.models import Category, Course
from timetable.scorer import ScoreOptions, Scorer

LAST = config.MAX_PERIOD


def c(code: str, slots: Iterable[tuple[int, int]], credits: float = 3) -> Course:
    """점수 테스트용 강좌(학점·이수구분은 점수와 무관)."""
    return make_course(code, "01", credits, Category.MAJOR, slots)


def raw(scorer: Scorer, courses: Sequence[Course]) -> dict[str, float]:
    return {item.key: item.raw for item in scorer.breakdown(courses).items}


def values(scorer: Scorer, courses: Sequence[Course]) -> dict[str, float]:
    return {item.key: round(item.value, 9) for item in scorer.breakdown(courses).items}


# ---------------------------------------------------------------------------
# 손으로 계산한 예
# ---------------------------------------------------------------------------

# 월: A 1-3, B 4-5, C 7  / 화: D 2-3 / E 원격
EXAMPLE = [
    c("A", block(MON, 1, 3)),
    c("B", block(MON, 4, 5)),
    c("C", {(MON, 7)}),
    c("D", block(TUE, 2, 3)),
    c("E", ()),
]


def test_hand_example_breakdown() -> None:
    scorer = Scorer()
    breakdown = scorer.breakdown(EXAMPLE)
    assert raw(scorer, EXAMPLE) == {"days": 2, "gaps": 1, "consecutive": 1, "lunch": 1, "early": 1}
    # 등교 2일: (5-2)/(5-1)=0.75 / 공강 1: 1-1/10 / 연강 1회: 1-1/5 / 점심 없는 날 1: 1-1/5 / 이른 수업 1일
    assert values(scorer, EXAMPLE) == {"days": 0.75, "gaps": 0.9, "consecutive": 0.8, "lunch": 0.8, "early": 0.8}
    assert breakdown.total == pytest.approx(4.05)
    assert breakdown.max_total == 5 and breakdown.percent == pytest.approx(81.0)
    assert [i.label for i in breakdown.items] == [config.SCORE_LABELS[k] for k in config.SCORE_KEYS]
    assert breakdown.item("gaps").raw_text == "1교시"
    assert list(breakdown.to_frame().columns) == ["항목", "원값", "점수(0~1)", "가중치", "가중 점수"]


def test_evaluate_call_and_breakdown_agree() -> None:
    scorer = Scorer(ScoreOptions(weights={"days": 2, "gaps": 0.5, "consecutive": 0, "lunch": 1.5, "early": 1}))
    breakdown = scorer.breakdown(EXAMPLE)
    assert scorer(EXAMPLE) == breakdown.total == scorer.evaluate(*scorer.state(EXAMPLE))
    assert breakdown.total == pytest.approx(sum(i.weighted for i in breakdown.items))
    assert breakdown.total == pytest.approx(2 * 0.75 + 0.5 * 0.9 + 0 + 1.5 * 0.8 + 1 * 0.8)


def test_online_courses_do_not_change_score() -> None:
    scorer = Scorer()
    without = [x for x in EXAMPLE if x.code != "E"]
    assert scorer(EXAMPLE) == scorer(without)
    assert raw(scorer, [c("X", ())]) == {"days": 0, "gaps": 0, "consecutive": 0, "lunch": 0, "early": 0}
    assert scorer([c("X", ())]) == 5  # 수업 칸이 없으면 모든 항목 만점


# ---------------------------------------------------------------------------
# 항목별 규칙
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("days", "expected"),
    [(0, 1.0), (1, 1.0), (2, 0.75), (3, 0.5), (4, 0.25), (5, 0.0), (6, 0.0)],
)
def test_days_normalization(days: int, expected: float) -> None:
    courses = [c(f"D{d}", {(d, 3)}) for d in range(days)]
    assert values(Scorer(), courses)["days"] == expected


def test_gaps_count_only_between_classes_and_exempt_one_lunch_period() -> None:
    scorer = Scorer()
    # 월 2, 7: 사이 3·4·5·6 비어 있음 → 점심(4·5) 중 1칸 면제 → 3칸
    assert raw(scorer, [c("A", {(MON, 2)}), c("B", {(MON, 7)})])["gaps"] == 3
    # 점심 면제를 끄면 4칸
    no_exempt = Scorer(ScoreOptions(gap_excludes_lunch=False))
    assert raw(no_exempt, [c("A", {(MON, 2)}), c("B", {(MON, 7)})])["gaps"] == 4
    # 첫 수업 전·마지막 수업 뒤의 빈 칸은 공강이 아니다
    assert raw(scorer, [c("A", {(MON, 6)}), c("B", {(TUE, 1)})])["gaps"] == 0
    # 요일마다 따로 센다: 월 1,3(1칸) + 수 6,9(2칸)
    assert raw(scorer, [c("A", {(MON, 1), (MON, 3)}), c("B", {(WED, 6), (WED, 9)})])["gaps"] == 3


def test_gaps_cap_at_zero_score() -> None:
    courses = [c(f"G{d}", {(d, 0), (d, 15)}) for d in range(2)]  # 하루 14칸 - 점심 1칸 = 13칸씩
    assert raw(Scorer(), courses)["gaps"] == 26 and values(Scorer(), courses)["gaps"] == 0.0


def test_consecutive_minimize_counts_changes_between_different_classes() -> None:
    scorer = Scorer()
    assert raw(scorer, [c("A", block(MON, 1, 3))])["consecutive"] == 0  # 한 수업의 연속 교시
    assert raw(scorer, [c("A", block(MON, 1, 3)), c("B", block(MON, 4, 5))])["consecutive"] == 1
    three = [c("A", block(MON, 1, 2)), c("B", {(MON, 3)}), c("C", block(MON, 4, 6))]
    assert raw(scorer, three)["consecutive"] == 2
    assert raw(scorer, [c("A", {(MON, 2)}), c("B", {(MON, 4)})])["consecutive"] == 0  # 사이에 빈 교시
    # 요일 경계는 이어지지 않는다(월 마지막 교시와 화 0교시)
    assert raw(scorer, [c("A", {(MON, LAST)}), c("B", {(TUE, config.MIN_PERIOD)})])["consecutive"] == 0


def test_consecutive_max_run_counts_periods_beyond_n() -> None:
    scorer = Scorer(ScoreOptions(consecutive_mode=config.CONSECUTIVE_MAX_RUN, max_consecutive=3))
    assert raw(scorer, [c("A", block(MON, 1, 3))])["consecutive"] == 0
    assert raw(scorer, [c("A", block(MON, 1, 3)), c("B", block(MON, 4, 5))])["consecutive"] == 2
    assert raw(scorer, [c("A", block(MON, 1, 4)), c("B", block(TUE, 1, 5))])["consecutive"] == 3
    edge = [c("A", block(MON, LAST - 1, LAST)), c("B", block(TUE, config.MIN_PERIOD, 1))]
    assert raw(scorer, edge)["consecutive"] == 0  # 월 14-15 + 화 0-1은 4교시 연속이 아님
    assert scorer.breakdown([c("A", block(MON, 1, 5))]).item("consecutive").raw_text == "3교시 초과 2교시"


def test_lunch_is_blocked_only_when_every_lunch_period_is_taken() -> None:
    scorer = Scorer()
    assert raw(scorer, [c("A", block(MON, 3, 4))])["lunch"] == 0  # 5교시 비어 있음
    assert raw(scorer, [c("A", block(MON, 3, 4)), c("B", block(MON, 5, 6))])["lunch"] == 1
    assert raw(scorer, [c("A", block(MON, 4, 5)), c("B", block(TUE, 4, 5)), c("C", {(WED, 4)})])["lunch"] == 2
    custom = Scorer(ScoreOptions(lunch_periods=frozenset({5})))
    assert raw(custom, [c("A", block(MON, 5, 6))])["lunch"] == 1
    assert raw(Scorer(ScoreOptions(lunch_periods=frozenset())), [c("A", block(MON, 0, 15))])["lunch"] == 0


def test_early_days_include_period_zero() -> None:
    scorer = Scorer()
    courses = [c("A", {(MON, 0)}), c("B", {(TUE, 1)}), c("C", {(WED, 2)}), c("D", {(SAT, 0), (SAT, 1)})]
    assert raw(scorer, courses)["early"] == 3
    late = Scorer(ScoreOptions(early_periods=frozenset({0, 1, 2})))
    assert raw(late, courses)["early"] == 4


def test_zero_weight_ignores_item() -> None:
    scorer = Scorer(ScoreOptions(weights={"days": 0, "gaps": 0, "consecutive": 0, "lunch": 0, "early": 1}))
    spread = [c(f"D{d}", {(d, 3)}) for d in range(5)]
    assert scorer(spread) == 1.0  # 등교 5일이어도 이른 수업 항목만 본다
    assert scorer.breakdown(spread).percent == 100.0


@pytest.mark.parametrize(
    "options",
    [
        ScoreOptions(weights={"days": -1}),
        ScoreOptions(weights={"unknown": 1}),
        ScoreOptions(consecutive_mode="longest"),
        ScoreOptions(max_consecutive=0),
        ScoreOptions(lunch_periods=frozenset({99})),
        ScoreOptions(early_periods=frozenset({-1})),
    ],
)
def test_invalid_options(options: ScoreOptions) -> None:
    with pytest.raises(ValueError):
        Scorer(options)


# ---------------------------------------------------------------------------
# 점수 상한(branch and bound의 근거)
# ---------------------------------------------------------------------------


def _random_course(rng: random.Random, code: str) -> Course:
    day = rng.randrange(6)
    first = rng.randint(config.MIN_PERIOD, LAST - 1)
    return c(code, block(day, first, min(LAST, first + rng.randint(0, 3))))


@pytest.mark.parametrize("mode", [config.CONSECUTIVE_MINIMIZE, config.CONSECUTIVE_MAX_RUN])
def test_upper_bound_never_below_any_completion(mode: str) -> None:
    rng = random.Random(11)
    for trial in range(400):
        weights = {k: rng.choice([0, 0.5, 1, 2]) for k in config.SCORE_KEYS}
        scorer = Scorer(ScoreOptions(weights=weights, consecutive_mode=mode, max_consecutive=rng.randint(1, 4),
                                     gap_excludes_lunch=rng.random() < 0.5))
        partial, mask = [], 0
        full = []
        for index in range(rng.randint(1, 9)):
            course = _random_course(rng, f"X{index}")
            if course.time_mask & mask:
                continue
            mask |= course.time_mask
            (partial if index < 3 else full).append(course)
        bound = scorer.upper_bound(*scorer.state(partial))
        assert bound >= scorer(partial + full) - 1e-12, trial
        assert bound >= scorer(partial) - 1e-12


def test_monotone_items_never_improve_when_adding_courses() -> None:
    rng = random.Random(5)
    for mode in (config.CONSECUTIVE_MINIMIZE, config.CONSECUTIVE_MAX_RUN):
        scorer = Scorer(ScoreOptions(consecutive_mode=mode))
        for _ in range(200):
            courses, mask = [], 0
            previous = None
            for index in range(8):
                course = _random_course(rng, f"M{index}")
                if course.time_mask & mask:
                    continue
                mask |= course.time_mask
                courses.append(course)
                current = values(scorer, courses)
                if previous:
                    for key in ("days", "consecutive", "lunch", "early"):
                        assert current[key] <= previous[key]
                previous = current
