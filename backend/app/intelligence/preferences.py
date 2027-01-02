"""Explicit workspace preferences and bounded consent-aware evidence, never sensitive traits."""
from collections import Counter
from sqlalchemy import select

from app.db.models import GenerationFeedback
from app.intelligence.learning_models import CustomerStylePreference
from app.learning.runtime import context


def preference_profile(db, workspace_id):
    record = db.get(CustomerStylePreference, workspace_id)
    base = {'available': True, 'enabled': bool(record and record.enabled), 'revision': record.revision if record else 1,
            'explicit': record.preferences if record else {}, 'learned_colors': [], 'evidence_count': 0,
            'confidence': None, 'status': 'cold_start'}
    allowed = context(db, workspace_id) if record and record.enabled else None
    if not allowed:
        return base
    rows = db.scalars(select(GenerationFeedback).where(
        GenerationFeedback.workspace_id == workspace_id, GenerationFeedback.source == 'explicit',
        GenerationFeedback.updated_at >= max(record.reset_at, allowed[1].ml_consent_at),
        GenerationFeedback.deleted_at.is_(None), GenerationFeedback.label.is_not(None))
        .order_by(GenerationFeedback.updated_at.desc()).limit(2000)).all()
    positive, negative, seen = Counter(), Counter(), set()
    for feedback in rows:
        key = (feedback.output_id, feedback.image_version)
        if key in seen:
            continue
        seen.add(key)
        outfit = (feedback.generation_config or {}).get('supporting_outfit') or {}
        colors = {c.get('color') for c in outfit.get('components', []) if isinstance(c, dict) and c.get('color')}
        (positive if feedback.label else negative).update(colors)
    from app.intelligence.fashion_schema import COLORS
    learned = [{'color': color, 'positive': positive[color], 'negative': negative[color]}
               for color in COLORS if positive[color] >= 5 and positive[color] - negative[color] >= 3]
    learned.sort(key=lambda x: (-(x['positive'] - x['negative']), x['color']))
    return {**base, 'learned_colors': learned, 'evidence_count': len(seen),
            'status': 'evidence_available' if learned else 'insufficient_evidence'}
