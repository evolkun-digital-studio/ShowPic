"""Reversal runs only after the shared fixture has enforced a local *_test DB."""
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.db.session import sync_engine
from tests.fixtures import HERE


def test_optional_intelligence_migrations_preserve_existing_business_tables(database):
    cfg = Config(f"{HERE}/alembic.ini")
    cfg.set_main_option('script_location', f'{HERE}/alembic')
    with sync_engine.connect() as conn:
        before = conn.scalar(text('SELECT count(*) FROM workspaces'))
    command.downgrade(cfg, '0026')
    assert 'generation_learning_events' not in inspect(sync_engine).get_table_names()
    command.upgrade(cfg, 'head')
    tables = inspect(sync_engine).get_table_names()
    assert {'generation_learning_events', 'garment_embeddings'} <= set(tables)
    with sync_engine.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM workspaces')) == before
        assert conn.scalar(text("SELECT relrowsecurity FROM pg_class WHERE relname = 'generation_learning_events'"))
        assert conn.scalar(text("SELECT relrowsecurity FROM pg_class WHERE relname = 'intelligence_feedback_ratings'"))
    with sync_engine.begin() as conn:
        assert conn.scalar(text('SELECT count(*) FROM intelligence_controls')) == 1
        conn.execute(text('SET LOCAL ROLE pg_read_all_data'))
        assert conn.scalar(text('SELECT count(*) FROM intelligence_controls')) == 0


def test_stamped_optional_schema_can_be_repaired_without_rewriting_history(database):
    from app.scripts.repair_intelligence_schema import repair
    cfg = Config(f'{HERE}/alembic.ini')
    cfg.set_main_option('script_location', f'{HERE}/alembic')
    with sync_engine.connect() as conn:
        before = conn.scalar(text('SELECT count(*) FROM workspaces'))
    command.downgrade(cfg, '0026')
    command.stamp(cfg, '0028')  # reproduce the observed development schema drift in local *_test only
    with sync_engine.begin() as conn:
        assert len(repair(conn)['missing_groups']) == 2
        assert repair(conn, apply=True)['version_preserved'] == '0028'
        assert repair(conn, apply=True)['missing_groups'] == []
    command.upgrade(cfg, 'head')
    with sync_engine.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM workspaces')) == before
        assert conn.scalar(text('SELECT version_num FROM alembic_version')) == ScriptDirectory.from_config(cfg).get_current_head()
