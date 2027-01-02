"""Integration tests run against real Postgres + Redis + S3 (MinIO in Docker). Celery runs tasks inline.

See "Running tests safely" in the README: the session fixture DROPS the public schema, so pytest refuses to start
(exit code 2) unless DATABASE_URL and SYNC_DATABASE_URL name a database ending in "_test". The check runs before
anything from app is imported, so on a refusal no engine is created and nothing connects.
Fixtures and helpers live in tests/fixtures.py; test files import the helpers from here.
"""

import os

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://studio:studio@localhost:5432/studio_test")
os.environ.setdefault("SYNC_DATABASE_URL", "postgresql+psycopg://studio:studio@localhost:5432/studio_test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/5")
os.environ.setdefault("BROKER_URL", "redis://localhost:6379/6")
os.environ.setdefault("S3_BUCKET", "studio-test")
os.environ["OPENAI_API_KEY"] = ""  # always the mock provider in tests
os.environ["QA_ALLOW_UNVERIFIED"] = "false"  # strict QA tests must not inherit local acceptance overrides
os.environ["SIGNUP_FREE_CREDITS"] = "20"
os.environ.setdefault("FILES_MODE", "proxy")  # browser file access through /v1/files (same-origin)
os.environ.setdefault("DATASET_EXPORT_SALT", "test-dataset-salt-0123456789")  # app.scripts.export_dataset

from tests.db_guard import non_local_database, non_test_database, refuse_non_test_database  # noqa: E402

_REFUSED = (non_test_database(os.environ["DATABASE_URL"], os.environ["SYNC_DATABASE_URL"])
            or non_local_database(os.environ["DATABASE_URL"], os.environ["SYNC_DATABASE_URL"]))

if _REFUSED is not None:

    def pytest_configure(config):
        # pytest.exit here (not at import) so pytest reports it and exits with returncode 2, not an import error
        refuse_non_test_database(os.environ["DATABASE_URL"], os.environ["SYNC_DATABASE_URL"])

else:
    from tests.fixtures import (  # noqa: F401
        Apparel_photo,
        _no_real_metadata_cleaner,
        _mock_garment_vision,
        _functional_qa_mask,
        api_path,
        client,
        database,
        get_url,
        put_url,
        signup,
        upload,
        admin_headers,
        admin_from_user,
    )
