"""Crash-resilient local test evidence; never reads environment credentials or application records."""
import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

RUN = uuid.uuid4().hex


def append(data):
    destination = os.environ.get('DRAPECAM_TEST_PROGRESS')
    if destination:
        with Path(destination).open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'run': RUN, **data}, sort_keys=True) + '\n')


def pytest_collection_finish(session):
    digest = hashlib.sha256()
    for directory in ('app', 'tests', 'alembic'):
        for root, directories, files in os.walk(directory):
            directories[:] = sorted(name for name in directories
                if name not in {'images', '__pycache__', '.venv', 'node_modules'})
            for name in sorted(files):
                if name.endswith('.py'):
                    path = Path(root) / name
                    digest.update(str(path).encode()); digest.update(path.read_bytes())
    append({'type': 'collection', 'date': datetime.now(UTC).isoformat(), 'source_sha256': digest.hexdigest(),
            'nodeids': [item.nodeid for item in session.items]})


def pytest_runtest_logreport(report):
    if report.when == 'call' or report.failed or report.skipped:
        append({'type': 'result', 'nodeid': report.nodeid, 'phase': report.when,
                'outcome': report.outcome, 'duration_seconds': report.duration,
                'expected_failure': bool(getattr(report, 'wasxfail', False))})
    if report.failed:
        print(f'\nFAILED_CHECK {report.nodeid} [{report.when}]', flush=True)
