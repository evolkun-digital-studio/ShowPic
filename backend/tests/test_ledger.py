"""The credit ledger must never go negative or double-charge, even under concurrency."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from app.core.errors import AppError
from app.db.models import Workspace
from app.db.session import sync_session
from app.modules.credits import ledger


def new_workspace(credits: int) -> uuid.UUID:
    with sync_session() as db:
        ws = Workspace(name="ledger-test")
        db.add(ws)
        db.flush()
        if credits:
            ledger.grant(db, ws.id, credits)
        return ws.id


def fake_shoot(ws_id) -> uuid.UUID:
    # Ledger rows reference shoots by id only; a random id is enough for ledger maths
    return uuid.uuid4()


def test_hold_capture_release_maths():
    ws = new_workspace(10)
    shoot = fake_shoot(ws)
    with sync_session() as db:
        ledger.hold_for_shoot(db, ws, shoot, 4)
    with sync_session() as db:
        assert ledger.balance(db, ws) == 6
        ledger.capture_for_output(db, ws, shoot, uuid.uuid4(), 1)  # keep one
    with sync_session() as db:
        assert ledger.balance(db, ws) == 6  # capture converts a hold, balance unchanged
        assert ledger.release_remaining(db, ws, shoot) == 3
    with sync_session() as db:
        assert ledger.balance(db, ws) == 9  # paid for exactly one kept image
        assert ledger.ledger_balance(db, ws) == 9  # materialised balance matches the ledger
        assert ledger.release_remaining(db, ws, shoot) == 0  # releasing twice is a no-op


def test_insufficient_credits():
    ws = new_workspace(2)
    with pytest.raises(AppError) as exc, sync_session() as db:
        ledger.hold_for_shoot(db, ws, uuid.uuid4(), 3)
    assert exc.value.status == 402


def test_capture_after_finalise_is_rejected():
    ws = new_workspace(5)
    shoot = uuid.uuid4()
    with sync_session() as db:
        ledger.hold_for_shoot(db, ws, shoot, 2)
        ledger.release_remaining(db, ws, shoot)
    with pytest.raises(AppError), sync_session() as db:
        ledger.capture_for_output(db, ws, shoot, uuid.uuid4(), 1)


def test_release_for_failed_output_is_capped_by_remaining_hold():
    ws = new_workspace(5)
    shoot = fake_shoot(ws)
    failed = uuid.uuid4()
    with sync_session() as db:
        ledger.hold_for_shoot(db, ws, shoot, 2)
        assert ledger.release_for_output(db, ws, shoot, failed, 1) == 1
        assert ledger.remaining_hold(db, shoot) == 1
        assert ledger.release_remaining(db, ws, shoot) == 1
        assert ledger.release_for_output(db, ws, shoot, uuid.uuid4(), 1) == 0
    with sync_session() as db:
        rows = db.execute(
            text(
                "SELECT amount, ref_type, ref_id, note FROM credit_ledger "
                "WHERE workspace_id=:ws AND type='release' ORDER BY created_at"
            ),
            {"ws": ws},
        ).all()
        assert [(row.amount, row.ref_type, row.ref_id) for row in rows] == [
            (1, "shoot", shoot),
            (1, "shoot", shoot),
        ]
        assert str(failed) in rows[0].note


def test_concurrent_holds_never_overdraw():
    ws = new_workspace(10)

    def try_hold(_):
        try:
            with sync_session() as db:
                ledger.hold_for_shoot(db, ws, uuid.uuid4(), 3)
            return True
        except AppError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(try_hold, range(8)))
    assert sum(results) == 3  # 3 x 3 = 9 <= 10; the 4th must fail
    with sync_session() as db:
        assert ledger.balance(db, ws) == 1
        assert ledger.ledger_balance(db, ws) == 1
        negatives = db.execute(text("SELECT COUNT(*) FROM workspace_balances WHERE balance < 0")).scalar()
        assert negatives == 0
