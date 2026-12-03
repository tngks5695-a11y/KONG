"""Phase 5: 시간표 모양 묶기(교양 대안), 교양영역 필터, 타대학(OCU) 한도 테스트."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

import pytest

from tests.course_factory import MON, TUE, WED, block, group, make_course
from timetable import config
from timetable.filters import REASON_AREA, REASON_OCU, FilterOptions, apply_filters
from timetable.models import Category, Course
from timetable.solver import Combination, SolveResult, SolverOptions, layout_alternatives, solve, violations

SIX = SolverOptions(min_credits=6, max_credits=6, min_major_credits=3, top_k=10)


def general(code: str, slots: Iterable[tuple[int, int]] = (), credits: float = 3, name: str | None = None) -> Course:
    return make_course(code, category=Category.GENERAL, slots=slots, credits=credits, name=name or f"교양{code}")


def ocu(code: str) -> Course:
    return make_course(code, category=Category.GENERAL, name=f"{config.OCU_NAME_PREFIX}{code}")


MAJOR = make_course("M1", slots=block(MON, 1, 3), name="자료구조")


def by_layout(result: SolveResult) -> dict[int, Combination]:
    return {combo.time_mask: combo for combo in result.combinations}


# ---------------------------------------------------------------------------
# 시간표 모양 묶기
# ---------------------------------------------------------------------------


def test_same_layout_is_one_result_with_alternatives() -> None:
    """화1-3 교양 5개 + 수1-3 교양 1개: 묶으면 결과는 모양 2개, 화요일 모양에 대안 5개."""
    tuesday = [general(f"G{i}", block(TUE, 1, 3)) for i in range(1, 6)]
    wednesday = general("G6", block(WED, 1, 3))
    groups = [group(MAJOR), *(group(g) for g in tuesday), group(wednesday)]

    plain = solve(groups, replace(SIX, top_k=2))
    merged = solve(groups, replace(SIX, top_k=2, merge_same_layout=True))
    assert plain.solutions == merged.solutions == 6
    layouts = by_layout(merged)
    assert len(layouts) == 2  # 상위 2개가 서로 다른 모양
    tue = next(c for c in merged.combinations if any(d == TUE for x in c.courses for d, _ in x.slots))
    wed = next(c for c in merged.combinations if c is not tue)
    assert (tue.variant_count, wed.variant_count) == (5, 1)
    assert sorted(alt[0].code for alt in tue.alternatives) == [g.code for g in tuesday]
    assert [(label, pick, [c.code for c in options]) for label, pick, options in tue.alternative_blocks] == [
        ("화1-3", 1, [g.code for g in tuesday])
    ]


def test_alternatives_respect_credit_range() -> None:
    """학점이 달라 범위를 벗어나는 교양은 대안 수에 넣지 않는다."""
    tuesday = [general("G1", block(TUE, 1, 3)), general("G2", block(TUE, 1, 3), credits=2), general("G3", block(TUE, 1, 3))]
    groups = [group(MAJOR), *(group(g) for g in tuesday)]
    (combo,) = solve(groups, replace(SIX, merge_same_layout=True)).combinations
    assert combo.variant_count == 2
    for alternative in combo.alternatives:
        assert not violations([MAJOR, *alternative], SIX)


def test_online_general_alternatives() -> None:
    """원격 교양끼리는 시간표 모양이 같으므로 '원격' 칸 하나의 대안으로 묶인다."""
    groups = [group(MAJOR), group(general("O1")), group(general("O2"))]
    options = replace(SIX, merge_same_layout=True, max_online_courses=1)
    (combo,) = solve(groups, options).combinations
    assert combo.variant_count == 2
    assert [(label, pick, [c.code for c in opts]) for label, pick, opts in combo.alternative_blocks] == [
        ("원격", 1, ["O1", "O2"])
    ]


def test_layout_alternatives_limit() -> None:
    tuesday = [general(f"G{i}", block(TUE, 1, 3)) for i in range(1, 9)]
    groups = [group(MAJOR), *(group(g) for g in tuesday)]
    count, kept = layout_alternatives((MAJOR, tuesday[0]), groups, SIX, limit=5, kept=3)
    assert count == 5 and len(kept) == 3


def test_merge_modes_are_exclusive() -> None:
    with pytest.raises(ValueError, match="함께 쓸 수 없습니다"):
        solve([group(MAJOR)], replace(SIX, merge_same_layout=True, merge_section_variants=True))


# ---------------------------------------------------------------------------
# 교양영역 필터
# ---------------------------------------------------------------------------


def test_general_area_filter() -> None:
    core = replace(general("G1", block(TUE, 1, 3)), area="핵심교양")
    balance = replace(general("G2", block(TUE, 1, 3)), area="균형교양")
    unknown = general("G3", block(WED, 1, 3))
    required = replace(general("G4", block(WED, 5, 6)), area="균형교양")
    options = FilterOptions(general_areas=frozenset({"핵심교양"}), required_codes=frozenset({"G4"}))
    result = apply_filters([core, balance, unknown, required, MAJOR], options)
    assert {g.code for g in result.groups} == {"G1", "G4", "M1"}  # 필수 과목은 영역과 상관없이 남는다
    assert {r.course.code: r.reason for r in result.removed} == {"G2": REASON_AREA, "G3": REASON_AREA}


# ---------------------------------------------------------------------------
# 타대학(OCU) 학기당 1과목
# ---------------------------------------------------------------------------


def test_ocu_courses_share_one_group() -> None:
    result = apply_filters([MAJOR, ocu("O1"), ocu("O2"), ocu("O3")], FilterOptions())
    groups = {g.code: g for g in result.groups}
    assert set(groups) == {"M1", config.OCU_GROUP_CODE}
    assert [c.code for c in groups[config.OCU_GROUP_CODE].sections] == ["O1", "O2", "O3"]
    solved = solve(result.groups, SolverOptions(min_credits=3, max_credits=12, max_online_courses=None, top_k=50))
    assert solved.solutions == 7  # M1, Ox(3), M1+Ox(3)
    for combo in solved.combinations:
        assert sum(c.name.startswith(config.OCU_NAME_PREFIX) for c in combo.courses) <= 1


def test_single_ocu_is_not_grouped() -> None:
    result = apply_filters([MAJOR, ocu("O1")], FilterOptions())
    assert {g.code for g in result.groups} == {"M1", "O1"}


def test_required_ocu_removes_other_ocu() -> None:
    result = apply_filters([ocu("O1"), ocu("O2"), ocu("O3")], FilterOptions(required_codes=frozenset({"O1"})))
    assert [g.code for g in result.groups] == ["O1"]
    assert {r.course.code: r.reason for r in result.removed} == {"O2": REASON_OCU, "O3": REASON_OCU}
    assert not result.problems


def test_two_required_ocu_warns() -> None:
    result = apply_filters([ocu("O1"), ocu("O2")], FilterOptions(required_codes=frozenset({"O1", "O2"})))
    assert {g.code for g in result.groups} == {"O1", "O2"}
    assert any("OCU" in p and "O1, O2" in p for p in result.problems)


def test_extra_codes_are_always_candidates() -> None:
    """직접 추가한 강좌는 학과·이수구분 필터와 상관없이 후보(필수는 아님)."""
    from timetable.mytable import make_custom_course

    custom = make_custom_course("직접001", "스터디", 3, "전공선택", block(WED, 1, 2))
    options = FilterOptions(departments=frozenset({"컴퓨터공학과"}), include_other=False)
    assert "직접001" not in {g.code for g in apply_filters([MAJOR, custom], options).groups}  # 학과가 달라 빠짐
    result = apply_filters([MAJOR, custom], replace(options, extra_codes=frozenset({"직접001"})))
    groups = {g.code: g for g in result.groups}
    assert "직접001" in groups and not groups["직접001"].required
    blocked = replace(options, extra_codes=frozenset({"직접001"}), free_days=frozenset({WED}))
    assert "직접001" not in {g.code for g in apply_filters([MAJOR, custom], blocked).groups}  # 공강 요일은 적용
