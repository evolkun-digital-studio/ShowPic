"""Bootstrap a Supabase application admin using a read-only mounted, gitignored dotenv file.

    python bootstrap_admin.py --env-file /run/secrets/.env.supabase.local --email ADDRESS --name NAME --promote-existing

No password is accepted on the command line. Existing accounts are never reset by this wrapper.
"""
import argparse
import json
import os

from dotenv import dotenv_values
from sqlalchemy.engine import make_url


def configure(env_file: str) -> dict:
    values = dotenv_values(env_file, interpolate=False)
    raw = values.get("DATABASE_URL")
    if not raw:
        raise ValueError("DATABASE_URL is missing from the secret file")
    url = make_url(raw)
    if url.port != 5432 or not (url.host or "").endswith(".pooler.supabase.com"):
        raise ValueError("Expected the configured Supabase session pooler on port 5432")
    os.environ["DATABASE_URL"] = url.set(drivername="postgresql+asyncpg", query={"ssl": "require"}).render_as_string(hide_password=False)
    os.environ["SYNC_DATABASE_URL"] = url.set(drivername="postgresql+psycopg", query={"sslmode": "require"}).render_as_string(hide_password=False)
    for key, value in {"DB_POOL_SIZE": "1", "DB_MAX_OVERFLOW": "0", "DB_SYNC_POOL_SIZE": "1",
                       "DB_SYNC_MAX_OVERFLOW": "0", "OPENAI_API_KEY": ""}.items():
        os.environ[key] = value
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--name")
    parser.add_argument("--promote-existing", action="store_true")
    args = parser.parse_args()
    try:
        values = configure(args.env_file)
        if not values.get("ADMIN_INITIAL_PASSWORD"):
            raise ValueError("ADMIN_INITIAL_PASSWORD is missing from the secret file")
        from app.db.session import sync_session, sync_engine
        from app.scripts.create_admin import bootstrap_admin

        try:
            with sync_session() as db:
                result = bootstrap_admin(db, email=args.email, name=args.name,
                                         password=values["ADMIN_INITIAL_PASSWORD"],
                                         promote_existing=args.promote_existing)
            print(json.dumps({"created": result.created, "promoted": result.promoted,
                              "existing_password_preserved": not result.created,
                              "application_role": "admin", "session_pooler_port": 5432}))
        finally:
            sync_engine.dispose()
    except Exception as exc:
        reason = str(exc) if type(exc).__name__ == "BootstrapError" else type(exc).__name__
        raise SystemExit(f"Admin bootstrap failed ({reason}); credentials omitted") from None


if __name__ == "__main__":
    main()
