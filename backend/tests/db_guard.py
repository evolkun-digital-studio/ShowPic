"""The test session drops the whole public schema: it must only ever run against a database named *_test.
Imports nothing from app, so the check can run before any engine exists."""

from sqlalchemy.engine import make_url


def non_test_database(*urls: str) -> str | None:
    """The first database name among urls that does not end in "_test", or None when all are test databases."""
    for url in urls:
        name = make_url(url).database or ""
        if not name.endswith("_test"):
            return name
    return None


def refuse_non_test_database(*urls: str) -> None:
    import pytest

    name = non_test_database(*urls)
    if name is not None:
        pytest.exit(f"Refusing to run tests against a non-test database: {name}", returncode=2)
