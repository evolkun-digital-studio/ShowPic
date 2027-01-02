"""Schema-destructive integration tests must not accept remote hosts merely named *_test."""
import pytest

from tests.db_guard import refuse_non_test_database


@pytest.mark.parametrize("host", ["aws-0-ap-south-1.pooler.supabase.com", "production.example.com"])
def test_remote_database_is_refused_even_with_test_suffix(host):
    with pytest.raises(pytest.exit.Exception, match="local"):
        refuse_non_test_database(f"postgresql+psycopg://studio:password@{host}:5432/studio_test")


@pytest.mark.parametrize("host", ["db", "localhost", "127.0.0.1", "postgres"])
def test_local_test_database_is_allowed(host):
    refuse_non_test_database(f"postgresql+psycopg://studio:password@{host}:5432/studio_test")


def test_local_non_test_database_is_still_refused():
    with pytest.raises(pytest.exit.Exception, match="non-test"):
        refuse_non_test_database("postgresql+psycopg://studio:password@db:5432/studio")
