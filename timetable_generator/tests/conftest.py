"""테스트 공용 픽스처."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.g1_fixture import write_g1_like


@pytest.fixture(scope="session")
def g1_like_xlsx(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """G1 구조의 작은 엑셀 경로."""
    return write_g1_like(tmp_path_factory.mktemp("g1") / "g1_like.xlsx")
