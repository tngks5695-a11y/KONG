"""솔버 성능 측정: 가지치기 on/off, 그룹 정렬 기준별 노드 수·시간.

    python benchmarks/bench_solver.py                         # mock 데이터만
    python benchmarks/bench_solver.py --real 개설강좌.xlsx     # 실제 파일 시나리오 추가
    python benchmarks/bench_solver.py --timeout 30            # 끝나지 않는 설정의 시간 제한(초)

결과는 README의 성능 표에 옮긴다. 시간은 실행 환경에 따라 달라지고, 노드 수는 같다.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from timetable import config  # noqa: E402
from timetable.filters import FilterOptions, apply_filters  # noqa: E402
from timetable.loader import load_course_table  # noqa: E402
from timetable.models import Course  # noqa: E402
from timetable.parser import build_courses  # noqa: E402
from timetable.solver import GROUP_ORDERS, SolverOptions, solve  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CSE = frozenset({"컴퓨터공학과"})


@dataclass(frozen=True)
class Scenario:
    """측정 시나리오."""

    name: str
    source: str  # "mock50" | "mock200" | "real"
    filters: FilterOptions
    solver: SolverOptions


PRUNING_CONFIGS = {
    "모두 켬": {},
    "학점 상한 끔": {"prune_credit_upper": False},
    "학점 하한(suffix) 끔": {"prune_credit_lower": False},
    "시간 충돌 끔": {"prune_conflict": False},
    "모두 끔": {"prune_credit_upper": False, "prune_credit_lower": False, "prune_conflict": False},
}


def scenarios(real: bool) -> list[Scenario]:
    """측정할 시나리오 목록."""
    items = [
        Scenario("mock 50 · 컴공 2학년 · 15~18학점", "mock50",
                 FilterOptions(departments=CSE, grades=frozenset({2})),
                 SolverOptions(min_credits=15, max_credits=18)),
        Scenario("mock 200 · 컴공 2학년 · 12~15학점 · 교양≤6", "mock200",
                 FilterOptions(departments=CSE, grades=frozenset({2})),
                 SolverOptions(min_credits=12, max_credits=15, max_general_credits=6)),
        Scenario("mock 200 · 컴공 2학년 · 15~18학점 · 교양≤6", "mock200",
                 FilterOptions(departments=CSE, grades=frozenset({2})),
                 SolverOptions(min_credits=15, max_credits=18, max_general_credits=6)),
    ]
    if real:
        items += [
            Scenario("실제 · 컴공 2학년 · 15~18학점 · 교양≤3", "real",
                     FilterOptions(departments=CSE, grades=frozenset({2})),
                     SolverOptions(min_credits=15, max_credits=18, max_general_credits=3)),
            Scenario("실제 · 컴공 2학년 · 15~18학점 · 교양≤6", "real",
                     FilterOptions(departments=CSE, grades=frozenset({2})),
                     SolverOptions(min_credits=15, max_credits=18, max_general_credits=6)),
            Scenario("실제 · 간호 3학년 · 15~18학점 · 교양≤3", "real",
                     FilterOptions(departments=frozenset({"간호학과(주)"}), grades=frozenset({3})),
                     SolverOptions(min_credits=15, max_credits=18, max_general_credits=3)),
        ]
    return items


def load(source: str, real_path: Path | None) -> list[Course]:
    """시나리오 데이터의 Course 목록."""
    path = {
        "mock50": DATA_DIR / config.MOCK_SMALL_FILENAME,
        "mock200": DATA_DIR / config.MOCK_LARGE_FILENAME,
        "real": real_path,
    }[source]
    return build_courses(load_course_table(path).table).courses


def row(label: str, result) -> str:
    """표 한 줄."""
    status = f"시간 제한({result.elapsed_sec:.0f}초)에서 중단" if result.timed_out else "완료"
    return (
        f"| {label} | {result.nodes:,} | {result.solutions:,} | {result.elapsed_sec:.2f} | {status} |"
    )


def main() -> None:
    """측정 실행."""
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--real", type=Path, default=None)
    cli.add_argument("--timeout", type=float, default=60.0)
    cli.add_argument("--skip-pruning", action="store_true")
    cli.add_argument("--skip-order", action="store_true")
    args = cli.parse_args()

    cache: dict[str, list[Course]] = {}
    for sc in scenarios(args.real is not None):
        if sc.source not in cache:
            cache[sc.source] = load(sc.source, args.real)
        filtered = apply_filters(cache[sc.source], sc.filters)
        print(f"\n### {sc.name} (그룹 {len(filtered.groups)}개, 분반 {filtered.section_count}개)\n")
        base = replace(sc.solver, timeout_sec=args.timeout)
        if not args.skip_pruning:
            print(f"가지치기 (정렬: {base.group_order})\n")
            print("| 설정 | 노드 | 유효 조합 | 시간(초) | 상태 |\n|---|---:|---:|---:|---|")
            for label, flags in PRUNING_CONFIGS.items():
                print(row(label, solve(filtered.groups, replace(base, **flags))), flush=True)
        if not args.skip_order:
            print("\n그룹 정렬 기준 (가지치기 모두 켬)\n")
            print("| 정렬 | 노드 | 유효 조합 | 시간(초) | 상태 |\n|---|---:|---:|---:|---|")
            for order in GROUP_ORDERS:
                print(row(order, solve(filtered.groups, replace(base, group_order=order))), flush=True)


if __name__ == "__main__":
    main()
