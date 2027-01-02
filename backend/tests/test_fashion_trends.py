import hashlib
from datetime import UTC, datetime, timedelta

from app.intelligence.trends import calculate


def sample(index, now, **overrides):
    return {'id': str(index), 'source_id': str(index % 3), 'independence_group': f'source{index % 3}.example',
            'content_hash': hashlib.sha256(str(index).encode()).hexdigest(), 'published_at': now,
            'attributes': {'components': [{'slot': 'outerwear', 'category': 'jacket', 'color': 'brown'},
                                           {'slot': 'bottom', 'category': 'jeans', 'color': 'blue'}]}, **overrides}


def test_historical_fixture_future_and_undated_records_never_become_live_trends():
    now = datetime.now(UTC)
    rows = [sample(1, now, historical=True), sample(2, now, fixture=True),
            sample(3, now, published_at=None), sample(4, now + timedelta(days=1))]
    assert calculate(rows, now=now) == []


def test_syndication_and_alias_sources_cannot_create_false_evidence():
    now = datetime.now(UTC)
    rows = [sample(index, now, content_hash='same-document') for index in range(20)]
    trend = next(t for t in calculate(rows, now=now) if t['key'] == 'category:jacket')
    assert trend['observations'] == 1 and trend['status'] == 'insufficient_evidence'
    rows = [sample(index, now, independence_group='one-editor.example') for index in range(20)]
    assert all(t['status'] == 'insufficient_evidence' for t in calculate(rows, now=now))
    assert all(t['status'] == 'insufficient_evidence' for t in calculate(
        [sample(index, now, independence_group=None) for index in range(20)], now=now))
    products = [sample(index, now, attributes={'canonical_product_id': 'same-product',
        'components': [{'slot': 'upper', 'category': 'shirt'}]}) for index in range(20)]
    assert all(t['observations'] == 1 for t in calculate(products, now=now))


def test_supported_windows_decay_and_evidence_backed_scores():
    now = datetime.now(UTC)
    fresh = [sample(i, now - timedelta(hours=1)) for i in range(10)]
    older = [{**r, 'published_at': now - timedelta(days=6)} for r in fresh]
    for window in (7, 30, 90, 180):
        one = next(t for t in calculate(fresh, now=now, window_days=window) if t['key'] == 'category:jacket')
        two = next(t for t in calculate(older, now=now, window_days=window) if t['key'] == 'category:jacket')
        assert one['status'] == 'emerging' and one['source_count'] == 3
        assert one['score'] > two['score']
        assert one['confidence'] is None and len(one['evidence_ids']) == 10
        assert one['sample_share_interval_95'][0] < 1


def test_database_recalculation_excludes_fixtures_and_revoked_source(database, monkeypatch):
    from app.core.config import settings
    from app.db.session import sync_session
    from app.intelligence.fashion_models import FashionSource
    from app.intelligence.fashion_sources import import_observations
    from app.intelligence.models import IntelligenceControl
    from app.intelligence.trends import current_trends, recalculate
    from tests.test_fashion_sources import observation
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1)
        control.flags = {**control.flags, 'trend_analysis': True}
        sources = []
        for index in range(3):
            source = FashionSource(name=f'test observed metadata {index}', connector='approved_dataset', enabled=True,
                permissions={'license': 'synthetic software test', 'terms_url': f'https://source{index}.example/terms',
                             'independence_group': f'reviewed-test-publisher-{index}',
                             'metadata_retrieval': True, 'reviewed_at': 'test', 'reviewed_by': 'test'})
            db.add(source); db.flush(); sources.append(source.id)
            import_observations(db, source, [observation(fixture=False, content_hash=hashlib.sha256(f'{index}-{i}'.encode()).hexdigest())
                                             for i in range(3)])
    assert recalculate()['status'] == 'succeeded'
    with sync_session() as db:
        assert any(t['key'] == 'category:jacket' for t in current_trends(db))
        db.get(FashionSource, sources[0]).enabled = False
        db.flush()
        assert current_trends(db) == []
