"""The Elo maths, which moved here unchanged from the monolith."""

from __future__ import annotations

import pytest
from rating_service.elo import (
    ESTABLISHED_AFTER_ATTEMPTS,
    K_USER_ESTABLISHED,
    K_USER_NEW,
    expected_score,
    k_factor,
)


def test_equal_ratings_expect_an_even_result() -> None:
    assert expected_score(1200, 1200) == pytest.approx(0.5)


def test_a_400_point_gap_is_roughly_ten_to_one() -> None:
    assert expected_score(1600, 1200) == pytest.approx(10 / 11, rel=1e-3)


def test_expectations_of_both_sides_sum_to_one() -> None:
    for a, b in [(900, 1500), (1200, 1210), (2000, 800)]:
        assert expected_score(a, b) + expected_score(b, a) == pytest.approx(1.0)


def test_new_users_move_faster_than_established_ones() -> None:
    assert k_factor(0) == K_USER_NEW
    assert k_factor(ESTABLISHED_AFTER_ATTEMPTS) == K_USER_ESTABLISHED
    assert K_USER_NEW > K_USER_ESTABLISHED
