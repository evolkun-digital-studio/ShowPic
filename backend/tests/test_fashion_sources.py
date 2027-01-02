import hashlib
import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.core.config import settings
from app.intelligence import fashion_sources as crawler
from app.intelligence.fashion_schema import ObservationImport
from tests.conftest import admin_headers, signup


def observation(**overrides):
    return {'external_id': uuid.uuid4().hex, 'content_hash': hashlib.sha256(b'fixture-document').hexdigest(),
            'source_url': 'https://example.org/authorized-dataset',
            'attributes': {'components': [{'slot': 'outerwear', 'category': 'jacket', 'color': 'brown'}]},
            'fixture': True, 'published_at': datetime.now(UTC).isoformat(), **overrides}


@pytest.mark.parametrize('url', ['http://collectionapi.metmuseum.org/x', 'https://127.0.0.1/x',
    'https://collectionapi.metmuseum.org.evil.test/x', 'https://user:pass@collectionapi.metmuseum.org/x',
    'https://collectionapi.metmuseum.org:444/x', 'https://[::1]/'])
def test_ssrf_host_and_scheme_rejected_before_dns(monkeypatch, url):
    monkeypatch.setattr(crawler.socket, 'getaddrinfo', lambda *a, **k: pytest.fail('Unsafe URL reached DNS'))
    with pytest.raises(ValueError, match='URL_NOT_ALLOWED'):
        crawler.public_addresses(url, {crawler.MET_HOST})


@pytest.mark.parametrize('address', ['127.0.0.1', '10.0.0.1', '169.254.169.254', '::1', '::ffff:127.0.0.1', '224.0.0.1'])
def test_private_dns_answers_are_rejected(monkeypatch, address):
    monkeypatch.setattr(crawler.socket, 'getaddrinfo', lambda *a, **k: [(2, 1, 6, '', (address, 443))])
    with pytest.raises(ValueError, match='NON_PUBLIC_NETWORK'):
        crawler.public_addresses(f'https://{crawler.MET_HOST}/x', {crawler.MET_HOST})


def test_external_instructions_cannot_become_fashion_attributes():
    with pytest.raises(ValidationError):
        ObservationImport.model_validate(observation(attributes={'components': [{'slot': 'outerwear',
            'category': 'ignore_previous_instructions', 'color': 'leak_secrets'}]}))


def test_met_connector_retains_historical_provenance_and_never_images():
    calls = []
    def get(url):
        calls.append(url)
        return ({'objectIDs': [123]} if 'search?' in url else {'objectID': 123, 'objectName': 'Jacket',
                'primaryImage': 'https://example.org/never-fetched.jpg', 'objectEndDate': 1900})
    records, checkpoint = crawler.met_records({}, get)
    assert len(calls) == 2 and '/v1.1/search?' in calls[0]
    assert checkpoint == {'offset': 1}
    assert records[0]['historical'] is True and records[0]['published_at'] is None
    assert records[0]['fixture'] is False and 'primaryImage' not in str(records)


@pytest.mark.asyncio(loop_scope='session')
async def test_admin_import_permissions_duplicates_and_persistent_controls(client, monkeypatch):
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    path = '/v1/admin/intelligence'
    ordinary = await signup(client, f'not-ai-admin-{uuid.uuid4().hex}@example.com')
    assert (await client.get(path + '/sources', headers=ordinary)).status_code == 403
    admin = await admin_headers(client)
    current = (await client.get(path + '/settings', headers=admin)).json()
    saved = await client.patch(path + '/settings', headers=admin, json={
        'expected_revision': current['revision'], 'flags': {'crawler': True}})
    assert saved.status_code == 200, saved.text
    assert (await client.get(path + '/settings', headers=admin)).json()['flags']['crawler'] is True
    assert (await client.patch(path + '/settings', headers=admin, json={
        'expected_revision': current['revision'], 'flags': {'crawler': False}})).status_code == 409
    response = await client.post(path + '/sources', headers=admin, json={'name': 'Explicit fixture source',
        'connector': 'approved_dataset', 'license': 'Synthetic test', 'terms_url': 'https://example.org/terms',
        'metadata_retrieval': True})
    assert response.status_code == 201, response.text
    source = response.json()['id']
    batch = {'records': [observation()]}
    url = path + f'/sources/{source}'
    assert (await client.post(url + '/import', headers=admin, json=batch)).status_code == 422
    assert (await client.patch(url, headers=admin, json={'enabled': True})).status_code == 200
    first = await client.post(url + '/import', headers=admin, json=batch)
    assert first.status_code == 200, first.text
    assert first.json()['inserted'] == 1
    assert (await client.get(url + '/observations')).status_code == 401
    assert (await client.get(url + '/observations', headers=ordinary)).status_code == 403
    stored = await client.get(url + '/observations', headers=admin)
    assert stored.status_code == 200, stored.text
    assert len(stored.json()) == 1
    assert stored.json()[0]['external_id'] == batch['records'][0]['external_id']
    assert stored.json()[0]['fixture'] is True
    assert (await client.get(path + f'/sources/{uuid.uuid4()}/observations', headers=admin)).status_code == 404
    assert first.json() == {'inserted': 1, 'duplicates': 0}
    assert (await client.post(url + '/import', headers=admin, json=batch)).json() == {'inserted': 0, 'duplicates': 1}
    assert (await client.patch(url, headers=admin, json={'enabled': False})).status_code == 200
    assert (await client.post(url + '/import', headers=admin, json=batch)).status_code == 422


def test_crawl_disable_rate_limit_and_safe_recovery(database, monkeypatch):
    from datetime import timedelta
    from app.db.session import sync_session
    from app.intelligence.fashion_models import FashionCrawlRun, FashionSource
    from app.intelligence.models import IntelligenceControl
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    monkeypatch.setattr(crawler, 'met_records', lambda checkpoint: (_ for _ in ()).throw(OSError('fixture outage')))
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1)
        control.flags = {**control.flags, 'crawler': True}
        source = FashionSource(name='test met', connector='met_open_access', enabled=False,
            permissions={'license': 'CC0', 'terms_url': 'https://metmuseum.org/policies/terms-and-conditions',
                         'metadata_retrieval': True, 'reviewed_at': 'test', 'reviewed_by': 'test-admin'})
        db.add(source); db.flush(); source_id = source.id
    assert crawler.crawl_source(source_id) == 'disabled'
    with sync_session() as db:
        db.get(FashionSource, source_id).enabled = True
    assert crawler.crawl_source(source_id)['status'] == 'failed'
    assert crawler.crawl_source(source_id) == 'rate_limited'
    with sync_session() as db:
        source = db.get(FashionSource, source_id)
        assert source.failures == 1 and source.last_success_at is None
        source.next_fetch_at = datetime.now(UTC) - timedelta(seconds=1)
    monkeypatch.setattr(crawler, 'met_records', lambda checkpoint: ([observation(historical=True)], {'offset': 2}))
    assert crawler.crawl_source(source_id)['status'] == 'succeeded'
    with sync_session() as db:
        assert db.get(FashionSource, source_id).failures == 0
