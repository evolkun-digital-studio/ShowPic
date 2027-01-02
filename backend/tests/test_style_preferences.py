import uuid

import pytest

from app.core.config import settings
from app.db.session import sync_session
from app.intelligence.preferences import preference_profile
from app.learning import runtime
from tests.test_learning_runtime import add_pair, learning_switch, workspace

pytestmark = pytest.mark.asyncio(loop_scope='session')


async def test_preferences_require_consent_are_isolated_resettable_and_used(client, monkeypatch):
    from app.db.models import Workspace
    from app.intelligence.learning_models import CustomerStylePreference
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    owner, wid = await workspace(client, consent=False)
    other, other_id = await workspace(client)
    url = '/v1/workspace/style-preferences'
    assert (await client.get(url, headers=owner)).json()['status'] == 'cold_start'
    body = {'enabled': True, 'expected_revision': 1, 'colors': ['cream']}
    assert (await client.patch(url, headers=owner, json=body)).status_code == 409
    assert (await client.patch('/v1/workspace/ml-consent', headers=owner, json={'ml_consent': True})).status_code == 200
    result = await client.patch(url, headers=owner, json=body)
    assert result.status_code == 200, result.text
    assert (await client.get(url, headers=other)).json()['explicit'] == {}
    assert (await client.patch(url, headers=owner, json=body)).status_code == 409
    with sync_session() as db:
        for _ in range(5):
            shoot, pair = add_pair(db, wid)
            pair[0].generation_meta = {'outfit_plan': {'version': 'test', 'selected': {
                'components': [{'slot': 'bottom', 'category': 'trousers', 'color': 'blue', 'fit': 'regular'}]}}}
            runtime.record(db, shoot, pair[0], ['like'])
        profile = preference_profile(db, wid)
        assert profile['learned_colors'] == [{'color': 'blue', 'positive': 5, 'negative': 0}]
        assert preference_profile(db, other_id)['learned_colors'] == []
    assert (await client.delete(url, headers=owner)).json() == {'deleted': True}
    reset = (await client.get(url, headers=owner)).json()
    assert not reset['enabled'] and reset['explicit'] == {} and reset['learned_colors'] == []
    assert (await client.patch(url, headers=owner, json={**body, 'expected_revision': reset['revision']})).status_code == 200
    assert (await client.get(url, headers=owner)).json()['learned_colors'] == []


async def test_explicit_shoot_instruction_overrides_historical_color():
    from app.intelligence.styling import plan
    result = plan({'category': 'upper_body', 'subcategory': 'shirt'}, garment_id='anchor', enabled=True,
        visible_regions={'bottom'}, editable_regions={'bottom'}, requested_color='black', preference_color='blue')
    assert all(c['color'] == 'black' for c in result['selected']['components'])
    assert 'personal_preference' not in result['selected']['score_breakdown']


async def test_outfit_acceptance_uses_real_distinct_ratings_and_respects_reset_and_off(client, monkeypatch):
    import hashlib
    import json
    from datetime import UTC, datetime
    from app.db.models import LearningSettings
    from app.intelligence.learning_models import CustomerStylePreference
    from app.intelligence.styling import acceptance_history
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    owner, wid = await workspace(client)
    url = '/v1/workspace/style-preferences'
    assert (await client.patch(url, headers=owner, json={
        'enabled': True, 'expected_revision': 1, 'colors': []})).status_code == 200
    components = [{'slot': 'bottom', 'category': 'jeans', 'color': 'blue', 'fit': 'relaxed'}]
    identity = hashlib.sha256(json.dumps(components, sort_keys=True).encode()).hexdigest()[:20]
    with sync_session() as db:
        for index in range(3):
            shoot, pair = add_pair(db, wid)
            pair[0].generation_meta = {'outfit_plan': {'version': 'fixture', 'selected': {'components': components}}}
            runtime.record(db, shoot, pair[0], ['like' if index < 2 else 'dislike'])
            if index < 2:
                assert acceptance_history(db, wid) == {}
        assert acceptance_history(db, wid)[identity] == pytest.approx(2 / 3)
        switch = db.get(LearningSettings, 1)
        switch.enabled = False
        db.flush()
        assert acceptance_history(db, wid) == {}
        switch.enabled = True
        db.get(CustomerStylePreference, wid).reset_at = datetime.now(UTC)
        db.flush()
        assert acceptance_history(db, wid) == {}
