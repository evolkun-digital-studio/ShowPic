"""Queries over the tagged model library, shared by the API (async) and the worker (sync)."""

from sqlalchemy import select

from app.ai.providers.base import PermanentProviderError
from app.db.models import ModelReference, Output, Scenario, ScenarioReference

from .library import RANDOM, choose_reference


def references_query(gender: str, scenario_slug: str):
    """Every reference of this gender linked to this scenario (random = all of the gender)."""
    q = select(ModelReference).where(ModelReference.gender == gender)
    if scenario_slug != RANDOM:
        q = (
            q.join(ScenarioReference, ScenarioReference.reference_id == ModelReference.id)
            .join(Scenario, Scenario.id == ScenarioReference.scenario_id)
            .where(Scenario.slug == scenario_slug)
        )
    return q


def pick_for_output(db, shoot, output, p):
    """Worker side: choose the library reference for one output.

    Avoids, in order, references this output already used (redo) and ones its sibling images use, as long as
    another reference fits the same filters."""
    candidates = db.scalars(references_query(p.gender, p.scenario_slug)).all()
    tried = set((output.generation_meta or {}).get("references_tried", []))
    siblings = {
        (o.generation_meta or {}).get("model_reference", {}).get("id")
        for o in db.scalars(select(Output).where(Output.shoot_id == shoot.id, Output.id != output.id)).all()
    }
    filters = {"framing": p.framing, "camera_angle": p.camera_angle, "time_of_day": p.time_of_day}
    ref, applied = choose_reference(
        candidates, filters, avoid=[tried | (siblings - {None}), tried], surprise=p.scenario_slug == RANDOM
    )
    if not ref:
        raise PermanentProviderError("No model reference fits this gender and scenario; run the library indexer")
    return ref, applied
