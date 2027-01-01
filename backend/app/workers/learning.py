"""Learning jobs. None of them calls an image provider, changes an image or touches credits."""

import uuid

from app.ai.providers.base import ProviderError
from app.learning import interpret, outcomes
from app.learning.runtime import tick
from app.workers.celery_app import app

MAX_RETRIES = 2


@app.task(name="maintenance.learning")
def learn():
    return tick()


@app.task(name="learning.interpret_feedback", bind=True, max_retries=MAX_RETRIES)
def interpret_feedback(self, feedback_id: str):
    """Read a saved comment. After the last retry the keyword rules decide, so it never stays pending."""
    try:
        return interpret.process(uuid.UUID(feedback_id), final=self.request.retries >= MAX_RETRIES)
    except ProviderError as exc:
        raise self.retry(exc=exc, countdown=2**self.request.retries * 5) from exc


@app.task(name="learning.judge_correction", bind=True, max_retries=MAX_RETRIES)
def judge_correction(self, outcome_id: str):
    try:
        return outcomes.judge(uuid.UUID(outcome_id), final=self.request.retries >= MAX_RETRIES)
    except ProviderError as exc:
        raise self.retry(exc=exc, countdown=2**self.request.retries * 20) from exc
