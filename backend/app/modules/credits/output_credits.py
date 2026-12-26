"""Per-output credit state, kept in step with the ledger (R1).

outputs.credit_state (migration 0014): held -> released (failed, or not kept when the shoot is finalised)
                                       held -> captured (kept)
                                       released -> captured (kept after a rescore made it usable: re-reserved first)

Invariant for every shoot, checked by shoot_credit_mismatch():
    ledger.remaining_hold(shoot) == credits_per_image * count(outputs WHERE credit_state = 'held')

Every transition is a compare-and-set on credit_state in the SAME transaction as its ledger row, so it happens
exactly once however often a sweeper, a retry or a duplicate request runs it. Lock order is always
"output rows first, then the per-workspace advisory lock" (the ledger takes the latter), so two paths can never
deadlock on one shoot.

Raw SQL on purpose: these columns are not mapped in app.db.models yet (owner P1). Swap to ORM attributes once
they are; behaviour must not change.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.modules.credits import ledger


def per_image_cost(preset_snapshot: dict | None) -> int:
    """The price of one image, as held at shoot creation (photoshoots and tool jobs both snapshot it)."""
    return int((preset_snapshot or {}).get("credits_per_image", 1))


def release_failed(db: Session, output_id: uuid.UUID, note: str = "failed output") -> int:
    """Return one failed output's reservation. No-op (0) unless it is failed, unkept and still held."""
    row = db.execute(
        text(
            "UPDATE outputs o SET credit_state = 'released' FROM shoots s "
            "WHERE o.id = :id AND o.shoot_id = s.id AND o.status = 'failed' "
            "AND o.credit_state = 'held' AND o.kept_at IS NULL "
            "RETURNING o.workspace_id, o.shoot_id, s.preset_snapshot"
        ),
        {"id": output_id},
    ).first()
    if row is None:
        return 0
    return ledger.release_for_output(
        db, row.workspace_id, row.shoot_id, output_id, per_image_cost(row.preset_snapshot), note=note
    )


def release_failed_in_shoot(db: Session, shoot_id: uuid.UUID, note: str = "failed output") -> int:
    """release_failed for every failed, still-held output of a shoot (bulk failures: sweeper, fail_shoot)."""
    ids = db.scalars(
        text(
            "SELECT id FROM outputs WHERE shoot_id = :sid AND status = 'failed' "
            "AND credit_state = 'held' AND kept_at IS NULL ORDER BY position FOR UPDATE"
        ),
        {"sid": shoot_id},
    ).all()
    return sum(release_failed(db, oid, note) for oid in ids)


def release_unkept(db: Session, workspace_id, shoot_id: uuid.UUID, note: str = "finalised") -> int:
    """Finalising (by the user, auto_finalize, or a shoot that produced nothing): every still-held output becomes
    released and the shoot's whole remaining hold goes back."""
    db.execute(
        text(
            "UPDATE outputs SET credit_state = 'released' "
            "WHERE shoot_id = :sid AND credit_state = 'held' AND kept_at IS NULL"
        ),
        {"sid": shoot_id},
    )
    return ledger.release_remaining(db, workspace_id, shoot_id, note=note)


def capture_kept(db: Session, workspace_id, shoot_id: uuid.UUID, output_id: uuid.UUID, cost: int) -> None:
    """Keeping is the only charge. The caller holds the output row lock and has checked it is keepable.
    A held reservation is captured; a released one (failed, later rescored usable) is reserved again first, which
    raises 402 when the balance no longer covers it. Anything else (already captured) is a conflict."""
    state = db.execute(
        text("SELECT credit_state FROM outputs WHERE id = :id FOR UPDATE"), {"id": output_id}
    ).scalar_one()
    if state == "released":
        ledger.reserve_for_output(db, workspace_id, shoot_id, output_id, cost)
    elif state != "held":
        raise AppError("credit_state_conflict", f"This image's credit is already {state}", 409)
    db.execute(text("UPDATE outputs SET credit_state = 'captured' WHERE id = :id"), {"id": output_id})
    ledger.capture_for_output(db, workspace_id, shoot_id, output_id, cost)


def release_unverified(db: Session, workspace_id, shoot_id: uuid.UUID, output_id: uuid.UUID, cost: int) -> None:
    """Kept through the testing override (app.quality.gate): the reservation goes back, nothing is captured."""
    changed = db.execute(
        text("UPDATE outputs SET credit_state = 'released' WHERE id = :id AND credit_state = 'held' RETURNING id"),
        {"id": output_id},
    ).first()
    if changed is not None:
        ledger.release_for_output(db, workspace_id, shoot_id, output_id, cost, note="kept unverified (testing)")


def shoot_credit_mismatch(db: Session, shoot_id: uuid.UUID) -> dict | None:
    """None when the ledger and outputs.credit_state agree for this shoot, else both sides (reconciliation)."""
    row = db.execute(
        text(
            "SELECT s.preset_snapshot, count(o.id) FILTER (WHERE o.credit_state = 'held') AS held_outputs "
            "FROM shoots s LEFT JOIN outputs o ON o.shoot_id = s.id WHERE s.id = :sid GROUP BY s.id"
        ),
        {"sid": shoot_id},
    ).one()
    expected = per_image_cost(row.preset_snapshot) * int(row.held_outputs)
    actual = ledger.remaining_hold(db, shoot_id)
    return None if expected == actual else {"shoot_id": str(shoot_id), "ledger_hold": actual, "held_outputs": expected}
