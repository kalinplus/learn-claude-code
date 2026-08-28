"""Tests for demo_pkg.utils.

Run with::

    python -m pytest s05_todo_write/example/demo_pkg/tests/ -v
"""

import math

import pytest

from demo_pkg.utils import (
    celsius_to_fahrenheit,
    is_palindrome,
    reverse_string,
)


# ── reverse_string ──────────────────────────────────────────────
class TestReverseString:
    def test_basic(self) -> None:
        assert reverse_string("hello") == "olleh"

    def test_empty_string(self) -> None:
        assert reverse_string("") == ""

    def test_single_char(self) -> None:
        assert reverse_string("a") == "a"

    def test_palindrome_unchanged(self) -> None:
        assert reverse_string("racecar") == "racecar"

    def test_unicode(self) -> None:
        assert reverse_string("café") == "éfac"

    def test_type_error(self) -> None:
        with pytest.raises(TypeError):
            reverse_string(123)  # type: ignore[arg-type]


# ── is_palindrome ───────────────────────────────────────────────
class TestIsPalindrome:
    def test_simple_palindrome(self) -> None:
        assert is_palindrome("racecar") is True

    def test_case_insensitive(self) -> None:
        assert is_palindrome("RaceCar") is True

    def test_with_punctuation_and_spaces(self) -> None:
        assert is_palindrome("Race car!") is True

    def test_not_palindrome(self) -> None:
        assert is_palindrome("hello") is False

    def test_empty_string_is_palindrome(self) -> None:
        assert is_palindrome("") is True

    def test_type_error(self) -> None:
        with pytest.raises(TypeError):
            is_palindrome(None)  # type: ignore[arg-type]


# ── celsius_to_fahrenheit ───────────────────────────────────────
class TestCelsiusToFahrenheit:
    def test_freezing(self) -> None:
        assert celsius_to_fahrenheit(0) == 32.0

    def test_boiling(self) -> None:
        assert celsius_to_fahrenheit(100) == 212.0

    def test_negative(self) -> None:
        assert celsius_to_fahrenheit(-40) == -40.0

    def test_float_input(self) -> None:
        result = celsius_to_fahrenheit(37.5)
        assert math.isclose(result, 99.5, abs_tol=1e-9)

    def test_returns_float(self) -> None:
        assert isinstance(celsius_to_fahrenheit(0), float)

    def test_type_error(self) -> None:
        with pytest.raises(TypeError):
            celsius_to_fahrenheit("hot")  # type: ignore[arg-type]
