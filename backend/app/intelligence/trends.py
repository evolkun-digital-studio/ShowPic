"""Conservative descriptive trend statistics. These are neither population estimates nor ML confidence."""
import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from app.core.config import settings
from app.db.session import sync_session
from app.intelligence.fashion_models import FashionObservation, FashionSource, FashionTrend
from app.intelligence.fashion_schema import FashionAttributes
from app.intelligence.fashion_sources import permitted
from app.intelligence.models import IntelligenceControl

WINDOWS = (7, 30, 90, 180)


def keys(attributes):
    a = FashionAttributes.model_validate(attributes)
    result = {f'category:{c.category}' for c in a.components}
    result |= {f'color:{c.color}' for c in a.components if c.color}
    result |= {f'fit:{c.fit}' for c in a.components if c.fit}
    result |= {f'aesthetic:{style}' for style in a.aesthetic}
    colors = sorted({c.color for c in a.components if c.color})
    if len(colors) > 1:
        result.add('palette:' + '+'.join(colors))
    if len(a.components) > 1:
        result.add('outfit:' + '+'.join(sorted(c.category for c in a.components)))
    if a.region:
        result.add('region:' + a.region)
    result |= {f'season:{season}' for season in a.season}
    return sorted(result)


def wilson_interval(count, total):
    if not total:
        return None
    z, share = 1.96, count / total
    denominator = 1 + z * z / total
    center = (share + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total * total)) / denominator
    return [max(0, center - margin), min(1, center + margin)]


def calculate(observations, *, now=None, window_days=30):
    if window_days not in WINDOWS:
        raise ValueError('Unsupported trend window')
    now = now or datetime.now(UTC)
    cutoff, baseline = now - timedelta(days=window_days), now - timedelta(days=2 * window_days)
    # Deduplicate syndicated documents before any frequency or independent-source calculation.
    documents = {}
    for observation in observations:
        published = observation.get('published_at')
        if (observation.get('fixture') or observation.get('historical') or not published
                or published > now or published < baseline):
            continue
        product = observation['attributes'].get('canonical_product_id')
        digest = 'product:' + product if product else 'document:' + observation['content_hash']
        previous = documents.get(digest)
        if previous is None or (published, observation['id']) < (previous['published_at'], previous['id']):
            documents[digest] = observation
    current, previous = defaultdict(list), defaultdict(list)
    current_total = previous_total = 0
    for document in documents.values():
        recent = document['published_at'] >= cutoff
        current_total += int(recent)
        previous_total += int(not recent)
        for key in keys(document['attributes']):
            (current if recent else previous)[key].append(document)
    result = []
    for key in sorted(current.keys() | previous.keys()):
        current_docs, previous_docs = current[key], previous[key]
        source_ids = sorted({d['source_id'] for d in current_docs})
        independent = {d['independence_group'] for d in current_docs if d.get('independence_group')}
        count, old = len(current_docs), len(previous_docs)
        share = count / current_total if current_total else 0
        old_share = old / previous_total if previous_total else None
        growth = (share / old_share - 1) if old_share else None
        sufficient = count >= 5 and len(independent) >= 2
        state = ('insufficient_evidence' if not sufficient else
                 'emerging' if old == 0 else
                 'declining' if growth is not None and growth < -0.3 else
                 'trending' if growth is not None and growth > 0.5 else 'established')
        decayed = sum(math.exp(-math.log(2) * (now - d['published_at']).total_seconds() /
                               (window_days * 86400 / 2)) for d in current_docs)
        # Descriptive ranking weight, explicitly not a probability or quality/confidence measurement.
        score = decayed / max(1, current_total) * min(1, len(independent) / 3) if sufficient else None
        result.append({'key': key, 'window_days': window_days, 'status': state, 'observations': count,
            'previous_observations': old, 'source_count': len(source_ids), 'independent_source_count': len(independent),
            'source_ids': source_ids, 'evidence_ids': sorted(d['id'] for d in current_docs),
            'sample_share': share, 'sample_share_interval_95': wilson_interval(count, current_total),
            'growth': growth, 'score': score, 'confidence': None,
            'last_observed_at': max((d['published_at'] for d in current_docs), default=None),
            'valid_until': now + timedelta(days=1), 'source_reliability': None,
            'method': 'deduplicated-source-sample-v1'})
    return result


def recalculate():
    if not settings.intelligence_enabled:
        return 'disabled'
    now = datetime.now(UTC)
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1, with_for_update=True)
        if not control or not control.flags.get('trend_analysis'):
            return 'disabled'
        # Bounded work; high volume installations must paginate/aggregate before lifting this cap.
        rows = db.execute(select(FashionObservation, FashionSource).join(FashionSource).where(
            FashionObservation.published_at >= now - timedelta(days=360),
            FashionObservation.fixture.is_(False), FashionObservation.historical.is_(False),
            FashionSource.enabled.is_(True)).order_by(FashionObservation.published_at.desc()).limit(10001)).all()
        if len(rows) > 10000:
            return {'status': 'capacity_limit', 'reason': 'Trend calculation requires partitioned aggregation above 10000 observations.'}
        observations = [{'id': str(o.id), 'source_id': str(s.id), 'content_hash': o.content_hash,
            'published_at': o.published_at, 'attributes': o.attributes, 'historical': o.historical,
            'fixture': o.fixture, 'independence_group': s.permissions.get('independence_group')}
            for o, s in rows if permitted(s)]
        db.execute(delete(FashionTrend))
        count = 0
        for window in WINDOWS:
            for item in calculate(observations, now=now, window_days=window):
                valid = item.pop('valid_until')
                if item['last_observed_at']:
                    item['last_observed_at'] = item['last_observed_at'].isoformat()
                db.add(FashionTrend(key=item['key'], window_days=window, evidence=item,
                                   calculated_at=now, valid_until=valid))
                count += 1
        return {'status': 'succeeded', 'trends': count, 'observations': len(observations)}


def current_trends(db, *, limit=20):
    now = datetime.now(UTC)
    rows = db.scalars(select(FashionTrend).where(FashionTrend.valid_until > now,
        FashionTrend.window_days == 30).order_by(FashionTrend.key).limit(200)).all()
    sources = {str(s.id) for s in db.scalars(select(FashionSource).where(FashionSource.enabled.is_(True))) if permitted(s)}
    # A disabled/withdrawn source invalidates a cached statistic immediately.
    return [r.evidence for r in rows if set(r.evidence.get('source_ids', ())) <= sources
            and r.evidence.get('status') != 'insufficient_evidence'][:min(50, limit)]
