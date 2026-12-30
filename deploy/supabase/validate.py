"""Integration checks against a RUNNING deployment (API, worker and beat) and its database. docs/SUPABASE.md.

Creates throwaway users (validate-*@example.com) and leaves them; it never drops, truncates or resets anything.
Refuses to run unless the API reports the mock image provider, so it cannot cost money.

    API=http://api:8000 SESSION_URL=postgresql://... python validate.py [flow|correct|recover-start|recover-check]

flow           schema, anon access, concurrent shoots, credits, isolation, outbox, event streams, latency
correct        640 asyncpg checks from 4 processes, with the app's own engine settings
recover-start  start a shoot and return once an image is generating; then kill the worker and start a new one
recover-check  expire the dead worker's leases on that shoot only, wait for the sweeper, check images and credits
"""

import asyncio
import io
import json
import os
import sys
import time
import uuid
from collections import Counter, defaultdict
from multiprocessing import get_context

import httpx
import psycopg
from PIL import Image, ImageDraw

API, DB = os.environ.get("API", "http://localhost:8000"), os.environ["SESSION_URL"]
STATE = os.environ.get("STATE", "/tmp/validate-recover.json")
SHOOTS, IMAGES = int(os.environ.get("SHOOTS", "8")), 4
lat, bad = defaultdict(list), []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)
    if not ok:
        bad.append(name)


def sql(q, args=None):
    with psycopg.connect(DB, autocommit=True, prepare_threshold=None) as c:
        cur = c.execute(q, args)
        return cur.fetchall() if cur.description else cur.rowcount


def photo():
    im = Image.new("RGB", (1200, 1600), (240, 240, 238))
    d = ImageDraw.Draw(im)
    d.rectangle([240, 240, 960, 1360], fill=(20, 40, 120))
    d.rectangle([240, 720, 960, 800], fill=(250, 250, 250))
    for x in range(240, 960, 12):
        d.line([(x, 240), (x, 1360)], fill=(45, 65, 145))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=92)
    return b.getvalue()


async def call(c, name, method, path, **kw):
    t = time.perf_counter()
    r = await c.request(method, path, **kw)
    lat[name].append((time.perf_counter() - t) * 1000)
    return r


async def ready_user(c, data):
    email = f"validate-{uuid.uuid4().hex[:10]}@example.com"
    r = await call(c, "signup", "POST", "/v1/auth/signup", json={"email": email, "password": uuid.uuid4().hex, "brand_name": "Validate"})
    r.raise_for_status()
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    s = (await call(c, "sign", "POST", "/v1/uploads/sign", headers=h, json={"files": [{"content_type": "image/jpeg", "size": len(data)}]})).json()[0]
    url = s["url"][4:] if s["url"].startswith("/api/") else s["url"]
    (await call(c, "put", "PUT", url, content=data, headers={"Content-Type": "image/jpeg"})).raise_for_status()
    r = await call(c, "garment", "POST", "/v1/Apparels", headers=h, json={"name": "v", "category": "shirt", "source_keys": [s["key"]]})
    r.raise_for_status()
    gid = r.json()["id"]
    for _ in range(240):
        g = (await call(c, "garment_get", "GET", f"/v1/Apparels/{gid}", headers=h)).json()
        if g["status"] != "analysing" and g["status"] != "uploaded":
            break
        await asyncio.sleep(0.5)
    if g["status"] != "ready":
        raise RuntimeError(f"garment {g['status']}: {g.get('input_quality')}")
    presets = (await call(c, "presets", "GET", "/v1/presets", headers=h)).json()
    return h, gid, next(p["id"] for p in presets if p["slug"] == "studio-white")


async def balance(c, h):
    return (await call(c, "credits", "GET", "/v1/credits", headers=h)).json()["balance"]


async def wait_done(c, h, sid, secs):
    end = time.time() + secs
    while time.time() < end:
        s = (await call(c, "shoot_get", "GET", f"/v1/shoots/{sid}", headers=h)).json()
        if s["status"] in ("done", "failed"):
            break
        await asyncio.sleep(1)
    return s


async def require_mock(c):
    r = await c.get("/healthz")
    if r.json().get("ai") != "mock":
        sys.exit("refusing to run: the API is not using the mock image provider")


async def flow():
    ext = sql("select extversion, extnamespace::regnamespace::text from pg_extension where extname='vector'")
    check("pgvector >= 0.8", ext and tuple(map(int, ext[0][0].split(".")[:2])) >= (0, 8), ext)
    idx = [r[0] for r in sql("select indexname from pg_indexes where schemaname='public' and indexdef like '%hnsw%vector_cosine_ops%' order by 1")]
    check("both HNSW indexes", idx == ["ix_garments_signature", "ix_outputs_signature"], idx)
    check("migration head 0022", sql("select version_num from alembic_version") == [("0022",)])
    roles = sql("select rolname, has_schema_privilege(rolname,'public','usage'), (select count(*) from pg_class c where relnamespace='public'::regnamespace and relkind in ('r','v','m','p') and has_table_privilege(r.oid,c.oid,'select,insert,update,delete,truncate,references,trigger')) from pg_roles r where rolname in ('anon','authenticated','service_role')")
    check("Data API roles locked out", len(roles) == 3 and all(not u and n == 0 for _, u, n in roles), roles)
    if os.environ.get("SUPABASE_URL"):
        async with httpx.AsyncClient() as x:
            for t in ("users", "workspaces", "garments", "credit_ledger"):
                r = await x.get(f"{os.environ['SUPABASE_URL']}/rest/v1/{t}?select=*&limit=1", headers={"apikey": os.environ["ANON_KEY"]})
                # Availability errors (notably 503/PGRST002) say nothing about authorization.
                # The dashboard/management setting must separately establish that the Data API is disabled.
                try:
                    error = r.json()
                except ValueError:
                    error = {}
                denied = r.status_code in (401, 403) and isinstance(error, dict) and error.get("code") == "42501"
                check(f"anon REST privilege denial: {t}", denied,
                      f"{r.status_code} {r.text[:120]}; Data API disabled setting requires independent verification")
    else:
        print("SKIP  anon REST probe (no SUPABASE_URL)")

    data, peak, stop = photo(), Counter(), asyncio.Event()

    async def sample():
        def one():
            return sql("select coalesce(state,'?'), count(*) from pg_stat_activity where datname=current_database() and pid<>pg_backend_pid() group by 1")
        while not stop.is_set():
            r = dict(await asyncio.to_thread(one))
            peak["total"] = max(peak["total"], sum(r.values()))
            peak["active"] = max(peak["active"], r.get("active", 0))
            peak["idle in transaction"] = max(peak["idle in transaction"], r.get("idle in transaction", 0))
            await asyncio.sleep(0.5)

    async with httpx.AsyncClient(base_url=API, timeout=120, limits=httpx.Limits(max_connections=200)) as c:
        await require_mock(c)
        sampler = asyncio.create_task(sample())
        users = await asyncio.gather(*(ready_user(c, data) for _ in range(SHOOTS)))
        t0 = time.time()

        async def shoot(u):  # the same request twice at once: one shoot, one hold
            h, g, p = u
            k = {**h, "Idempotency-Key": uuid.uuid4().hex}
            body = {"Apparel_id": g, "preset_id": p, "num_images": IMAGES}
            return await asyncio.gather(*(call(c, "shoot_create", "POST", "/v1/shoots", headers=k, json=body) for _ in range(2)))

        pairs = await asyncio.gather(*(shoot(u) for u in users))
        codes = Counter(r.status_code for p in pairs for r in p)
        sids = [next(r.json()["id"] for r in p if r.status_code == 201) for p in pairs]
        check(f"{SHOOTS} concurrent shoots, each sent twice", set(codes) <= {200, 201, 409}, dict(codes))
        n = sql("select count(*) from shoots s where s.workspace_id in (select workspace_id from shoots where id = any(%s::uuid[]))", (sids,))[0][0]
        check("a duplicate request makes no second shoot", n == SHOOTS, n)
        held = [await balance(c, u[0]) for u in users]
        check("credits held once", held == [20 - IMAGES] * SHOOTS, held)

        async def sse(u, sid):
            async with c.stream("GET", f"/v1/shoots/{sid}/events", params={"token": u[0]["Authorization"][7:]}) as r:
                async for _ in r.aiter_lines():
                    if stop.is_set():
                        return
        streams = [asyncio.create_task(sse(users[i % SHOOTS], sids[i % SHOOTS])) for i in range(24)]
        done = await asyncio.gather(*(wait_done(c, u[0], s, 600) for u, s in zip(users, sids)))
        took = time.time() - t0
        imgs = Counter(o["status"] for s in done for o in s["outputs"])
        check(f"{SHOOTS * IMAGES} images finished", imgs["ready"] + imgs["needs_review"] == SHOOTS * IMAGES, f"{dict(imgs)} in {took:.0f}s")
        near = sql("select count(*) from (select id from public.garments order by signature <=> (select signature from public.garments where signature is not null limit 1) limit 5) q")
        have = sql("select count(*) from public.garments where signature is not null")[0][0]
        check("cosine search over real signatures", have > 0 and near == [(min(5, have),)], near)
        t = time.perf_counter()
        r = await asyncio.wait_for(c.get("/healthz"), 10)
        check("24 open event streams do not starve the API", r.status_code == 200, f"healthz {1e3 * (time.perf_counter() - t):.0f} ms")

        (ha, ga, _), (hb, gb, pb) = users[0], users[1]
        out = done[0]["outputs"][0]["id"]
        leaks = [
            await c.get(f"/v1/Apparels/{ga}", headers=hb), await c.get(f"/v1/shoots/{sids[0]}", headers=hb),
            await c.post(f"/v1/shoots/{sids[0]}/outputs/{out}/keep", headers=hb), await c.post(f"/v1/shoots/{sids[0]}/finalize", headers=hb),
            await c.get(f"/v1/shoots/{sids[0]}/outputs/{out}/download", headers=hb), await c.get(f"/v1/shoots/{sids[0]}"),
            await c.post("/v1/shoots", headers={**hb, "Idempotency-Key": uuid.uuid4().hex}, json={"Apparel_id": ga, "preset_id": pb, "num_images": 1}),
        ]  # fmt: skip
        check("cross-user access refused", all(r.status_code in (401, 403, 404) for r in leaks), [r.status_code for r in leaks])
        lists = [{s["id"] for s in (await c.get("/v1/shoots", headers=u[0])).json()} for u in users]
        check("each user lists only their own shoot", all(l == {s} for l, s in zip(lists, sids)))

        async def settle(u, s):  # keep one (the same request 3 times at once), then finalise: 1 charged, the rest back
            o = next(o["id"] for o in s["outputs"] if o["status"] in ("ready", "needs_review"))
            k = await asyncio.gather(*(call(c, "keep", "POST", f"/v1/shoots/{s['id']}/outputs/{o}/keep", headers=u[0]) for _ in range(3)))
            f = await call(c, "finalize", "POST", f"/v1/shoots/{s['id']}/finalize", headers=u[0])
            return [r.status_code for r in k] + [f.status_code], await balance(c, u[0])
        if imgs["ready"] + imgs["needs_review"] != SHOOTS * IMAGES:
            sys.exit("stopping: images did not finish, look at the worker (memory?)")
        res = await asyncio.gather(*(settle(u, s) for u, s in zip(users, done)))
        check("keep 1 + refund the rest: balance 19", all(b == 19 for _, b in res), [r for r in res if r[1] != 19][:3] or "all 19")
        stop.set()
        await sampler
        [s.cancel() for s in streams]
        await asyncio.gather(*streams, return_exceptions=True)
    ledger()
    w = sql("select percentile_cont(array[0.5,0.95]) within group (order by extract(epoch from published_at-created_at)*1000) from job_outbox where published_at is not null")[0][0]
    check("outbox fully dispatched", sql("select count(*) from job_outbox where published_at is null")[0][0] == 0, f"commit->publish p50={w[0]:.0f} ms p95={w[1]:.0f} ms")
    print("PEAK CONNECTIONS", dict(peak))
    for k, v in sorted(lat.items()):
        v.sort()
        print(f"LATENCY {k:13} n={len(v):4} p50={v[len(v) // 2]:7.0f} ms  p95={v[int(len(v) * 0.95)]:7.0f} ms  max={v[-1]:7.0f} ms")


def ledger():
    check("balances equal the ledger sum", sql("select count(*) from workspace_balances b where balance <> (select coalesce(sum(amount),0) from credit_ledger l where l.workspace_id=b.workspace_id)")[0][0] == 0)
    check("no negative balance", sql("select count(*) from workspace_balances where balance < 0")[0][0] == 0)


async def recover_start():
    async with httpx.AsyncClient(base_url=API, timeout=120) as c:
        await require_mock(c)
        h, g, p = await ready_user(c, photo())
        r = await c.post("/v1/shoots", headers={**h, "Idempotency-Key": uuid.uuid4().hex}, json={"Apparel_id": g, "preset_id": p, "num_images": IMAGES})
        sid = r.json()["id"]
        for _ in range(600):
            if sql("select 1 from outputs where shoot_id=%s and status='generating'", (sid,)):
                break
            await asyncio.sleep(0.05)
        json.dump({"h": h, "sid": sid}, open(STATE, "w"))
        print("generating")


async def recover_check():
    st = json.load(open(STATE))
    n = sql("update outputs set lease_expires_at = now() - interval '1 minute' where shoot_id=%s and status='generating'", (st["sid"],))
    sql("update shoots set heartbeat_at = now() - interval '1 hour' where id=%s and status='processing'", (st["sid"],))
    check("the kill left images mid-generation", n > 0, f"{n} image(s)")
    async with httpx.AsyncClient(base_url=API, timeout=120) as c:
        t = time.time()
        s = await wait_done(c, st["h"], st["sid"], 400)
        ok = sum(o["status"] in ("ready", "needs_review") for o in s["outputs"])
        check("shoot recovered after a worker kill", s["status"] == "done" and ok == IMAGES, f"{s['status']}, {ok}/{IMAGES} images, {time.time() - t:.0f}s")
        b = await balance(c, st["h"])
        check("credits held once after recovery", b == 20 - IMAGES, b)
    ledger()


def _proc(_):
    from sqlalchemy import text

    from app.db.session import async_engine

    async def go():
        r, ms = Counter(), []

        async def one(i):
            try:
                async with async_engine.connect() as c:
                    for j in range(4):
                        t = time.perf_counter()
                        got = (await c.execute(text(f"select cast(:v as int) + {j}"), {"v": i})).scalar()
                        ms.append((time.perf_counter() - t) * 1000)
                        if got != i + j:
                            r["WRONG"] += 1
                            return
                r["ok"] += 1
            except Exception as x:
                r[type(x).__name__] += 1

        for _ in range(20):
            await asyncio.gather(*(one(i) for i in range(8)))
        await async_engine.dispose()
        return dict(r), ms
    return asyncio.run(go())


def correct():
    total, ms = Counter(), []
    with get_context("spawn").Pool(4) as p:
        for r, m in p.map(_proc, range(4)):
            total.update(r)
            ms += m
    ms.sort()
    check("640/640 correct", total == {"ok": 640}, f"{dict(total)} p50={ms[len(ms) // 2]:.1f} ms p95={ms[int(len(ms) * 0.95)]:.1f} ms")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "flow"
    f = {"flow": flow, "correct": correct, "recover-start": recover_start, "recover-check": recover_check}[what]
    asyncio.run(f()) if asyncio.iscoroutinefunction(f) else f()
    sys.exit(1 if bad else 0)
