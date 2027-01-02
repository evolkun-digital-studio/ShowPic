"""Repair an optional intelligence schema whose revisions were previously stamped.

Only complete missing migration groups are repairable; partial groups require review.
Runs in one transaction, preserves the version ledger and all existing application data.
"""
import argparse
import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, pool, text

from app.core.config import settings


GROUPS = (
    ('0027_intelligence_events.py', {
        'intelligence_controls', 'generation_learning_events', 'generation_feature_snapshots',
        'generation_quality_scores', 'generation_failure_events',
    }),
    ('0028_garment_embeddings.py', {'garment_embeddings'}),
)


def repair(connection, *, apply=False):
    version = connection.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
    if version != '0028':
        raise RuntimeError('Repair is restricted to the known stamped revision 0028.')
    tables = set(inspect(connection).get_table_names())
    missing = []
    for filename, group in GROUPS:
        present = tables & group
        if present and present != group:
            raise RuntimeError(f'Partial schema for {filename}; manual review required.')
        if not present:
            missing.append(filename)
    if apply:
        # In the application image scripts live under app/scripts; repository mounts
        # include the migration directory beside app.
        directory = Path(__file__).resolve().parents[2] / 'alembic' / 'versions'
        with Operations.context(MigrationContext.configure(connection)):
            for filename in missing:
                spec = importlib.util.spec_from_file_location('repair_migration', directory / filename)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                module.upgrade()
    return {'version_preserved': version, 'missing_groups': missing, 'applied': apply}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if settings.environment not in {'local', 'development', 'test'}:
        raise RuntimeError('This repair is restricted to development environments.')
    engine = create_engine(settings.sync_database_url, poolclass=pool.NullPool)
    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL lock_timeout = '5s'"))
            connection.execute(text("SET LOCAL statement_timeout = '60s'"))
            print(repair(connection, apply=args.apply))
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
