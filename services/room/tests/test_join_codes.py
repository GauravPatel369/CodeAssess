from __future__ import annotations

from room_service.service import generate_join_code


def test_join_codes_avoid_ambiguous_characters() -> None:
    """Codes get read aloud on a call; 0/O and 1/I/L are how that goes wrong."""
    for _ in range(200):
        assert not set(generate_join_code()) & set("01ILO")


def test_join_codes_do_not_repeat() -> None:
    codes = {generate_join_code() for _ in range(2000)}
    assert len(codes) == 2000
