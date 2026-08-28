"""Utility functions for demo_pkg.

Every function here is pure (no side-effects) and fully type-annotated.
"""

__all__ = [
    "reverse_string",
    "is_palindrome",
    "celsius_to_fahrenheit",
]


def reverse_string(text: str) -> str:
    """Return the reversed version of *text*.

    Args:
        text: The string to reverse.

    Returns:
        A new string with characters in reverse order.

    Raises:
        TypeError: If *text* is not a ``str``.

    Examples:
        >>> reverse_string("hello")
        'olleh'
        >>> reverse_string("")
        ''
    """
    if not isinstance(text, str):
        raise TypeError(f"Expected str, got {type(text).__name__}")
    return text[::-1]


def is_palindrome(text: str) -> bool:
    """Check whether *text* reads the same forwards and backwards.

    The comparison is **case-insensitive** and ignores non-alphanumeric
    characters so that phrases like ``"Race car!"`` count as palindromes.

    Args:
        text: The string to test.

    Returns:
        ``True`` if *text* is a palindrome, ``False`` otherwise.

    Examples:
        >>> is_palindrome("Race car!")
        True
        >>> is_palindrome("hello")
        False
        >>> is_palindrome("")
        True
    """
    if not isinstance(text, str):
        raise TypeError(f"Expected str, got {type(text).__name__}")
    cleaned: str = "".join(ch.lower() for ch in text if ch.isalnum())
    return cleaned == cleaned[::-1]


def celsius_to_fahrenheit(celsius: float) -> float:
    """Convert a Celsius temperature to Fahrenheit.

    Args:
        celsius: Temperature in degrees Celsius.

    Returns:
        Equivalent temperature in degrees Fahrenheit.

    Raises:
        TypeError: If *celsius* is not a number.

    Examples:
        >>> celsius_to_fahrenheit(0)
        32.0
        >>> celsius_to_fahrenheit(100)
        212.0
    """
    if not isinstance(celsius, (int, float)):
        raise TypeError(f"Expected int or float, got {type(celsius).__name__}")
    return float(celsius) * 9 / 5 + 32
