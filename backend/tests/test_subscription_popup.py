"""Free trials and the subscription popup: one grant per account, what expiry blocks, who sees which state, and the
admin settings. No payment provider exists, so nothing here can charge anyone."""

import asyncio
import io
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from alembic.config import Config
from PIL import Image
from sqlalchemy import text

from app.ai import style_library
from app.core import storage
from app.db.models import Preset, SubscriptionSettings
from app.db.session import async_engine, sync_engine, sync_session
from app.modules.subscriptions.config import default_config
from tests.conftest import admin_headers, signup
from tests.fixtures import HERE
from tests.security_helpers import login_tables
from tests.test_credit_state import _adjust, _done_shoot, _queued_shoot

ADMIN, POPUP = "/v1/admin/appearance/subscription-popups", "/v1/subscription/popup"
pytestmark = pytest.mark.asyncio(loop_scope="session")


@pytest.fixture(autouse=True)
def reset(database):
    with sync_session() as db:
        row = db.get(SubscriptionSettings, 1)
        row.published = row.draft = row.published_at = None
        row.revision = 1


def configure(**changes) -> None:
    """Publish the defaults with e.g. trial={"days": 3}."""
    config = default_config().model_dump(mode="json")
    for key, value in changes.items():
        config[key] = {**config[key], **value} if isinstance(value, dict) else value
    with sync_session() as db:
        db.get(SubscriptionSettings, 1).published = config


def sql(statement: str, **values):
    with sync_session() as db:
        result = db.execute(text(statement), values)
        return result.all() if result.returns_rows else None


async def account(client) -> tuple[dict, str, str]:
    email = f"trial-{uuid.uuid4().hex[:10]}@example.com"
    headers = await signup(client, email)
    return headers, (await client.get("/v1/auth/me", headers=headers)).json()["workspace_id"], email


async def login_again(client, email: str) -> dict:
    await asyncio.sleep(1.1)  # tokens carry whole seconds
    r = await client.post("/v1/auth/login", json={"email": email, "password": "password123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def popup(client, headers) -> dict:
    r = await client.get(POPUP, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def event(client, headers, kind, device="desktop") -> bool:
    r = await client.post(f"{POPUP}/events", headers=headers, json={"kind": kind, "device": device})
    assert r.status_code == 200, r.text
    return r.json()["recorded"]


def expire(ws: str, ago=timedelta(hours=1)) -> None:
    sql("UPDATE workspace_trials SET started_at = now() - interval '30 days', ends_at = :e WHERE workspace_id = :w",
        e=datetime.now(UTC) - ago, w=ws)


# ---------------------------------------------------------------- trial and credits
async def test_one_trial_per_account_and_logins_never_change_it(client):
    headers, ws, email = await account(client)
    first = sql("SELECT started_at, ends_at, credits_granted FROM workspace_trials WHERE workspace_id = :w", w=ws)
    assert first[0].ends_at - first[0].started_at == timedelta(days=7) and first[0].credits_granted == 20
    shown = await popup(client, headers)
    assert (shown["state"], shown["content"]["heading"]) == ("new", "Your Creativity Starts Here.")
    assert shown["numbers"] == {"credits": 20, "credits_total": 20, "trial_credits": 20, "trial_days": 7, "days_left": 7}
    _adjust(ws, -5)
    again = await login_again(client, email)
    assert sql("SELECT started_at, ends_at, credits_granted FROM workspace_trials WHERE workspace_id = :w", w=ws) == first
    assert sql("SELECT count(*) FROM credit_ledger WHERE workspace_id = :w AND type = 'grant'", w=ws)[0][0] == 1
    assert (await client.get("/v1/credits", headers=again)).json()["balance"] == 15


async def test_new_settings_only_reach_new_accounts(client):
    _, old, _ = await account(client)
    before = sql("SELECT ends_at, credits_granted FROM workspace_trials WHERE workspace_id = :w", w=old)
    configure(trial={"credits": 5, "days": 3, "blocked_domains": ["blocked.test"]})
    headers, new, _ = await account(client)
    assert sql("SELECT ends_at, credits_granted FROM workspace_trials WHERE workspace_id = :w", w=old) == before
    numbers = (await popup(client, headers))["numbers"]
    assert (numbers["credits"], numbers["trial_days"]) == (5, 3)
    for changes, email in (({"trial": {"blocked_domains": ["blocked.example.com"]}}, "a{}@blocked.example.com"),
                           ({"trial": {"enabled": False}}, "b{}@example.com")):
        configure(**changes)
        headers = await signup(client, email.format(uuid.uuid4().hex[:8]))
        assert (await client.get("/v1/credits", headers=headers)).json()["balance"] == 0
        ws = (await client.get("/v1/auth/me", headers=headers)).json()["workspace_id"]
        assert not sql("SELECT 1 FROM workspace_trials WHERE workspace_id = :w", w=ws)


async def test_expiry_stops_new_work_and_keeps_everything_made(client):
    headers, ws, _ = await account(client)
    shoot = await _done_shoot(client, headers)
    output = f"/v1/shoots/{shoot['id']}/outputs/{shoot['outputs'][0]['id']}"
    other = f"/v1/shoots/{shoot['id']}/outputs/{shoot['outputs'][1]['id']}"
    assert (await client.post(f"{output}/keep", headers=headers)).status_code == 200
    expire(ws)
    key = {**headers, "Idempotency-Key": uuid.uuid4().hex}
    preset = (await client.get("/v1/presets", headers=headers)).json()[0]["id"]
    sign = {"files": [{"content_type": "image/jpeg", "size": 10}]}
    refused = [
        await client.post("/v1/uploads/sign", headers=headers, json=sign),
        await client.post("/v1/shoots", headers=key, json={"Apparel_id": shoot["Apparel_id"], "preset_id": preset, "num_images": 1}),
        await client.post("/v1/tools/remove_background/jobs", headers=key, json={"source_output_id": shoot["outputs"][0]["id"], "params": {"subject": "product", "background": "white"}}),
        await client.post(f"{other}/redo", headers=headers, json={"reason": "colour"}),
    ]
    assert [(r.status_code, r.json()["error"]["code"]) for r in refused] == [(402, "trial_expired")] * 4
    assert len((await client.get("/v1/shoots", headers=headers)).json()) == 1
    assert (await client.get("/v1/Apparels", headers=headers)).json()
    assert (await client.get(f"{output}/download", headers=headers)).status_code == 200
    assert (await client.post(f"{other}/keep", headers=headers)).status_code == 200  # already paid for
    shown = await popup(client, headers)
    assert (shown["state"], shown["numbers"]["days_left"]) == ("expired", 0)
    assert shown["plan"] == {"name": "", "price": "", "billing_cycle": "", "features": []}  # nothing made up

    sql("UPDATE workspaces SET plan = 'pro' WHERE id = :w", w=ws)  # a paid plan lifts it and ends the popup
    assert (await client.post("/v1/uploads/sign", headers=headers, json=sign)).status_code == 200
    assert await popup(client, headers) == {"show": False}


async def test_accounts_older_than_trials_are_never_cut_off(client):
    headers, ws, _ = await account(client)
    sql("DELETE FROM workspace_trials WHERE workspace_id = :w", w=ws)
    sql("UPDATE workspaces SET created_at = now() - interval '90 days' WHERE id = :w", w=ws)
    configure(trial={"uploads": False, "tools": []})
    signed = await client.post("/v1/uploads/sign", headers=headers, json={"files": [{"content_type": "image/png", "size": 9}]})
    assert signed.status_code == 200
    shown = await popup(client, headers)
    assert shown["state"] == "trial" and shown["numbers"]["days_left"] is None and shown["included"]["uploads"]
    configure(display={"groups": ["new", "trial"]})
    assert await popup(client, headers) == {"show": False}


async def test_trial_limits_are_enforced_by_the_server(client):
    headers, ws, _ = await account(client)
    shoot = await _done_shoot(client, headers)
    output = f"/v1/shoots/{shoot['id']}/outputs/{shoot['outputs'][0]['id']}"
    await client.post(f"{output}/keep", headers=headers)
    preset = (await client.get("/v1/presets", headers=headers)).json()[0]["id"]

    async def make(**extra):
        return await client.post("/v1/shoots", headers={**headers, "Idempotency-Key": uuid.uuid4().hex},
                                 json={"Apparel_id": shoot["Apparel_id"], "preset_id": preset, "num_images": 1, **extra})

    configure(trial={"tools": ["flatlay"], "styles": ["only_this"], "uploads": False, "downloads": False})
    refused = [await make(), await make(style_id=style_library.load_library()[0]["id"]),
               await client.post("/v1/tools/remove_background/jobs", headers={**headers, "Idempotency-Key": uuid.uuid4().hex},
                                 json={"source_output_id": shoot["outputs"][0]["id"], "params": {"subject": "product", "background": "white"}}),
               await client.post("/v1/uploads/sign", headers=headers, json={"files": [{"content_type": "image/png", "size": 9}]}),
               await client.get(f"{output}/download", headers=headers),
               await client.post(f"/v1/shoots/{shoot['id']}/download-zip", headers=headers)]
    assert [(r.status_code, r.json()["error"]["code"]) for r in refused] == [(402, "not_in_trial")] * 6
    assert (await popup(client, headers))["included"]["uploads"] is False
    configure(trial={"photoshoots": False})
    assert (await make()).json()["error"]["code"] == "not_in_trial"
    configure()
    assert (await make()).status_code == 201


# ---------------------------------------------------------------- display rules
async def test_shown_once_per_login_even_from_two_tabs(client):
    configure(display={"frequency": "session"})
    headers, _, email = await account(client)
    assert not await event(client, headers, "pro")  # nothing was shown yet
    assert sorted(await asyncio.gather(*(event(client, headers, "impression") for _ in range(4)))) == [False, False, False, True]
    assert await popup(client, headers) == {"show": False}
    assert await event(client, headers, "dismiss")
    again = await login_again(client, email)
    shown = await popup(client, again)
    assert (shown["state"], shown["content"]["heading"]) == ("trial", "Make the Most of Your Free Trial.")
    assert (await client.get(POPUP)).status_code in (401, 422)


async def test_by_default_every_page_load_shows_it(client):
    headers, ws, _ = await account(client)
    for state in ("new", "trial", "trial"):
        assert (await popup(client, headers))["state"] == state and await event(client, headers, "impression")
    assert await event(client, headers, "dismiss") and (await popup(client, headers))["show"]
    sql("UPDATE workspaces SET plan = 'pro' WHERE id = :w", w=ws)
    assert await popup(client, headers) == {"show": False}


@pytest.mark.parametrize("display,after_login,after_a_day,after_five", [
    ({"frequency": "session"}, True, True, True), ({"frequency": "first_login"}, False, False, False),
    ({"frequency": "daily"}, False, True, True), ({"frequency": "custom", "every_days": 4}, False, False, True),
    ({"enabled": False}, False, False, False)])
async def test_frequency(client, display, after_login, after_a_day, after_five):
    headers, ws, email = await account(client)
    await event(client, headers, "impression")
    configure(display=display)
    again = await login_again(client, email)
    assert (await popup(client, again))["show"] is after_login
    for days, expected in ((1, after_a_day), (5, after_five)):
        sql("UPDATE popup_events SET created_at = now() - make_interval(days => :d, mins => 1) WHERE workspace_id = :w", d=days, w=ws)
        assert (await popup(client, again))["show"] is expected


async def test_exhausted_state_and_scheduled_promotion(client):
    headers, ws, _ = await account(client)
    _adjust(ws, -20)
    shown = await popup(client, headers)
    assert (shown["state"], shown["numbers"]["credits"]) == ("exhausted", 0)
    now, content = datetime.now(UTC), default_config().contents.new.model_dump(mode="json")
    promotion = {"id": str(uuid.uuid4()), "name": "Sale", "enabled": True, "groups": ["exhausted"],
                 "content": {**content, "heading": "New Year"},
                 "starts_at": (now - timedelta(days=1)).isoformat(), "ends_at": (now + timedelta(days=1)).isoformat()}
    configure(promotions=[promotion], display={"groups": []})
    assert (await popup(client, headers))["content"]["heading"] == "New Year"
    configure(promotions=[{**promotion, "ends_at": (now - timedelta(hours=1)).isoformat()}])
    assert (await popup(client, headers))["content"]["heading"] == "Your Free Credits Have Been Used."


# ---------------------------------------------------------------- administrators
async def test_draft_publish_restore_and_images(client):
    admin = await admin_headers(client)
    headers, _, _ = await account(client)
    for call in (client.get(ADMIN), client.get(ADMIN, headers=headers), client.get(f"{ADMIN}/analytics", headers=headers),
                 client.post(f"{ADMIN}/plan", headers=headers, json={"email": "a@example.com", "plan": "pro"})):
        assert (await call).status_code in (401, 403)
    state = (await client.get(ADMIN, headers=admin)).json()
    assert state["published"] == state["defaults"] and state["choices"]["tools"] and state["choices"]["styles"]

    out = io.BytesIO()
    Image.new("RGB", (3000, 2000), "red").save(out, "JPEG")
    r = await client.post(f"{ADMIN}/image", headers=admin, params={"device": "mobile", "expected_revision": 1},
                          files={"file": ("a.jpg", out.getvalue(), "image/jpeg")})
    assert r.status_code == 201, r.text
    config, image = r.json()["draft"], r.json()["draft"]["images"]["mobile"]["image"]
    assert Image.open(io.BytesIO(storage.get_bytes(f"site/popups/{image}.webp"))).size == (2000, 1333)
    assert (await client.get(f"{POPUP}/image/{image}")).status_code == 404
    config["contents"]["new"]["heading"] = "Hello"

    async def save(path, body, revision, method="post"):
        return await getattr(client, method)(ADMIN + path, headers=admin, json={"config": body, "expected_revision": revision})

    assert (await save("/draft", config, 2, "put")).json()["draft"]["contents"]["new"]["heading"] == "Hello"
    assert (await popup(client, headers))["content"]["heading"] != "Hello"
    assert (await save("/publish", config, 2)).status_code == 409
    assert (await save("/publish", config, 3)).status_code == 200
    shown = await popup(client, headers)
    assert shown["content"]["heading"] == "Hello" and shown["images"]["mobile"]["image"] == image
    assert (await client.get(f"{POPUP}/image/{image}")).headers["content-type"] == "image/webp"

    bad = default_config().model_dump(mode="json")
    bad["contents"]["new"]["primary"]["href"] = "javascript:alert(1)"
    assert (await save("/publish", bad, 4)).status_code == 422
    bad = default_config().model_dump(mode="json")
    bad["images"]["desktop"]["image"] = str(uuid.uuid4())
    assert (await save("/publish", bad, 4)).json()["error"]["code"] == "unknown_image"
    assert (await save("/publish", state["defaults"], 4)).status_code == 200
    assert storage.head(f"site/popups/{image}.webp") is None


async def test_plan_change_price_and_results(client):
    admin = await admin_headers(client)
    headers, ws, email = await account(client)
    before = (await client.get(f"{ADMIN}/analytics", headers=admin)).json()
    await event(client, headers, "impression", "mobile")
    await event(client, headers, "pro", "mobile")
    for plan in ("pro", "free", "pro"):
        r = await client.post(f"{ADMIN}/plan", headers=admin, json={"email": email, "plan": plan})
        assert r.status_code == 200 and (await client.get("/v1/auth/me", headers=headers)).json()["plan"] == plan
    used, used_ws, _ = await account(client)
    await _queued_shoot(client, used, 1)
    _adjust(used_ws, -19)
    expire(used_ws)
    after = (await client.get(f"{ADMIN}/analytics", headers=admin)).json()
    grew = {k: after[k] - before[k] for k in ("impression", "pro", "users", "conversions", "credits_exhausted", "trials_expired")}
    assert grew == {"impression": 1, "pro": 1, "users": 1, "conversions": 1, "credits_exhausted": 1, "trials_expired": 1}
    assert after["devices"]["mobile"]["pro"] - before["devices"]["mobile"]["pro"] == 1 and after["conversion_rate"] > 0
    assert (await client.post(f"{ADMIN}/plan", headers=admin, json={"email": "nobody@example.com", "plan": "pro"})).status_code == 404

    with sync_session() as db:
        preset = db.query(Preset).first()
        preset_id, price = str(preset.id), preset.credits_per_image
    for value, status in ((0, 422), (price + 1, 200), (price, 200)):
        r = await client.patch(f"{ADMIN}/presets/{preset_id}", headers=admin, json={"credits_per_image": value})
        assert r.status_code == status


async def test_everything_works_before_the_migration(client):
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    command.downgrade(cfg, "0035")
    await async_engine.dispose()
    sync_engine.dispose()
    try:
        with login_tables():
            headers, _, _ = await account(client)
            assert (await client.get("/v1/credits", headers=headers)).json()["balance"] == 20
            assert await popup(client, headers) == {"show": False}
            assert not await event(client, headers, "impression")
            await _done_shoot(client, headers, 1)
            assert (await client.get(ADMIN, headers=await admin_headers(client))).json()["error"]["code"] == "popups_unavailable"
    finally:
        command.upgrade(cfg, "head")
        await async_engine.dispose()
        sync_engine.dispose()


async def test_credits_left_are_shown_once_after_each_generation(client):
    headers, ws, email = await account(client)
    await event(client, headers, "impression")  # the login popup
    shoot = (await _done_shoot(client, headers, 2))["id"]

    async def ask(who=headers, sid=shoot):
        return (await client.get(POPUP, headers=who, params={"shoot": sid})).json()

    async def tell(kind, sid=shoot):
        return (await client.post(f"{POPUP}/events", headers=headers, json={"kind": kind, "device": "mobile", "shoot": sid})).json()["recorded"]

    shown = await ask()
    assert (shown["state"], shown["numbers"]["credits"], shown["numbers"]["credits_total"]) == ("reminder", 18, 20)
    assert not await tell("pro")
    assert sorted(await asyncio.gather(*(tell("impression") for _ in range(3)))) == [False, False, True]
    assert await ask() == {"show": False} and await tell("trial")
    assert await ask(sid=str(uuid.uuid4())) == {"show": False}
    assert await ask(sid=await _queued_shoot(client, headers, 1)) == {"show": False}  # not ready yet
    stranger, _, _ = await account(client)
    second = (await _done_shoot(client, headers, 1))["id"]
    assert await ask(who=stranger, sid=second) == {"show": False}

    configure(display={"after_generation": False})
    assert await ask(sid=second) == {"show": False}
    configure(display={"frequency": "daily"})  # a login rule: it does not silence reminders, and they do not use it up
    assert (await ask(sid=second))["state"] == "reminder"
    sql("UPDATE popup_events SET created_at = now() - interval '2 days' WHERE workspace_id = :w AND session NOT LIKE 'shoot:%'", w=ws)
    assert (await popup(client, await login_again(client, email)))["show"]
    _adjust(ws, -(await client.get("/v1/credits", headers=headers)).json()["balance"])
    assert (await ask(sid=second))["state"] == "exhausted"
    sql("UPDATE workspaces SET plan = 'pro' WHERE id = :w", w=ws)
    assert await ask(sid=second) == {"show": False}


async def test_settings_saved_before_the_reminder_still_load(client):
    config = default_config().model_dump(mode="json")
    del config["contents"]["reminder"], config["display"]["after_generation"]
    with sync_session() as db:
        db.get(SubscriptionSettings, 1).published = config
    state = (await client.get(ADMIN, headers=await admin_headers(client))).json()
    assert state["published"]["contents"]["reminder"] and state["published"]["display"]["after_generation"] is True
