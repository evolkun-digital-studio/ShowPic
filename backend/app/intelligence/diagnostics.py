"""Measured failure codes and bounded analytics; UNKNOWN never becomes PASS or a verified defect."""
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlalchemy import select

from app.intelligence.models import GenerationLearningEvent

FAILURES = {
    'garment_bound': 'UNAUTHORIZED_EDIT', 'library_photo_bound': 'REFERENCE_DRIFT',
    'framing_preserved': 'REFERENCE_DRIFT', 'protected_pixels_unchanged': 'UNAUTHORIZED_EDIT',
    'identity_pose_unchanged': 'REFERENCE_DRIFT', 'pose_unchanged': 'REFERENCE_DRIFT',
    'identity_matches_selected_model': 'FACE_DISTORTION', 'garment_colour': 'GARMENT_COLOR_MISMATCH',
    'garment_texture': 'GARMENT_TEXTURE_LOSS', 'logo_text_match': 'LOGO_TEXT_MISMATCH',
    'logo_position': 'LOGO_POSITION_ERROR', 'logo_sharpness': 'LOGO_BLUR', 'sleeve_length': 'INCORRECT_SLEEVE_LENGTH',
    'garment_category': 'GARMENT_CATEGORY_MISMATCH', 'pocket_count': 'MISSING_POCKETS',
    'button_count': 'MISSING_BUTTONS', 'garment_edges': 'GARMENT_EDGE_CUTTING',
    'hand_anatomy': 'HAND_DISTORTION', 'exposure': 'UNNATURAL_LIGHTING',
    'shadow_consistency': 'INCORRECT_SHADOWS', 'outfit_compatibility': 'OUTFIT_INCOMPATIBILITY',
    'resolution': 'LOW_RESOLUTION', 'logo_on_skin': 'LOGO_ON_SKIN', 'garment_fit': 'INCORRECT_FIT',
}


def measured_failures(report):
    result = []
    for check in (report or {}).get('checks', []):
        if check.get('verdict') != 'FAIL' or check.get('name') not in FAILURES:
            continue
        result.append({'code': FAILURES[check['name']], 'check': check['name'], 'metric': check.get('metric'),
                       'calibrated': check.get('calibrated', False), 'producer': check.get('producer'),
                       'affected_region': None, 'probable_cause': None})
    return result


def summary(db):
    rows = db.scalars(select(GenerationLearningEvent).where(
        GenerationLearningEvent.created_at >= datetime.now(UTC) - timedelta(days=30),
        GenerationLearningEvent.event_type.in_(('generation_completed', 'generation_failed')))
        .order_by(GenerationLearningEvent.created_at.desc()).limit(5000)).all()
    timings, codes, checks, versions = [], Counter(), defaultdict(Counter), Counter()
    for event in rows:
        payload = event.payload or {}
        value = (payload.get('timings') or {}).get('total_ms')
        if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
            timings.append(value)
        versions[payload.get('prompt_version') or 'unknown'] += 1
        report = payload.get('quality_report') or {}
        for check in report.get('checks', []):
            checks[check.get('name', 'unknown')][check.get('verdict', 'UNKNOWN')] += 1
        codes.update(f['code'] for f in measured_failures(report))
        if event.event_type == 'generation_failed':
            codes[payload.get('failure_code') or 'GENERATION_FAILED'] += 1
    return {'window_days': 30, 'sample_limit': 5000, 'sample_events': len(rows), 'timing_samples': len(timings),
            'generation_total_ms_p50': float(np.percentile(timings, 50)) if timings else None,
            'generation_total_ms_p95': float(np.percentile(timings, 95)) if timings else None,
            'failures': dict(codes), 'quality_verdicts': {key: dict(value) for key, value in checks.items()},
            'prompt_versions': dict(versions), 'real_world_quality_improvement': None}
