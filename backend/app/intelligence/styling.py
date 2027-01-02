"""Explainable opt-in styling; preservation constraints are applied before scoring.

No learned compatibility model is claimed. The fallback enumerates typed supporting
garments and ranks basic colour/category rules; missing evidence is omitted, never
replaced by fabricated trend scores or confidence.
"""
import colorsys
import hashlib
import itertools
import json
import math

from sqlalchemy import select

from app.intelligence.fashion_models import FashionObservation, FashionSource
from app.intelligence.fashion_schema import Component, FashionAttributes
from app.intelligence.fashion_sources import permitted
from app.intelligence.trends import current_trends

VERSION = 'outfit-rules-v1'
WEIGHTS = {'compatibility': .25, 'color_harmony': .15, 'trend': .20,
           'historical_acceptance': .15, 'personal_preference': .10, 'fit': .10, 'season': .05}
RGB = {'black': (0, 0, 0), 'white': (1, 1, 1), 'cream': (1, .95, .85), 'grey': (.5, .5, .5),
       'navy': (.05, .1, .3), 'blue': (.1, .3, .8), 'brown': (.4, .2, .1), 'beige': (.8, .7, .55),
       'olive': (.4, .4, .15), 'green': (.1, .5, .2), 'red': (.8, .1, .1), 'pink': (.95, .6, .7),
       'purple': (.5, .1, .7), 'yellow': (.95, .85, .1), 'orange': (.95, .5, .1),
       'silver': (.7, .7, .7), 'gold': (.8, .65, .2)}
NEUTRALS = {'black', 'white', 'cream', 'grey', 'beige', 'navy', 'brown'}
SLOT_REGION = {'innerwear': 'upper', 'outerwear': 'upper', 'upper': 'upper', 'bottom': 'bottom',
               'footwear': 'feet', 'accessory': 'accessories', 'full_body': 'full_body'}


def color_name(value):
    value = str(value or '').lower().replace('_', ' ').replace('-', ' ')
    return next((name for name in RGB if name == value), None)


def harmony(one, two):
    if one not in RGB or two not in RGB:
        return None
    if one in NEUTRALS or two in NEUTRALS:
        return 1.0
    a, b = colorsys.rgb_to_hsv(*RGB[one])[0], colorsys.rgb_to_hsv(*RGB[two])[0]
    separation = min(abs(a - b), 1 - abs(a - b))
    return max(0, 1 - min(separation, abs(separation - 1 / 12), abs(separation - .5)) * 4)


def ranked_score(features, weights):
    if set(weights) != set(WEIGHTS) or any(not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in weights.values()):
        raise ValueError('Invalid ranking weights')
    available = {key: features[key] for key in weights if features.get(key) is not None and weights[key] > 0}
    if any(not math.isfinite(value) or not 0 <= value <= 1 for value in available.values()):
        raise ValueError('Invalid ranking feature')
    total = sum(weights[key] for key in available)
    if not total:
        raise ValueError('No measured or rule-based ranking features')
    breakdown = {key: {'value': value, 'weight': weights[key] / total} for key, value in available.items()}
    return sum(item['value'] * item['weight'] for item in breakdown.values()), breakdown


def fallback_components(profile):
    group = profile.get('category')
    anchor = profile.get('subcategory')
    if group == 'upper_body':
        slots = [('bottom', ('jeans', 'trousers', 'cargo_pants')),
                 ('footwear', ('sneakers', 'shoes', 'boots'))]
        if anchor in ('jacket', 'denim_jacket', 'puffer_jacket', 'bomber_jacket', 'blazer', 'coat', 'cardigan'):
            slots.insert(0, ('innerwear', ('t_shirt', 'shirt')))
    elif group == 'lower_body':
        slots = [('upper', ('t_shirt', 'shirt', 'sweater')), ('footwear', ('sneakers', 'shoes', 'boots'))]
    elif group == 'full_body':
        slots = [('footwear', ('shoes', 'sandals', 'boots'))]
    else:
        return []
    anchor_color = color_name(profile.get('primary_color'))
    colors = sorted(NEUTRALS, key=lambda c: (-(harmony(anchor_color, c) or 0), c))[:4]
    candidates = []
    if group == 'upper_body' and anchor in ('jacket', 'denim_jacket', 'coat', 'cardigan') and set(profile.get('aesthetic') or []) & {'workwear', 'vintage'}:
        candidates.append([
            Component(slot='innerwear', category='t_shirt', color='cream', fit='regular').model_dump(),
            Component(slot='bottom', category='jeans', color='blue', fit='relaxed').model_dump(),
            Component(slot='footwear', category='boots', color='brown', fit='regular').model_dump(),
        ])
    for variant, palette in itertools.product(range(3), range(len(colors))):
        candidates.append([Component(slot=slot, category=categories[variant % len(categories)],
            color=colors[(palette + index) % len(colors)], fit='regular').model_dump()
            for index, (slot, categories) in enumerate(slots)])
    return candidates


def supporting_component(profile, component):
    """A supporting layer must never replace or cover the uploaded product's region."""
    group, slot = profile.get('category'), component['slot']
    if group == 'upper_body':
        if slot in {'upper', 'outerwear', 'full_body'}:
            return False
        if slot == 'innerwear' and profile.get('subcategory') not in {
                'jacket', 'denim_jacket', 'leather_jacket', 'puffer_jacket', 'bomber_jacket', 'blazer', 'coat', 'cardigan'}:
            return False
    if group == 'lower_body' and slot in {'bottom', 'full_body'}:
        return False
    if group == 'full_body' and slot in {'upper', 'bottom', 'innerwear', 'outerwear', 'full_body'}:
        return False
    return not (group == 'footwear' and slot == 'footwear')


def compatibility_rules(profile, components, aesthetic=None):
    """Declared fashion heuristics; values are ranking preferences, never measured accuracy."""
    aesthetics = set(profile.get('aesthetic') or []) | ({aesthetic} if aesthetic else set())
    preferred = set()
    if aesthetics & {'vintage', 'workwear'}:
        preferred |= {'t_shirt', 'shirt', 'jeans', 'cargo_pants', 'boots'}
    if aesthetics & {'formal', 'business_casual', 'old_money', 'smart_casual'}:
        preferred |= {'shirt', 'sweater', 'trousers', 'skirt', 'shoes', 'boots'}
    if aesthetics & {'streetwear', 'athleisure', 'techwear'}:
        preferred |= {'t_shirt', 'hoodie', 'sweatshirt', 'jeans', 'cargo_pants', 'joggers', 'sneakers'}
    compatibility = sum(1.0 if not preferred or c['category'] in preferred else .5 for c in components) / len(components)
    if aesthetics & {'vintage', 'workwear'}:
        # A declared workwear palette preference, kept separate from colour fidelity of the anchor.
        palette = sum(c.get('color') in {'cream', 'blue', 'brown'} for c in components) / len(components)
        compatibility = .8 * compatibility + .2 * palette
    fit = None
    anchor_fit = profile.get('fit')
    if anchor_fit in {'slim', 'regular', 'relaxed', 'oversized'}:
        fits = [c['fit'] for c in components if c.get('fit') and c['slot'] != 'footwear']
        if fits:
            # Balance proportions; avoid adding a second oversized layer over the product.
            preferred_fits = {'regular', 'relaxed'} if anchor_fit in {'relaxed', 'oversized'} else {'regular', 'slim'}
            fit = sum(1.0 if f in preferred_fits else .5 for f in fits) / len(fits)
    season = None
    seasons = set(profile.get('seasonal_suitability') or [])
    if seasons & {'spring', 'summer', 'autumn', 'winter'}:
        values = [(.25 if c['category'] == 'sandals' and seasons == {'winter'} else
                   .6 if c['category'] == 'boots' and seasons == {'summer'} else 1.0) for c in components]
        season = sum(values) / len(values)
    return {'compatibility': compatibility, 'fit': fit, 'season': season}


def plan(profile, *, garment_id, enabled, visible_regions, editable_regions,
         observations=(), trends=(), requested_aesthetic=None, requested_color=None, preference_color=None, weights=None,
         historical_acceptance=None):
    base = {'version': VERSION, 'anchor_garment_id': str(garment_id), 'anchor_profile': profile,
            'applicable_regions': sorted(visible_regions), 'editable_regions': sorted(editable_regions),
            'confidence': None, 'selected': None, 'candidates': [], 'evidence_ids': []}
    if not enabled:
        return {**base, 'status': 'disabled', 'strategy': 'preserve_existing_clothing'}
    available_regions = set(visible_regions) & set(editable_regions)
    if not available_regions:
        return {**base, 'status': 'preservation_required', 'strategy': 'preserve_existing_clothing'}
    candidates = []
    for record in observations:
        attributes = FashionAttributes.model_validate(record['attributes'])
        if not any(c.category == profile.get('subcategory') for c in attributes.components):
            continue
        if requested_aesthetic and requested_aesthetic not in attributes.aesthetic:
            continue
        components = [c.model_dump() for c in attributes.components if c.category != profile.get('subcategory')]
        candidates.append((components, [record['id']], attributes.aesthetic, 'authorized_observation'))
    candidates.extend((components, [], [], 'compatibility_rules') for components in fallback_components(profile))
    anchor_color = color_name(profile.get('primary_color'))
    trend_by_key = {t['key']: t for t in trends if t.get('score') is not None and t.get('status') != 'insufficient_evidence'}
    seen = set()
    for components, evidence, aesthetics, strategy in candidates:
        # Crop/locks constrain candidates before scoring. Hidden footwear is removed, never requested.
        components = [c for c in components if SLOT_REGION[c['slot']] in available_regions and supporting_component(profile, c)]
        if requested_color:
            components = [{**c, 'color': requested_color} for c in components]
        if not components:
            continue
        encoded = json.dumps(components, sort_keys=True)
        candidate_id = hashlib.sha256(encoded.encode()).hexdigest()[:20]
        if encoded in seen:
            continue
        seen.add(encoded)
        colors = [harmony(anchor_color, c.get('color')) for c in components]
        known = [c for c in colors if c is not None]
        relevant = [trend_by_key[f'category:{c["category"]}'] for c in components
                    if f'category:{c["category"]}' in trend_by_key]
        trend_score = sum(t['score'] for t in relevant) / len(relevant) if relevant else None
        features = {**compatibility_rules(profile, components, requested_aesthetic),
                    'color_harmony': sum(known) / len(known) if known else None,
                    'trend': trend_score, 'historical_acceptance': (historical_acceptance or {}).get(candidate_id),
                    'personal_preference': (float(any(c.get('color') == preference_color for c in components))
                                            if preference_color and not requested_color else None)}
        configured = weights or WEIGHTS
        # Optional popularity evidence adds a bounded bonus; missing evidence is not a poor fit label.
        score, breakdown = ranked_score({**features, 'trend': None}, configured)
        if trend_score is not None:
            breakdown['trend_evidence_bonus'] = {'value': trend_score, 'weight': configured['trend']}
            score += trend_score * configured['trend']
        base['candidates'].append({'id': candidate_id,
            'components': components, 'aesthetic': aesthetics, 'strategy': strategy, 'score': score,
            'score_kind': 'explainable_rules_not_probability', 'score_breakdown': breakdown,
            'trend_score': trend_score, 'confidence': None,
            'evidence_ids': sorted(set(evidence + [i for t in relevant for i in t.get('evidence_ids', [])]))})
    base['candidates'].sort(key=lambda c: (-c['score'], c['id']))
    base['candidates'] = base['candidates'][:20]
    base['selected'] = base['candidates'][0] if base['candidates'] else None
    base['evidence_ids'] = base['selected']['evidence_ids'] if base['selected'] else []
    return {**base, 'status': 'planned' if base['selected'] else 'insufficient_information',
            'strategy': base['selected']['strategy'] if base['selected'] else 'preserve_existing_clothing'}


def retrieve_observations(db, subcategory):
    rows = db.execute(select(FashionObservation, FashionSource).join(FashionSource).where(
        FashionSource.enabled.is_(True), FashionObservation.fixture.is_(False),
        FashionObservation.attributes['components'].contains([{'category': subcategory}]))
        .order_by(FashionObservation.collected_at.desc()).limit(100)).all()
    seen, result = set(), []
    for observation, source in rows:
        product = observation.attributes.get('canonical_product_id')
        identity = 'product:' + product if product else 'document:' + observation.content_hash
        if permitted(source) and identity not in seen:
            seen.add(identity)
            result.append({'id': str(observation.id), 'attributes': observation.attributes})
    return result


def prompt_lines(outfit):
    if outfit.get('status') != 'planned' or not outfit.get('selected'):
        return ''
    # Only schema-validated vocabulary enters prompts; no crawled text or free-form attributes.
    components = [Component.model_validate(c) for c in outfit['selected']['components']]
    lines = ['AUTHORIZED SUPPORTING OUTFIT (anchor garment and all reference constraints remain highest priority):']
    for c in components:
        lines.append(f'{c.slot}: {c.color or "neutral"} {c.fit or "regular"} {c.category}.')
    lines.append('Do not replace, recolor, crop or cover the uploaded product; preserve original branding and construction.')
    return '\n'.join(lines)


def build_for_shoot(db, shoot, garment):
    from app.core.config import settings
    from app.intelligence.garment import profile
    from app.intelligence.models import IntelligenceControl
    if not settings.intelligence_enabled or not (shoot.params or {}).get('auto_styling'):
        return None
    controls = db.get(IntelligenceControl, 1)
    enabled = bool(controls and controls.flags.get('auto_styling'))
    unreferenced = (shoot.params.get('style_id') == 'none' and not shoot.params.get('reference_locked')
                    and not shoot.params.get('generation_mode') and shoot.preset_snapshot.get('slug') == 'studio-white')
    garment_profile = profile((garment.Apparel_json or {}).get('analysis', {}), garment.input_quality)
    observations = retrieve_observations(db, garment_profile.get('subcategory')) if enabled and unreferenced and controls.flags.get('fashion_rag') else []
    trends = current_trends(db) if enabled and controls.flags.get('fashion_rag') and controls.flags.get('trend_analysis') else []
    preference_color, historical = None, {}
    if enabled and controls.flags.get('personalization'):
        from app.intelligence.preferences import preference_profile
        preferences = preference_profile(db, shoot.workspace_id)
        if preferences['enabled']:
            manual = preferences['explicit'].get('colors') or []
            learned = preferences['learned_colors']
            preference_color = manual[0] if manual else learned[0]['color'] if learned else None
            historical = acceptance_history(db, shoot.workspace_id)
    return plan(garment_profile, garment_id=garment.id, enabled=enabled,
        visible_regions={'upper', 'bottom', 'feet'}, editable_regions={'upper', 'bottom', 'feet'} if unreferenced else set(),
        observations=observations, trends=trends, requested_color=shoot.params.get('styling_color'),
        preference_color=preference_color, weights=controls.weights or None if controls else None,
        historical_acceptance=historical)


def acceptance_history(db, workspace_id):
    """At least three distinct, explicit, consent-eligible ratings of a supporting outfit."""
    from collections import defaultdict
    from app.db.models import GenerationFeedback
    from app.intelligence.learning_models import CustomerStylePreference
    from app.learning.runtime import context
    record = db.get(CustomerStylePreference, workspace_id)
    allowed = context(db, workspace_id) if record and record.enabled else None
    if not allowed:
        return {}
    rows = db.scalars(select(GenerationFeedback).where(
        GenerationFeedback.workspace_id == workspace_id, GenerationFeedback.source == 'explicit',
        GenerationFeedback.updated_at >= max(record.reset_at, allowed[1].ml_consent_at),
        GenerationFeedback.deleted_at.is_(None), GenerationFeedback.label.is_not(None))
        .order_by(GenerationFeedback.updated_at.desc()).limit(2000)).all()
    values, seen = defaultdict(list), set()
    for row in rows:
        key = (row.output_id, row.image_version)
        if key in seen:
            continue
        seen.add(key)
        raw = ((row.generation_config or {}).get('supporting_outfit') or {}).get('components', [])
        try:
            components = [Component.model_validate(c).model_dump() for c in raw]
        except ValueError:
            continue
        if components:
            identity = hashlib.sha256(json.dumps(components, sort_keys=True).encode()).hexdigest()[:20]
            values[identity].append(int(row.label))
    return {key: sum(labels) / len(labels) for key, labels in values.items() if len(labels) >= 3}
