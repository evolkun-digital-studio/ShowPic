"""Small read-only connector registry with DNS-pinned HTTPS and bounded responses.

Only the documented Met Open Access API is network-enabled; it supplies historical
garment metadata, never evidence of current trends. Dataset imports require recorded
admin permission and retain original publication dates and source identifiers.
"""
import hashlib
import http.client
import ipaddress
import json
import socket
import ssl
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.db.session import sync_session
from app.intelligence.fashion_models import FashionCrawlRun, FashionObservation, FashionSource
from app.intelligence.fashion_schema import FashionAttributes, ObservationImport
from app.intelligence.models import IntelligenceControl

MET_HOST = 'collectionapi.metmuseum.org'
MAX_BYTES = 2_000_000


def public_addresses(url, allowed_hosts):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.hostname not in allowed_hosts or parsed.port not in (None, 443)
            or parsed.username or parsed.password or parsed.fragment):
        raise ValueError('URL_NOT_ALLOWED')
    addresses = {entry[4][0] for entry in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)}
    if not addresses or any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast
                            or ipaddress.ip_address(ip).is_reserved for ip in addresses):
        raise ValueError('NON_PUBLIC_NETWORK')
    return parsed, sorted(addresses)


def fetch_json(url):
    parsed, addresses = public_addresses(url, {MET_HOST})
    # Pin the checked address while preserving the original hostname for TLS verification.
    connection = http.client.HTTPSConnection(parsed.hostname, timeout=10, context=ssl.create_default_context())
    connection._create_connection = lambda address, timeout=10, source_address=None: socket.create_connection(
        (addresses[0], 443), timeout=timeout, source_address=source_address)
    try:
        path = parsed.path + ('?' + parsed.query if parsed.query else '')
        connection.request('GET', path, headers={'User-Agent': 'Drapecam-FashionKnowledge/1.0', 'Accept': 'application/json'})
        response = connection.getresponse()
        if response.status != 200:  # Redirects never bypass the host/DNS checks.
            raise ValueError(f'HTTP_{response.status}')
        if 'application/json' not in response.getheader('Content-Type', ''):
            raise ValueError('NON_JSON_RESPONSE')
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError('RESPONSE_TOO_LARGE')
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError('INVALID_DOCUMENT')
        return data
    finally:
        connection.close()


def permitted(source):
    p = source.permissions or {}
    return bool(source.enabled and p.get('metadata_retrieval') is True and p.get('license')
                and p.get('terms_url') and p.get('reviewed_at') and p.get('reviewed_by'))


def import_observations(db, source, records):
    if not permitted(source):
        raise ValueError('SOURCE_PERMISSION_REQUIRED')
    if not 1 <= len(records) <= 200:
        raise ValueError('IMPORT_BATCH_LIMIT')
    inserted = 0
    for value in records:
        record = ObservationImport.model_validate(value)
        if record.published_at and record.published_at > datetime.now(UTC) + timedelta(minutes=5):
            raise ValueError('FUTURE_PUBLICATION_DATE')
        created = db.scalar(insert(FashionObservation).values(source_id=source.id, **record.model_dump()).
                            on_conflict_do_nothing(constraint='uq_fashion_observation_source').
                            returning(FashionObservation.id))
        # psycopg / pooler-backed execution may report rowcount=-1. RETURNING counts
        # actual insertions and still distinguishes duplicate observations.
        inserted += int(created is not None)
    return inserted


def met_records(checkpoint, get=fetch_json):
    offset = int(checkpoint.get('offset', 0))
    if not 0 <= offset <= 1_000_000:
        raise ValueError('INVALID_CHECKPOINT')
    listing = get(f'https://{MET_HOST}/public/collection/v1.1/search?q=jacket&departmentId=8&limit=2&offset={offset}')
    ids = listing.get('objectIDs') or []
    if not isinstance(ids, list) or len(ids) > 2 or any(type(i) is not int or i <= 0 for i in ids):
        raise ValueError('INVALID_OBJECT_IDS')
    result = []
    known = {'jacket': 'jacket', 'dress': 'dress', 'coat': 'coat', 'shirt': 'shirt', 'skirt': 'skirt',
             'trousers': 'trousers', 'sweater': 'sweater', 'boots': 'boots', 'shoes': 'shoes'}
    for identifier in ids:
        document = get(f'https://{MET_HOST}/public/collection/v1/objects/{identifier}')
        category = known.get(str(document.get('objectName', '')).strip().lower())
        if category is None or document.get('objectID') != identifier:
            continue
        # Exactly observed catalogue types. No extrapolated colours, textiles or current popularity.
        slot = ('bottom' if category in ('trousers', 'skirt') else 'full_body' if category == 'dress'
                else 'footwear' if category in ('boots', 'shoes') else 'upper' if category in ('shirt', 'sweater') else 'outerwear')
        attributes = FashionAttributes(components=[{'slot': slot, 'category': category}])
        result.append(ObservationImport(external_id=str(identifier),
            content_hash=hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest(),
            source_url=f'https://www.metmuseum.org/art/collection/search/{identifier}',
            attributes=attributes, historical=True, fixture=False).model_dump(mode='json'))
    return result, {'offset': offset + len(ids) if ids else 0}


def crawl_source(source_id):
    if not settings.intelligence_enabled:
        return 'disabled'
    now = datetime.now(UTC)
    with sync_session() as db:
        controls = db.get(IntelligenceControl, 1)
        source = db.get(FashionSource, source_id, with_for_update=True)
        if not controls or not controls.flags.get('crawler') or source is None or not permitted(source):
            return 'disabled'
        if source.connector != 'met_open_access':
            return 'import_only'
        if source.next_fetch_at and source.next_fetch_at > now:
            return 'rate_limited'
        run = FashionCrawlRun(source_id=source.id)
        db.add(run); db.flush()
        run_id, checkpoint = run.id, dict(source.checkpoint)
        # A crashed process cannot hold an unbounded lease. Normal polling is one batch per day.
        source.next_fetch_at = now + timedelta(minutes=5)
        source.checkpoint = {**checkpoint, 'run_id': str(run_id)}
    try:
        records, checkpoint = met_records(checkpoint)
        with sync_session() as db:
            controls = db.get(IntelligenceControl, 1)
            source = db.get(FashionSource, source_id, with_for_update=True)
            run = db.get(FashionCrawlRun, run_id)
            if (not source or not controls or not controls.flags.get('crawler') or not permitted(source)
                    or source.checkpoint.get('run_id') != str(run_id)):
                if run:
                    run.status, run.finished_at = 'cancelled', datetime.now(UTC)
                return 'cancelled'
            run.records = import_observations(db, source, records) if records else 0
            run.status, run.finished_at = 'succeeded', datetime.now(UTC)
            source.checkpoint, source.failures, source.last_success_at = checkpoint, 0, run.finished_at
            source.next_fetch_at = run.finished_at + timedelta(hours=max(24, settings.fashion_source_interval_hours))
            return {'status': 'succeeded', 'records': run.records}
    except Exception as exc:
        with sync_session() as db:
            source = db.get(FashionSource, source_id, with_for_update=True)
            run = db.get(FashionCrawlRun, run_id)
            if run:
                run.status, run.error_code, run.finished_at = 'failed', type(exc).__name__, datetime.now(UTC)
            if source and source.checkpoint.get('run_id') == str(run_id):
                source.failures += 1
                source.next_fetch_at = datetime.now(UTC) + timedelta(minutes=min(1440, 5 * 2 ** min(source.failures, 8)))
        return {'status': 'failed', 'error': type(exc).__name__}
