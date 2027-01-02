import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.db.models import Member, User, Workspace
from app.db.session import sync_session
from app.modules.credits import ledger
from app.scripts.create_admin import bootstrap_admin
from app.scripts.create_workspace import ensure_workspace
from tests.security_helpers import enroll


def create_admin():
    email = f'workspace-bootstrap-{uuid.uuid4().hex}@example.com'
    with sync_session() as db:
        result = bootstrap_admin(db, email=email, name='Existing Admin', password='workspace-test-secret')
        user = db.get(User, result.user_id)
        profile = {c.name: getattr(user, c.name) for c in User.__table__.columns}
    return email, result.user_id, profile


@pytest.mark.asyncio(loop_scope='session')
async def test_existing_admin_gets_workspace_login_without_duplicate_identity(client):
    email, uid, profile = create_admin()
    credentials = {'email':email,'password':'workspace-test-secret'}
    assert (await client.post('/v1/auth/login', json=credentials)).status_code == 403
    with sync_session() as db:
        result = ensure_workspace(db, email=email, name='Evolkun')
        assert result.created and result.credits_granted == 20
    with sync_session() as db:
        again = ensure_workspace(db, email=email.upper(), name='Do not rename')
        assert not again.created and again.credits_granted == 0 and again.workspace_id == result.workspace_id
        assert db.get(Workspace,result.workspace_id).name == 'Evolkun'
        user = db.get(User,uid)
        assert {c.name:getattr(user,c.name) for c in User.__table__.columns} == profile
        assert ledger.balance(db,result.workspace_id) == ledger.ledger_balance(db,result.workspace_id) == 20
        assert db.scalar(select(func.count()).select_from(Member).where(Member.user_id==uid)) == 1
    login = await client.post('/v1/auth/login',json=credentials)
    assert login.status_code == 200 and login.json()['two_factor'] == 'enroll'  # an administrator, here too
    secret, login = await enroll(client, login.json()['challenge'], area='/v1/auth')
    me = await client.get('/v1/auth/me',headers={'Authorization':'Bearer '+login.json()['access_token']})
    assert me.status_code == 200 and me.json()['workspace_name']=='Evolkun' and me.json()['role']=='owner' and me.json()['member_count']==1
    assert (await client.post('/v1/admin/auth/login',json=credentials)).status_code == 200


def test_concurrent_workspace_requests_grant_credits_once():
    email, uid, _ = create_admin()
    def run(_):
        with sync_session() as db:
            return ensure_workspace(db,email=email,name='Concurrent Brand')
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(run,range(4)))
    assert sum(r.created for r in results)==1 and sum(r.credits_granted for r in results)==20
    assert len({r.workspace_id for r in results})==1
    with sync_session() as db:
        assert db.scalar(select(func.count()).select_from(Member).where(Member.user_id==uid))==1
        assert ledger.balance(db,results[0].workspace_id)==ledger.ledger_balance(db,results[0].workspace_id)==20


def test_failed_transaction_leaves_no_workspace_or_credit_grant():
    email, uid, _ = create_admin()
    with pytest.raises(RuntimeError,match='abort'):
        with sync_session() as db:
            ensure_workspace(db,email=email,name='Rolled back')
            raise RuntimeError('abort')
    with sync_session() as db:
        assert db.scalar(select(Member.id).where(Member.user_id==uid)) is None
        assert db.scalar(select(Workspace.id).where(Workspace.name=='Rolled back')) is None


def test_unknown_account_is_not_registered_by_workspace_helper():
    with pytest.raises(ValueError,match='existing account'):
        with sync_session() as db:
            ensure_workspace(db,email=f'absent-{uuid.uuid4().hex}@example.com',name='Brand')
