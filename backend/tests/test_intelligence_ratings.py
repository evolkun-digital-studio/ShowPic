import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.db.models import GenerationFeedback
from app.db.session import sync_session
from app.intelligence.learning_models import FeedbackRating
from tests.test_learning_runtime import add_pair, learning_switch, workspace

pytestmark = pytest.mark.asyncio(loop_scope='session')


async def test_ratings_are_versioned_owned_idempotent_and_preferred_is_unique(client, monkeypatch):
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    owner, wid = await workspace(client)
    other, _ = await workspace(client)
    with sync_session() as db:
        shoot, pair = add_pair(db, wid)
    paths = [f'/v1/shoots/{shoot.id}/outputs/{out.id}/feedback' for out in pair]
    def rating(stars=None, **extra):
        return {'expected_redo_count': 0, **({'stars': stars} if stars is not None else {}), **extra}
    assert (await client.post(paths[0] + '/rating', headers=other, json=rating(5))).status_code == 404
    neutral = await client.post(paths[0] + '/rating', headers=owner, json=rating(3))
    assert neutral.status_code == 200, neutral.text
    assert neutral.json()['stars'] == 3 and neutral.json()['signals'] == []
    with sync_session() as db:
        row = db.scalar(select(GenerationFeedback).where(GenerationFeedback.output_id == pair[0].id))
        assert row.label is None
    positive = await client.post(paths[0] + '/rating', headers=owner, json=rating(5))
    assert positive.json()['signals'] == ['like']
    with sync_session() as db:
        row = db.scalar(select(GenerationFeedback).where(GenerationFeedback.output_id == pair[0].id))
        revision = row.revision
    assert (await client.post(paths[0] + '/rating', headers=owner, json=rating(5))).status_code == 200
    with sync_session() as db:
        assert db.get(GenerationFeedback, row.id).revision == revision
    for path in paths:
        response = await client.post(path + '/rating', headers=owner, json=rating(preferred=True))
        assert response.status_code == 200, response.text
    with sync_session() as db:
        assert db.scalar(select(func.count()).select_from(FeedbackRating).where(
            FeedbackRating.shoot_id == shoot.id, FeedbackRating.preferred.is_(True))) == 1
    assert (await client.get(paths[0], headers=owner)).json()['preferred'] is False
    assert (await client.get(paths[1], headers=owner)).json()['preferred'] is True
    assert (await client.post(paths[1] + '/rating', headers=owner, json=rating(1))).status_code == 422
    assert (await client.post(paths[0] + '/rating', headers=owner,
        json={**rating(5), 'expected_redo_count': 1})).status_code == 409
    assert (await client.delete(paths[1], headers=owner)).status_code == 200
    with sync_session() as db:
        assert db.scalar(select(FeedbackRating).where(FeedbackRating.output_id == pair[1].id)) is None
