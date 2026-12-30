"""Write a persistent, gitignored Docker connection profile; no credentials are printed.

Run in the backend image with the checkout mounted at /workspace:
  python /workspace/deploy/supabase/connect_local.py --workspace /workspace
"""
import argparse
import json
from pathlib import Path
import shutil

from dotenv import dotenv_values, set_key
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    secret = workspace / '.env.supabase.local'
    app_env = workspace / '.env'
    values = dotenv_values(secret, interpolate=False)
    url = make_url(values['DATABASE_URL'])
    if url.port != 5432 or not (url.host or '').endswith('.pooler.supabase.com'):
        raise ValueError('Supabase session pooler on port 5432 is required')
    sync = url.set(drivername='postgresql+psycopg', query={'sslmode': 'require'})
    engine = create_engine(sync, pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            assert conn.execute(text('SELECT 1')).scalar_one() == 1
            assert conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == '0022'
    finally:
        engine.dispose()
    backup = workspace / 'backups/supabase-connect-2026-12-30/.env.before'
    backup.parent.mkdir(parents=True, exist_ok=True)
    if not backup.exists():
        shutil.copy2(app_env, backup)
    updates = {
        'DOCKER_DATABASE_URL': url.set(drivername='postgresql+asyncpg', query={'ssl': 'require'}).render_as_string(hide_password=False),
        'DOCKER_SYNC_DATABASE_URL': sync.render_as_string(hide_password=False),
        'DOCKER_DB_POOL_SIZE': '1', 'DOCKER_DB_MAX_OVERFLOW': '0',
        'DOCKER_DB_SYNC_POOL_SIZE': '1', 'DOCKER_DB_SYNC_MAX_OVERFLOW': '0',
        'DOCKER_REDIS_URL': 'redis://redis:6379/8', 'DOCKER_BROKER_URL': 'redis://redis:6379/9',
        'DOCKER_OPENAI_API_KEY': '', 'DOCKER_SKIP_DB_BOOTSTRAP': '1',
    }
    for key, value in updates.items():
        set_key(str(app_env), key, value, quote_mode='always')
    print(json.dumps({'profile_written': True, 'session_pooler_port': 5432,
                      'async_pool_cap': 1, 'sync_pool_cap': 1, 'paid_ai_disabled': True,
                      'existing_database_bootstrap_skipped': True, 'previous_env_backed_up': True}))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        raise SystemExit(f'Connection profile failed ({type(exc).__name__}); credentials omitted') from None
