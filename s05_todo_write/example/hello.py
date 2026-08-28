def greet(name: str) -> None:
    """Print a greeting message for the given name.

    Args:
        name: The name of the person to greet.
    """
    message: str = "Hello, " + name
    print(message)


if __name__ == "__main__":
    greet("Claude")
