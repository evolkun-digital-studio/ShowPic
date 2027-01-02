"""Credit ledger. Insert-only; balance = SUM(amount); workspace_balances is a materialised copy.

Flow for a shoot of N images at C credits each:
  hold     -N*C  (shoot)    when the shoot is created
  keep     capture -C (output) + release +C (shoot)  -> net 0, the held credit becomes a charge
  fail     release +C (shoot)   as soon as one image fails (exactly once: output_credits.release_failed)
  finalize release +remaining (shoot)  for every image not kept (or all of them if the shoot failed)
Per-output state (outputs.credit_state) moves with these rows: see app.modules.credits.output_credits.

Every function runs inside the caller's transaction and takes a per-workspace advisory lock first,
so concurrent requests serialise per workspace and the balance can never go negative or double-charge.
These are sync functions on a Session; the async API calls them through AsyncSession.run_sync.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.errors import AppError


def _lock(db: Session, workspace_id: uuid.UUID) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(CAST(:ws AS text)))"), {"ws": str(workspace_id)})


def _insert(db: Session, workspace_id, amount: int, type_: str, ref_type=None, ref_id=None, note=None) -> None:
    db.execute(
        text(
            "INSERT INTO credit_ledger (id, workspace_id, amount, type, ref_type, ref_id, note) "
            "VALUES (gen_random_uuid(), :ws, :amount, :type, :ref_type, :ref_id, :note)"
        ),
        {"ws": workspace_id, "amount": amount, "type": type_, "ref_type": ref_type, "ref_id": ref_id, "note": note},
    )
    db.execute(
        text(
            "INSERT INTO workspace_balances (workspace_id, balance, updated_at) VALUES (:ws, :amount, now()) "
            "ON CONFLICT (workspace_id) DO UPDATE "
            "SET balance = workspace_balances.balance + EXCLUDED.balance, updated_at = now()"
        ),
        {"ws": workspace_id, "amount": amount},
    )


def balance(db: Session, workspace_id) -> int:
    value = db.execute(
        text("SELECT balance FROM workspace_balances WHERE workspace_id = :ws"), {"ws": workspace_id}
    ).scalar()
    return int(value or 0)


def ledger_balance(db: Session, workspace_id) -> int:
    """Slow, authoritative sum. Used by reconciliation and tests."""
    value = db.execute(
        text("SELECT COALESCE(SUM(amount), 0) FROM credit_ledger WHERE workspace_id = :ws"), {"ws": workspace_id}
    ).scalar()
    return int(value)


def grant(db: Session, workspace_id, amount: int, type_: str = "grant", note: str | None = None, ref_id=None) -> None:
    if amount <= 0:
        raise AppError("invalid_amount", "Amount must be positive")
    _lock(db, workspace_id)
    _insert(db, workspace_id, amount, type_, "purchase" if type_ == "purchase" else None, ref_id, note)


def adjust(db: Session, workspace_id, amount: int, note: str) -> tuple[int, int]:
    """A correction by an administrator: (balance before, balance after). Never below zero, and held credits are safe
    because a hold has already left the balance."""
    _lock(db, workspace_id)
    before = balance(db, workspace_id)
    if before + amount < 0:
        raise AppError("insufficient_credits", "The balance cannot go below zero", 409, {"balance": before})
    _insert(db, workspace_id, amount, "adjust", "admin", None, note)
    return before, before + amount


def hold_for_shoot(db: Session, workspace_id, shoot_id, cost: int) -> None:
    _lock(db, workspace_id)
    available = balance(db, workspace_id)
    if available < cost:
        raise AppError(
            "insufficient_credits", "Not enough credits for this shoot", 402, {"balance": available, "cost": cost}
        )
    _insert(db, workspace_id, -cost, "hold", "shoot", shoot_id)


def remaining_hold(db: Session, shoot_id) -> int:
    row = db.execute(
        text(
            "SELECT COALESCE(-SUM(amount) FILTER (WHERE type = 'hold'), 0) AS held, "
            "       COALESCE(SUM(amount) FILTER (WHERE type = 'release'), 0) AS released "
            "FROM credit_ledger WHERE ref_type = 'shoot' AND ref_id = :sid"
        ),
        {"sid": shoot_id},
    ).one()
    return int(row.held) - int(row.released)


def capture_for_output(db: Session, workspace_id, shoot_id, output_id, cost: int) -> None:
    _lock(db, workspace_id)
    if remaining_hold(db, shoot_id) < cost:
        raise AppError("hold_exhausted", "This shoot has no held credits left (already finalised?)", 409)
    _insert(db, workspace_id, -cost, "capture", "output", output_id)
    _insert(db, workspace_id, cost, "release", "shoot", shoot_id, "converted to capture")


def release_for_output(db: Session, workspace_id, shoot_id, output_id, cost: int, note: str = "failed output") -> int:
    """Return one output's share of the shoot hold (never more than is still held). Callers make it exactly-once
    with a compare-and-set on outputs.credit_state in the same transaction (app.modules.credits.output_credits)."""
    _lock(db, workspace_id)
    released = min(cost, remaining_hold(db, shoot_id))
    if released <= 0:
        return 0
    _insert(db, workspace_id, released, "release", "shoot", shoot_id, f"{note} {output_id}")
    return released


def reserve_for_output(db: Session, workspace_id, shoot_id, output_id, cost: int) -> None:
    """Hold credit again for one output whose reservation was already returned (it is about to be kept)."""
    _lock(db, workspace_id)
    available = balance(db, workspace_id)
    if available < cost:
        raise AppError(
            "insufficient_credits",
            "This image's credit was returned when it failed; keeping it now needs that credit again",
            402,
            {"balance": available, "cost": cost},
        )
    _insert(db, workspace_id, -cost, "hold", "shoot", shoot_id, f"re-reserved for output {output_id}")


def release_remaining(db: Session, workspace_id, shoot_id, note: str = "finalised") -> int:
    _lock(db, workspace_id)
    remaining = remaining_hold(db, shoot_id)
    if remaining > 0:
        _insert(db, workspace_id, remaining, "release", "shoot", shoot_id, note)
    return remaining
