"""Phase 1: 비트마스크 헬퍼와 mock 데이터 생성기 테스트."""

from __future__ import annotations

import re

import pytest

from timetable import config
from timetable.mock_data import (
    MALFORMED_TIME_TEXTS,
    SHOWCASE_MALFORMED_TEXTS,
    SHOWCASE_ONLINE_TEXTS,
    generate_sections,
)
from timetable.models import Category, Course, mask_to_slots, slot_bit, slots_to_mask


PER_DAY = config.PERIODS_PER_DAY


def test_slot_bit_layout() -> None:
    assert config.MIN_PERIOD == 0 and PER_DAY == config.MAX_PERIOD + 1
    assert slot_bit(0, config.MIN_PERIOD) == 0  # 월요일 0교시
    assert slot_bit(0, config.MAX_PERIOD) == PER_DAY - 1
    assert slot_bit(1, config.MIN_PERIOD) == PER_DAY  # 화요일 0교시
    assert slot_bit(2, 4) == 2 * PER_DAY + (4 - config.MIN_PERIOD)


def test_slot_bits_are_unique_for_every_cell() -> None:
    # 요구사항 식(day*MAX_PERIOD + period-1)은 0교시에서 전날 마지막 교시와 겹친다 → 일반화한 식 검증
    bits = {slot_bit(d, p) for d in range(len(config.DAYS)) for p in range(config.MIN_PERIOD, config.MAX_PERIOD + 1)}
    assert len(bits) == len(config.DAYS) * PER_DAY
    assert bits == set(range(len(config.DAYS) * PER_DAY))


def test_slot_bit_matches_spec_formula_when_periods_start_at_1() -> None:
    max_period = 13
    for day in range(len(config.DAYS)):
        for period in range(1, max_period + 1):
            assert slot_bit(day, period, 1, max_period) == day * max_period + (period - 1)


@pytest.mark.parametrize(
    ("day", "period"),
    [(-1, 1), (len(config.DAYS), 1), (0, config.MIN_PERIOD - 1), (0, config.MAX_PERIOD + 1)],
)
def test_slot_bit_out_of_range(day: int, period: int) -> None:
    with pytest.raises(ValueError):
        slot_bit(day, period)


def test_mask_roundtrip() -> None:
    slots = frozenset({(0, 0), (0, 1), (0, 2), (2, 9), (3, 10), (5, 15), (6, config.MAX_PERIOD)})
    assert mask_to_slots(slots_to_mask(slots)) == slots
    assert slots_to_mask([]) == 0
    assert slots_to_mask([(0, config.MIN_PERIOD)]) != slots_to_mask([(6, config.MAX_PERIOD)])


def _course(code: str, slots: set[tuple[int, int]]) -> Course:
    return Course(code, "01", code, 3.0, Category.MAJOR, "전필", "X", frozenset(), "P",
                  frozenset(slots), slots_to_mask(slots), False, "")


def test_course_conflict_and_keys() -> None:
    a = _course("A", {(0, 1), (0, 2)})
    b = _course("B", {(0, 2), (1, 1)})
    c = _course("C", {(0, 3)})
    assert a.conflicts_with(b) and not a.conflicts_with(c)
    assert a.key == ("A", "01") and a.group == "A" and a.is_major and not a.is_general
    assert len({a, b, c, _course("A", {(0, 1), (0, 2)})}) == 3  # 해시 가능, 값 동등


def test_mock_is_deterministic() -> None:
    assert generate_sections(config.MOCK_LARGE_SIZE) == generate_sections(config.MOCK_LARGE_SIZE)
    assert generate_sections(config.MOCK_LARGE_SIZE, seed=1) != generate_sections(config.MOCK_LARGE_SIZE)


@pytest.mark.parametrize("size", [config.MOCK_SMALL_SIZE, config.MOCK_LARGE_SIZE])
def test_mock_sizes_and_groups(size: int) -> None:
    sections = generate_sections(size)
    assert len(sections) == size
    keys = [(s.code, s.section) for s in sections]
    assert len(set(keys)) == size  # (코드, 분반) 고유
    assert any(sum(1 for s in sections if s.code == code) > 1 for code, _ in keys)  # 분반 여러 개인 그룹 존재


def test_small_mock_covers_every_case() -> None:
    sections = generate_sections(config.MOCK_SMALL_SIZE)
    texts = {s.time_text for s in sections}
    assert set(SHOWCASE_ONLINE_TEXTS) <= texts
    assert set(SHOWCASE_MALFORMED_TEXTS) <= texts
    assert sum(1 for s in sections if s.continuation_text) == 2
    night = [s for s in sections if s.expected_slots and max(p for _, p in s.expected_slots) > config.DAY_PERIOD_COUNT]
    night_letters = "".join(config.NIGHT_PERIOD_LABELS)
    assert any(re.search(f"[{night_letters}]", s.time_text) for s in night)  # 야간 문자 표기
    assert any(":" in s.time_text for s in night)  # 야간 시각 표기
    markers = {"-": "범위", "(": "괄호", ":": "시각", "/": "슬래시", ", ": "쉼표 요일구분"}
    for marker in markers:
        assert any(marker in s.time_text for s in sections if s.expected_slots), markers[marker]
    # 실제 포털 형식("월1 월2 수3")과 0교시
    real_format = re.compile(r"^[월화수목금토]\d+( [월화수목금토]\d+)+$")
    assert any(real_format.match(s.time_text) for s in sections)
    assert any(p == config.MIN_PERIOD for s in sections if s.expected_slots for _, p in s.expected_slots)


def test_mock_truth_is_consistent() -> None:
    for s in generate_sections(config.MOCK_LARGE_SIZE):
        if s.time_text in MALFORMED_TIME_TEXTS:
            assert s.expected_slots is None
        elif s.expected_online:
            assert s.expected_slots == frozenset()
        else:
            assert s.expected_slots
            assert all(
                config.MIN_PERIOD <= p <= config.MAX_PERIOD and 0 <= d < len(config.DAYS)
                for d, p in s.expected_slots
            )
