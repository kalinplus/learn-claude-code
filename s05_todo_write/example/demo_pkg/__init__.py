"""demo_pkg — a small demonstration package.

Public API:
    reverse_string: Reverse a string.
    is_palindrome: Check whether a string is a palindrome.
    celsius_to_fahrenheit: Convert Celsius to Fahrenheit.
"""

from demo_pkg.utils import (
    celsius_to_fahrenheit,
    is_palindrome,
    reverse_string,
)

__all__ = [
    "reverse_string",
    "is_palindrome",
    "celsius_to_fahrenheit",
]

__version__ = "0.1.0"
