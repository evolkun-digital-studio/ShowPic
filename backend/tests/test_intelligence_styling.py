import uuid

import pytest

from app.intelligence.styling import WEIGHTS, plan, prompt_lines, ranked_score

PROFILE = {'category': 'upper_body', 'subcategory': 'jacket', 'primary_color': 'brown',
           'sleeve_length': 'full', 'logo_present': True}


def test_off_and_reference_locks_preserve_supporting_clothes():
    for enabled, editable in ((False, {'upper', 'bottom', 'feet'}), (True, set())):
        result = plan(PROFILE, garment_id='anchor', enabled=enabled,
                      visible_regions={'upper', 'bottom', 'feet'}, editable_regions=editable)
        assert result['selected'] is None and prompt_lines(result) == ''
        assert result['anchor_profile'] == PROFILE
        assert result['strategy'] == 'preserve_existing_clothing'


def test_half_body_never_requests_footwear_or_changes_anchor():
    result = plan(PROFILE, garment_id='anchor', enabled=True,
                  visible_regions={'upper', 'bottom'}, editable_regions={'bottom', 'feet'})
    assert result['status'] == 'planned'
    assert all(c['slot'] == 'bottom' for c in result['selected']['components'])
    assert result['anchor_profile'] == PROFILE
    assert 'footwear:' not in prompt_lines(result)
    assert result['confidence'] is None and result['selected']['trend_score'] is None


def test_missing_evidence_weights_are_omitted_and_customer_color_overrides():
    score, breakdown = ranked_score({'compatibility': 1, 'color_harmony': .5, 'trend': None}, WEIGHTS)
    assert 'trend' not in breakdown
    assert sum(x['weight'] for x in breakdown.values()) == pytest.approx(1)
    result = plan(PROFILE, garment_id='anchor', enabled=True, visible_regions={'bottom'},
                  editable_regions={'bottom'}, requested_color='black')
    assert all(c['color'] == 'black' for c in result['selected']['components'])


def test_current_trend_evidence_affects_ranking_without_becoming_instructions():
    result = plan(PROFILE, garment_id='anchor', enabled=True, visible_regions={'bottom'},
        editable_regions={'bottom'}, trends=[{'key': 'category:jeans', 'score': .9, 'status': 'trending',
                                            'evidence_ids': ['observation-123']}])
    assert any(c['trend_score'] == .9 and 'observation-123' in c['evidence_ids'] for c in result['candidates'])
    assert result['selected']['components'][0]['category'] == 'jeans'
    assert all('observation-123' not in prompt_lines({**result, 'selected': c}) for c in result['candidates'])


def test_supporting_layers_cannot_cover_or_replace_the_uploaded_product():
    result = plan({'category': 'upper_body', 'subcategory': 'shirt', 'primary_color': 'white'},
        garment_id='anchor', enabled=True, visible_regions={'upper', 'bottom', 'feet'},
        editable_regions={'upper', 'bottom', 'feet'}, observations=[{'id': 'approved-facts', 'attributes': {
            'components': [{'slot': 'upper', 'category': 'shirt'}, {'slot': 'outerwear', 'category': 'jacket'},
                           {'slot': 'innerwear', 'category': 't_shirt'}, {'slot': 'bottom', 'category': 'jeans'}]}}])
    assert result['selected']
    assert all(c['slot'] not in {'upper', 'outerwear', 'innerwear', 'full_body'}
               for candidate in result['candidates'] for c in candidate['components'])


def test_workwear_rules_include_fit_season_and_leave_missing_evidence_unknown():
    from app.intelligence.styling import compatibility_rules, fallback_components
    profile = {**PROFILE, 'aesthetic': ['vintage', 'workwear'], 'fit': 'relaxed',
               'seasonal_suitability': ['autumn']}
    candidates = fallback_components(profile)
    assert any([c['category'] for c in candidate] == ['t_shirt', 'jeans', 'boots'] and
               [c['color'] for c in candidate] == ['cream', 'blue', 'brown'] for candidate in candidates)
    rules = compatibility_rules(profile, candidates[0])
    assert rules == {'compatibility': 1.0, 'fit': 1.0, 'season': 1.0}
    assert compatibility_rules(PROFILE, candidates[0])['fit'] is None
    sandals = [{'slot': 'footwear', 'category': 'sandals', 'color': 'brown', 'fit': 'regular'}]
    assert compatibility_rules({**profile, 'seasonal_suitability': ['winter']}, sandals)['season'] == .25
    result = plan(profile, garment_id='anchor', enabled=True,
                  visible_regions={'upper', 'bottom'}, editable_regions={'upper', 'bottom'})
    assert all(c['slot'] != 'footwear' for candidate in result['candidates'] for c in candidate['components'])
    assert 'historical_acceptance' not in result['selected']['score_breakdown']


@pytest.mark.asyncio(loop_scope='session')
async def test_opt_in_styling_is_connected_to_existing_generation_and_records_plan(client, monkeypatch):
    from app.ai import imaging
    from app.core.config import settings
    from app.db.models import Output
    from app.db.session import sync_session
    from app.intelligence.models import IntelligenceControl
    from tests.conftest import signup
    from tests.test_flow import ready_Apparel
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    monkeypatch.setattr(settings, 'qa_retry_threshold', 0)
    monkeypatch.setattr(imaging, 'output_Apparel_mask', lambda img, category: (imaging.Apparel_mask(img), 'fixture'))
    with sync_session() as db:
        row = db.get(IntelligenceControl, 1)
        row.flags = {**row.flags, 'auto_styling': True, 'fashion_rag': False}
    owner = await signup(client, f'styling-{uuid.uuid4().hex}@example.com')
    garment = await ready_Apparel(client, owner)
    preset = next(p for p in (await client.get('/v1/presets', headers=owner)).json() if p['slug'] == 'studio-white')
    body = {'Apparel_id': garment['id'], 'preset_id': preset['id'], 'num_images': 1, 'style_id': 'none', 'auto_styling': True}
    created = await client.post('/v1/shoots', headers={**owner, 'Idempotency-Key': uuid.uuid4().hex}, json=body)
    assert created.status_code == 201, created.text
    result = created.json()
    with sync_session() as db:
        from sqlalchemy import select
        output = db.scalar(select(Output).where(Output.shoot_id == uuid.UUID(result['id'])))
        assert output.generation_meta['outfit_plan']['status'] == 'planned'
        assert output.generation_meta['outfit_plan']['anchor_garment_id'] == garment['id']
        assert 'AUTHORIZED SUPPORTING OUTFIT' in output.prompt
        assert output.generation_meta['prompt_version'].endswith('+outfit-rules-v1')
    credits = (await client.get('/v1/credits', headers=owner)).json()['balance']
    refused = await client.post('/v1/shoots', headers={**owner, 'Idempotency-Key': uuid.uuid4().hex},
        json={**body, 'reference_locked': True, 'style_id': 'garage'})
    assert refused.status_code == 409
    assert (await client.get('/v1/credits', headers=owner)).json()['balance'] == credits
