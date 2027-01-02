"""ShowPic Dataset v1: the v_generation_record_v1 view (privacy gate, labels, scrubbing) and the exporter
(dedup, garment-grouped splits, immutable version directories). Rows are inserted directly; no AI runs."""

import hashlib
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select, text

from app.ai import fingerprint, prompts
from app.db.models import Apparel, BrandModel, Output, OutputAttempt, Preset, ProviderCall, Shoot, Workspace
from app.db.session import sync_engine, sync_session
from app.scripts import export_dataset as ex

SALT = "test-dataset-salt-0123456789"
TODAY = datetime.now(UTC).date()
SINCE, UNTIL = TODAY - timedelta(days=1), TODAY + timedelta(days=1)


# ---------------------------------------------------------------- fixtures
_created: list[uuid.UUID] = []


@pytest.fixture(autouse=True)
def _cleanup():
    """These outputs point at storage keys with no object behind them: delete them after each test, or maintenance
    tasks that sweep every output (build_previews, the sweeper) trip over them in later test files."""
    yield
    with sync_session() as db:
        db.execute(text("DELETE FROM provider_calls WHERE workspace_id = ANY(:ids)"), {"ids": _created})
        db.execute(text("DELETE FROM workspaces WHERE id = ANY(:ids)"), {"ids": _created})  # cascades
    _created.clear()


def new_workspace(ml_consent: bool = True) -> uuid.UUID:
    with sync_session() as db:
        ws = Workspace(name="dataset-test", ml_consent=ml_consent)
        db.add(ws)
        db.flush()
        _created.append(ws.id)
        return ws.id


def new_garment(ws: uuid.UUID, category: str = "top") -> uuid.UUID:
    with sync_session() as db:
        g = Apparel(workspace_id=ws, name="tee", category=category, status="ready")
        db.add(g)
        db.flush()
        return g.id


def new_brand_model(ws: uuid.UUID, *, consent: bool, house: bool = False) -> uuid.UUID:
    with sync_session() as db:
        bm = BrandModel(workspace_id=ws, name="model", consent_confirmed=consent, is_house=house)
        db.add(bm)
        db.flush()
        return bm.id


def new_shoot(ws, garment=None, brand_model=None, *, ref_mode="inspiration", status="done", tool="photoshoot"):
    with sync_session() as db:
        preset = db.scalar(select(Preset).where(Preset.slug == "studio-white"))
        s = Shoot(
            workspace_id=ws,
            Apparel_id=garment,
            brand_model_id=brand_model,
            preset_id=preset.id,
            preset_snapshot={"slug": preset.slug, "kind": preset.kind, "version": preset.version},
            num_images=4,
            status=status,
            tool=tool,
            model_ref_mode=ref_mode,
            references=[{"key": f"ws/{ws}/uploads/a.png", "role": "pose"}, {"key": "x", "role": "pose"}],
            idempotency_key=str(uuid.uuid4()),
        )
        db.add(s)
        db.flush()
        return s.id


def new_output(ws, shoot, position=0, *, status="ready", **kw) -> uuid.UUID:
    with sync_session() as db:
        o = Output(
            workspace_id=ws,
            shoot_id=shoot,
            position=position,
            status=status,
            image_key=f"ws/{ws}/outputs/{shoot}/{position}.png",
            provider="mock",
            model="mock-image",
            **kw,
        )
        db.add(o)
        db.flush()
        return o.id


def records(ids) -> list[dict]:
    with sync_session() as db:
        return ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=list(ids))


def fake_sha() -> str:
    return hashlib.sha256(uuid.uuid4().bytes).hexdigest()


# ---------------------------------------------------------------- privacy gate
def test_same_person_without_consent_is_not_in_the_view():
    with sync_session() as db:
        before = ex.count_privacy_excluded(db, SINCE, UNTIL)
    ws = new_workspace()
    g = new_garment(ws)
    no_consent = new_brand_model(ws, consent=False)
    consented = new_brand_model(ws, consent=True)
    house = new_brand_model(ws, consent=False, house=True)

    blocked_same_person = new_output(ws, new_shoot(ws, g, no_consent, ref_mode="same_person"))
    blocked_no_model = new_output(ws, new_shoot(ws, g, None, ref_mode="same_person"))  # uploaded person, no record
    blocked_own_model = new_output(ws, new_shoot(ws, g, no_consent, ref_mode="inspiration"))
    blocked_tool = new_output(ws, new_shoot(ws, g, None, tool="change_pose"))
    allowed_consented = new_output(ws, new_shoot(ws, g, consented, ref_mode="same_person"))
    allowed_house = new_output(ws, new_shoot(ws, g, house, ref_mode="inspiration"))

    got = {r["output_id"] for r in records([blocked_same_person, blocked_no_model, blocked_own_model, blocked_tool,
                                             allowed_consented, allowed_house])}  # fmt: skip
    assert got == {str(allowed_consented), str(allowed_house)}

    with sync_session() as db:
        after = ex.count_privacy_excluded(db, SINCE, UNTIL)
    assert after["consent_gate"] - before["consent_gate"] == 3
    assert after["tool_gate"] - before["tool_gate"] == 1


def test_view_never_selects_raw_workspace_ids_or_storage_keys():
    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    oid = new_output(
        ws,
        shoot,
        redo_count=1,
        redo_reasons=[{"reason": "colour", "note": f"see {ws}", "previous_key": f"ws/{ws}/outputs/x.png", "at": "t"}],
        generation_meta={"prompt_version": 3, "references": [f"ws/{ws}/uploads/r.png"], "preview": {"owner": str(ws)}},
    )
    (row,) = records([oid])
    assert row["redo_reasons"] == [{"reason": "colour", "at": "t"}]
    assert row["generation_meta"] == {"prompt_version": 3, "preview": {}}
    assert row["reference_roles"] == ["pose"]  # distinct roles, never the keys
    assert row["reference_count"] == 2
    assert row["workspace_hash"] == hashlib.sha256(f"{ws}{SALT}".encode()).hexdigest()
    blob = json.dumps(row, default=str)
    assert str(ws) not in blob and "ws/" not in blob
    ex.check_no_raw_ids([row], {str(ws)})  # the exporter's own guard agrees

    with pytest.raises(ex.ExportError):
        ex.check_no_raw_ids([{**row, "prompt_text": f"ws/{ws}/outputs/a.png"}], {str(ws)})


def test_view_refuses_to_run_without_the_salt():
    ws = new_workspace()
    oid = new_output(ws, new_shoot(ws, new_garment(ws)))
    q = text(f"SELECT workspace_hash FROM {ex.VIEW} WHERE output_id = :id")
    with sync_session() as db:  # fresh connection: never set
        with pytest.raises(Exception, match="showpic.dataset_salt"):
            db.execute(q, {"id": oid}).all()
    with sync_engine.connect() as conn:  # set, then a later transaction on the same connection reads '': refused
        with conn.begin():
            conn.execute(text("SELECT set_config('showpic.dataset_salt', :s, true)"), {"s": SALT})
            assert conn.execute(q, {"id": oid}).scalar()
        assert conn.execute(text("SELECT current_setting('showpic.dataset_salt', true)")).scalar() == ""
        conn.rollback()
        with pytest.raises(Exception, match="showpic.dataset_salt"), conn.begin():
            conn.execute(q, {"id": oid}).all()


def test_salt_setting_refuses_short_and_placeholder_values():
    from pydantic import ValidationError

    from app.core.config import DatasetSettings

    for bad in ("short", "change-me-48-random-characters"):
        with pytest.raises(ValidationError):
            DatasetSettings(dataset_export_salt=bad)
    assert DatasetSettings(dataset_export_salt="x" * 48).dataset_export_salt == "x" * 48


# ---------------------------------------------------------------- labels
def test_label_precedence():
    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    now = datetime.now(UTC)
    kept_after_redo = new_output(ws, shoot, 0, kept_at=now, redo_count=2)
    redone = new_output(ws, shoot, 1, status="needs_review", redo_count=1)
    failed = new_output(ws, shoot, 2, status="failed")
    review = new_output(ws, shoot, 3, status="needs_review")
    plain = new_output(ws, shoot, 4, status="ready")
    labels = {r["output_id"]: r["label"] for r in records([kept_after_redo, redone, failed, review, plain])}
    assert labels == {
        str(kept_after_redo): "keep",
        str(redone): "redo",
        str(failed): "reject",
        str(review): "reject",
        str(plain): "unlabeled",
    }


def test_nullable_numerics_stay_null():
    ws = new_workspace()
    oid = new_output(ws, new_shoot(ws, new_garment(ws)), qa_score=None)
    (row,) = records([oid])
    assert row["qa_score"] is None
    assert row["shoot_cost_usd"] is None and row["provider_call_count"] == 0  # no provider calls recorded
    assert row["cost_usd"] == 0.0


def test_shoot_economics_from_provider_calls():
    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    with sync_session() as db:
        for ms, cost in ((100, "0.01"), (900, "0.02"), (200, "0.03")):
            db.add(ProviderCall(workspace_id=ws, shoot_id=shoot, task="generate", provider="mock", model="m",
                                latency_ms=ms, cost_usd=Decimal(cost)))  # fmt: skip
    (row,) = records([new_output(ws, shoot, cost_usd=Decimal("0.04"))])
    assert row["provider_call_count"] == 3
    assert row["shoot_latency_ms_p50"] == 200.0
    assert row["shoot_cost_usd"] == pytest.approx(0.06)
    assert row["cost_usd"] == pytest.approx(0.04)
    assert row["shoot_attempts"] == 0


# ---------------------------------------------------------------- splits
def test_outputs_of_one_garment_share_a_split():
    ws = new_workspace()
    ids = []
    garments = [new_garment(ws) for _ in range(12)]
    for g in garments:
        for _ in range(2):  # two shoots per garment, three outputs each
            shoot = new_shoot(ws, g)
            ids += [new_output(ws, shoot, p) for p in range(3)]
    ids.append(new_output(ws, new_shoot(ws, None)))  # garment-less: grouped by shoot
    rows = records(ids)
    ex.assign_splits(rows, SALT)
    ex.check_split_integrity(rows)
    for g in garments:
        assert len({r["split"] for r in rows if r["garment_id"] == str(g)}) == 1

    leaked = [dict(rows[0], split="train"), dict(rows[0], output_id="other", split="test")]
    with pytest.raises(ex.ExportError, match="split leakage"):
        ex.check_split_integrity(leaked)


def test_split_function_is_stable():
    ws = new_workspace()
    ids = [new_output(ws, new_shoot(ws, new_garment(ws))) for _ in range(20)]
    first, second = records(ids), records(ids)
    ex.assign_splits(first, SALT)
    ex.assign_splits(second, SALT)
    assert [(r["output_id"], r["split"]) for r in first] == [(r["output_id"], r["split"]) for r in second]
    # the documented contract, written out
    for r in first:
        bucket = int(hashlib.md5((ex.group_key(r) + SALT).encode()).hexdigest()[:8], 16) % 100
        assert r["split"] == ("train" if bucket < 70 else "val" if bucket < 85 else "test")
    assert ex.split_for("nogarment:abc", SALT) == ex.split_for("nogarment:abc", SALT)


# ---------------------------------------------------------------- dedup
def test_exact_dedup_keeps_one_row_and_counts_the_drop():
    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    sha = fake_sha()
    t0 = datetime.now(UTC) - timedelta(minutes=5)
    first = new_output(ws, shoot, 0, image_sha256=sha, created_at=t0)
    dupe = new_output(ws, shoot, 1, image_sha256=sha, created_at=t0 + timedelta(minutes=1))
    other = new_output(ws, shoot, 2, image_sha256=fake_sha(), created_at=t0 + timedelta(minutes=2))
    kept, stats = ex.dedup(records([first, dupe, other]), "exact")
    assert {r["output_id"] for r in kept} == {str(first), str(other)}  # the earliest of the pair survives
    assert stats["dropped"] == {"exact": 1}
    assert [r["output_id"] for r in kept if r["image_sha256"] == sha] == [str(first)]


def _photo(shift: int = 0, quality: int = 95) -> bytes:
    img = Image.new("RGB", (600, 800), (235, 235, 230))
    d = ImageDraw.Draw(img)
    d.rectangle([120 + shift, 160, 480 + shift, 700], fill=(20, 40, 120))
    d.ellipse([250, 60, 350, 160], fill=(200, 150, 120))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def test_phash_matches_near_duplicates_only():
    sha_a, a = fingerprint.fingerprint(_photo())
    sha_b, b = fingerprint.fingerprint(_photo(quality=60))  # same picture, re-encoded
    _, c = fingerprint.fingerprint(_checker())
    assert sha_a != sha_b
    assert fingerprint.hamming(a, b) <= ex.PHASH_MAX_BITS
    assert fingerprint.hamming(a, c) > ex.PHASH_MAX_BITS
    assert -(2**63) <= a < 2**63  # fits Postgres BIGINT

    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    t0 = datetime.now(UTC) - timedelta(minutes=5)
    ids = [
        new_output(ws, shoot, 0, image_sha256=sha_a, image_phash=a, created_at=t0),
        new_output(ws, shoot, 1, image_sha256=sha_b, image_phash=b, created_at=t0 + timedelta(seconds=1)),
        new_output(ws, shoot, 2, image_sha256=fake_sha(), image_phash=c, created_at=t0 + timedelta(seconds=2)),
    ]
    kept, stats = ex.dedup(records(ids), "phash")
    assert [r["output_id"] for r in kept] == [str(ids[0]), str(ids[2])]
    assert stats["dropped"] == {"exact": 0, "phash": 1}


def test_phash_dedup_stays_within_one_garment():
    """Exact SHA-256 dedup is global; pHash near-duplicates only count within one garment: two garments shot in
    the same pose and scene are not duplicates."""
    sha_a, a = fingerprint.fingerprint(_photo())
    sha_b, b = fingerprint.fingerprint(_photo(quality=60))  # near-identical pHash, different bytes
    assert sha_a != sha_b and fingerprint.hamming(a, b) <= ex.PHASH_MAX_BITS

    ws = new_workspace()
    t0 = datetime.now(UTC) - timedelta(minutes=5)
    garment_1, garment_2 = new_garment(ws), new_garment(ws)
    shoot_1, shoot_2 = new_shoot(ws, garment_1), new_shoot(ws, garment_2)
    # two different garments, near-identical images: both kept
    first = new_output(ws, shoot_1, 0, image_sha256=sha_a, image_phash=a, created_at=t0)
    other_garment = new_output(ws, shoot_2, 0, image_sha256=sha_b, image_phash=b, created_at=t0 + timedelta(seconds=1))
    kept, stats = ex.dedup(records([first, other_garment]), "phash")
    assert {r["output_id"] for r in kept} == {str(first), str(other_garment)}
    assert stats["dropped"] == {"exact": 0, "phash": 0}

    # the same garment again (another shoot of garment 1): the later near-duplicate is dropped
    same_garment = new_output(
        ws, new_shoot(ws, garment_1), 0, image_sha256=fake_sha(), image_phash=b, created_at=t0 + timedelta(seconds=2)
    )
    kept, stats = ex.dedup(records([first, other_garment, same_garment]), "phash")
    assert [r["output_id"] for r in kept] == [str(first), str(other_garment)]
    assert stats["dropped"] == {"exact": 0, "phash": 1}

    # identical bytes are dropped across garments (exact stays global)
    copy = new_output(ws, shoot_2, 1, image_sha256=sha_a, image_phash=a, created_at=t0 + timedelta(seconds=3))
    kept, stats = ex.dedup(records([first, other_garment, copy]), "phash")
    assert str(copy) not in {r["output_id"] for r in kept} and stats["dropped"]["exact"] == 1


def test_resolved_look_falls_back_to_the_shoot_look():
    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    with sync_session() as db:
        db.get(Shoot, shoot).look = {"gender": "any", "skin_tone": "any", "vary_model": True}
    resolved = prompts.resolve_look({"gender": "any", "skin_tone": "any", "vary_model": True}, 1)
    assert resolved["vary_model"] and resolved["gender"] != "any"  # vary_model picked a concrete person
    assert resolved["skin_tone"] == "any"  # vary_model leaves skin tone open
    with_meta = new_output(ws, shoot, 0, image_sha256=fake_sha(), generation_meta={"resolved_look": resolved})
    older = new_output(ws, shoot, 1, image_sha256=fake_sha(), generation_meta={})
    by_id = {r["output_id"]: r for r in records([with_meta, older])}
    assert (by_id[str(with_meta)]["look_source"], by_id[str(with_meta)]["resolved_look"]) == ("image", resolved)
    assert by_id[str(older)]["look_source"] == "shoot"
    assert by_id[str(older)]["resolved_look"] == by_id[str(older)]["look"]

    report = ex.build_bias_report(
        [{**r, "split": "train"} for r in by_id.values()],
        {"dataset_version": "0.1.0", "unit": "output", "created_at": "now"},
    )
    assert report["look_source_rows"] == {"image": 1, "shoot_fallback": 1}
    assert report["dimensions"]["gender"]["overall"][resolved["gender"]]["count"] == 1
    assert prompts.resolve_look({"gender": "woman"}, 0, brand_model=True)["gender"] == "brand_model"
    assert prompts.resolve_look({"gender": "woman"}, 0, flat=True)["region"] == "no_model"


def test_finalized_only_and_manifest_notes(tmp_path, capsys):
    ws = new_workspace()
    done, open_ = new_shoot(ws, new_garment(ws)), new_shoot(ws, new_garment(ws))
    with sync_session() as db:
        db.get(Shoot, done).finalized_at = datetime.now(UTC)
    new_output(ws, done, image_sha256=fake_sha())
    new_output(ws, open_, image_sha256=fake_sha())
    argv = ["--version", "0.1.0", "--since", str(SINCE), "--until", str(UNTIL), "--out", str(tmp_path), "--dry-run"]
    note = "pilot dataset, pipeline validation only, not for training"
    all_rows = ex.run_export(ex.parse_args([*argv, "--note", note]))
    assert all_rows["notes"] == [note] and all_rows["finalized_only"] is False
    assert all_rows["rows_from_unfinalized_shoots"] >= 1
    only = ex.run_export(ex.parse_args([*argv, "--finalized-only"]))
    assert only["finalized_only"] is True and only["notes"] == []
    assert only["row_count"] == all_rows["row_count"] - all_rows["rows_from_unfinalized_shoots"]
    capsys.readouterr()


def _checker() -> bytes:
    img = Image.new("RGB", (600, 800), (255, 255, 255))
    d = ImageDraw.Draw(img)
    for x in range(0, 600, 75):
        for y in range(0, 800, 100):
            if (x // 75 + y // 100) % 2:
                d.rectangle([x, y, x + 75, y + 100], fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- writing
def test_exporter_refuses_to_overwrite_a_version(tmp_path):
    existing = tmp_path / "showpic_v1.0.0"
    existing.mkdir()
    (existing / "records.jsonl").write_text("keep me\n")
    args = ex.parse_args(["--version", "1.0.0", "--since", str(SINCE), "--until", str(UNTIL), "--out", str(tmp_path)])
    with pytest.raises(ex.ExportError, match="immutable"):
        ex.run_export(args)
    assert (existing / "records.jsonl").read_text() == "keep me\n"
    assert ex.main(["--version", "1.0.0", "--since", str(SINCE), "--until", str(UNTIL), "--out", str(tmp_path)]) == 1


def test_export_writes_an_immutable_version(tmp_path):
    ws = new_workspace()
    new_output(ws, new_shoot(ws, new_garment(ws)), image_sha256=fake_sha())
    argv = ["--version", "1.0.0", "--since", str(SINCE), "--until", str(UNTIL), "--out", str(tmp_path)]
    manifest = ex.run_export(ex.parse_args([*argv, "--format", "jsonl", "--dedup", "exact"]))
    target = tmp_path / "showpic_v1.0.0"
    assert sorted(p.name for p in target.iterdir()) == [
        "README.md",
        "bias_report.json",
        "manifest.json",
        "records.jsonl",
    ]
    lines = (target / "records.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == manifest["row_count"] > 0
    rec = json.loads(lines[0])
    assert list(rec) == [n for n, _ in ex.COLUMNS]
    assert "ws/" not in (target / "records.jsonl").read_text(encoding="utf-8")
    saved = json.loads((target / "manifest.json").read_text())
    with sync_session() as db:
        head = ex._alembic_revision(db)
    assert saved["schema_version"] == "v1" and saved["alembic_revision"] == head is not None
    assert sum(saved["split_sizes"].values()) == saved["row_count"]
    assert set(saved["null_counts"]) == {n for n, _ in ex.COLUMNS}
    assert "SHOWPIC_DATASET_V1.md" in (target / "README.md").read_text()
    assert not list(tmp_path.glob(".showpic_v*"))  # no temp directory left behind
    bias = json.loads((target / "bias_report.json").read_text())
    assert bias["row_count"] == saved["row_count"] and set(bias["dimensions"]) == set(ex.BIAS_DIMENSIONS)
    for dim in bias["dimensions"].values():
        assert set(dim["by_split"]) == set(dim["under_5pct"]) - {"overall"} == {"train", "val", "test"}
        assert sum(c["count"] for c in dim["overall"].values()) == saved["row_count"]


# ---------------------------------------------------------------- ML consent
def test_views_require_the_workspace_ml_consent():
    ws = new_workspace(ml_consent=False)
    shoot = new_shoot(ws, new_garment(ws))
    oid = new_output(ws, shoot, image_sha256=fake_sha())
    with sync_session() as db:
        db.add(OutputAttempt(output_id=oid, attempt_no=1, image_key=f"ws/{ws}/a.jpg", outcome="current"))
    with sync_session() as db:
        assert ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=[oid]) == []
        assert ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=[oid], unit="attempt") == []
        before = ex.count_privacy_excluded(db, SINCE, UNTIL)["ml_consent_gate"]
        db.get(Workspace, ws).ml_consent = True
    with sync_session() as db:
        assert len(ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=[oid])) == 1
        assert len(ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=[oid], unit="attempt")) == 1
        assert ex.count_privacy_excluded(db, SINCE, UNTIL)["ml_consent_gate"] == before - 1


def test_bias_report_flags_small_categories():
    rows = [
        {"label": "keep", "garment_category": "top", "split": "train", "look": {"gender": "female"}} for _ in range(19)
    ] + [{"label": "redo", "garment_category": "saree", "split": "test", "look": {}}]
    for r in rows:
        r.update(preset_slug="studio-white", tool="photoshoot", prompt_mode="realistic", brand_model_id=None,
                 model_is_house=None, provider="openai", model_name="m")  # fmt: skip
    report = ex.build_bias_report(rows, {"dataset_version": "1.0.0", "unit": "output", "created_at": "now"})
    cat = report["dimensions"]["garment_category"]
    assert cat["overall"]["saree"] == {"count": 1, "pct": 5.0} and cat["under_5pct"]["overall"] == []
    assert report["dimensions"]["gender"]["overall"]["(none)"]["count"] == 1
    assert cat["by_split"]["val"] == {} and cat["under_5pct"]["test"] == []
    rows.append({**rows[0]})  # 1 of 21 = 4.76 % -> flagged
    report = ex.build_bias_report(rows, {"dataset_version": "1.0.0", "unit": "output", "created_at": "now"})
    assert report["dimensions"]["label"]["under_5pct"]["overall"] == ["redo"]
    assert report["dimensions"]["model_source"]["overall"]["generated"]["pct"] == 100.0


@pytest.mark.asyncio(loop_scope="session")
async def test_only_the_owner_changes_ml_consent(client):
    from app.core.security import hash_password
    from app.db.models import AuditLog, Member, User
    from tests.conftest import signup

    h = await signup(client, f"consent-{uuid.uuid4().hex[:8]}@example.com")
    r = await client.get("/v1/workspace/ml-consent", headers=h)
    assert r.status_code == 200 and r.json()["ml_consent"] is False and r.json()["ml_consent_at"] is None

    r = await client.patch("/v1/workspace/ml-consent", headers=h, json={"ml_consent": True})
    on = r.json()
    assert r.status_code == 200 and on["ml_consent"] is True and on["ml_consent_at"]
    assert on["consent_policy_version"] == on["current_policy_version"]
    me = (await client.get("/v1/auth/me", headers=h)).json()
    ws_id = uuid.UUID(me["workspace_id"])
    _created.append(ws_id)

    with sync_session() as db:  # a non-owner member of the same workspace may read but not change it
        u = User(email=f"member-{uuid.uuid4().hex[:8]}@example.com", password_hash=hash_password("password123"))
        db.add(u)
        db.flush()
        db.add(Member(workspace_id=ws_id, user_id=u.id, role="member"))
        email = u.email
    r = await client.post("/v1/auth/login", json={"email": email, "password": "password123"})
    member_h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get("/v1/workspace/ml-consent", headers=member_h)).json()["ml_consent"] is True
    r = await client.patch("/v1/workspace/ml-consent", headers=member_h, json={"ml_consent": False})
    assert r.status_code == 403

    r = await client.patch("/v1/workspace/ml-consent", headers=h, json={"ml_consent": False})
    assert r.json() == {**on, "ml_consent": False, "ml_consent_at": None, "consent_policy_version": None}
    with sync_session() as db:
        actions = db.scalars(
            select(AuditLog.action).where(AuditLog.workspace_id == ws_id).order_by(AuditLog.created_at)
        ).all()
        assert actions == ["ml_consent_on", "ml_consent_off"]


def test_parquet_export_with_semantic_dedup(tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    t0 = datetime.now(UTC) - timedelta(minutes=5)
    sig = [1.0] + [0.0] * 63
    near = [1.0, 0.05] + [0.0] * 62  # cosine ~0.9988 > 0.97
    far = [0.0, 1.0] + [0.0] * 62
    a = new_output(ws, shoot, 0, signature=sig, created_at=t0)
    b = new_output(ws, shoot, 1, signature=near, created_at=t0 + timedelta(seconds=1))
    c = new_output(ws, shoot, 2, signature=far, created_at=t0 + timedelta(seconds=2), qa_score=None)
    with sync_session() as db:
        kept, stats = ex.dedup(records([a, b, c]), "semantic", db)
    assert [r["output_id"] for r in kept] == [str(a), str(c)]
    assert stats["dropped"]["semantic"] == 1

    argv = ["--version", "2.0.0", "--since", str(SINCE), "--until", str(UNTIL), "--out", str(tmp_path)]
    manifest = ex.run_export(ex.parse_args([*argv, "--dedup", "semantic"]))
    table = pq.read_table(tmp_path / "showpic_v2.0.0" / "records.parquet")
    assert table.num_rows == manifest["row_count"]
    assert table.schema.names == [n for n, _ in ex.COLUMNS]
    rows = {r["output_id"]: r for r in table.to_pylist()}
    assert str(b) not in rows and rows[str(c)]["qa_score"] is None  # NULL stays NULL, never 0
    assert len(rows[str(a)]["signature"]) == 64


def test_stats_only_writes_nothing(tmp_path, capsys):
    argv = ["--version", "3.0.0", "--since", str(SINCE), "--until", str(UNTIL), "--out", str(tmp_path)]
    manifest = ex.run_export(ex.parse_args([*argv, "--stats-only"]))
    assert list(tmp_path.iterdir()) == []
    assert json.loads(capsys.readouterr().out)["row_count"] == manifest["row_count"]
    assert ex.parse_args([*argv, "--dry-run"]).stats_only  # --dry-run is an alias
    printed = (ex.run_export(ex.parse_args([*argv, "--dry-run"])), json.loads(capsys.readouterr().out))[1]
    assert list(tmp_path.iterdir()) == []
    assert printed["bias_report"]["row_count"] == manifest["row_count"]


# ---------------------------------------------------------------- hash backfill
def test_backfill_hashes_stored_images():
    from app.core import storage
    from app.scripts import backfill_image_hashes

    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    data = _photo()
    oid = new_output(ws, shoot)
    with sync_session() as db:
        key = db.get(Output, oid).image_key
    storage.put_bytes(key, data, "image/jpeg")

    backfill_image_hashes.run(batch_size=2, dry_run=True)
    with sync_session() as db:
        assert db.get(Output, oid).image_sha256 is None  # dry run writes nothing

    summary = backfill_image_hashes.run(batch_size=2)
    with sync_session() as db:
        out = db.get(Output, oid)
        assert (out.image_sha256, out.image_phash) == fingerprint.fingerprint(data)
    assert summary["hashed"] >= 1 and summary["missing"] >= 0  # other tests' outputs have no stored object
    # resumable: a second run finds nothing new for this output
    again = backfill_image_hashes.run()
    assert again["hashed"] == 0


def test_backfill_does_not_write_a_stale_hash_after_a_redo(monkeypatch):
    from app.core import storage
    from app.scripts import backfill_image_hashes

    ws = new_workspace()
    oid = new_output(ws, new_shoot(ws, new_garment(ws)))

    real_get = storage.get_bytes

    def get_bytes_then_redo(key):  # a redo replaces this output's image between the read and the update
        if str(ws) not in key:
            return real_get(key)
        with sync_session() as db:
            db.get(Output, oid).image_key = key + ".redo"
        return _photo()

    monkeypatch.setattr(storage, "get_bytes", get_bytes_then_redo)
    summary = backfill_image_hashes.run()
    with sync_session() as db:
        assert db.get(Output, oid).image_sha256 is None
    assert summary["raced"] >= 1


# ---------------------------------------------------------------- attempts (--unit attempt)
def attempts_of(oid) -> list[OutputAttempt]:
    with sync_session() as db:
        return db.scalars(
            select(OutputAttempt).where(OutputAttempt.output_id == oid).order_by(OutputAttempt.attempt_no)
        ).all()


@pytest.mark.asyncio(loop_scope="session")
async def test_redo_keeps_the_rejected_image_as_an_attempt(client):
    from tests.test_cleaning import make_shoot

    h, shoot, usable = await make_shoot(client, n=2)
    oid = usable[0]["id"]
    (first,) = attempts_of(oid)
    assert (first.attempt_no, first.outcome, first.redo_reason) == (1, "current", None)
    assert first.image_sha256 and first.prompt and first.timings["generate_ms"] >= 0
    with sync_session() as db:  # the pipeline records the look it used for this image
        assert "gender" in db.get(Output, uuid.UUID(oid)).generation_meta["resolved_look"]

    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{oid}/redo", headers=h, json={"reason": "colour"})
    assert r.status_code == 200, r.text
    replaced, current = attempts_of(oid)
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(oid))
    assert (replaced.attempt_no, replaced.outcome, replaced.redo_reason) == (1, "replaced_by_redo", "colour")
    assert replaced.image_key == out.redo_reasons[0]["previous_key"] != out.image_key
    assert (current.attempt_no, current.outcome, current.image_key) == (2, "current", out.image_key)
    assert current.image_sha256 == out.image_sha256

    # a new workspace has not opted in: neither view has its images until the owner turns ML consent on
    with sync_session() as db:
        assert ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=[uuid.UUID(oid)], unit="attempt") == []
        assert ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=[uuid.UUID(oid)]) == []
    r = await client.patch("/v1/workspace/ml-consent", headers=h, json={"ml_consent": True})
    assert r.status_code == 200 and r.json()["ml_consent"] is True, r.text

    # the attempt export holds the rejected image, labelled with the reason, beside the current one
    with sync_session() as db:
        rows = ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=[uuid.UUID(oid)], unit="attempt")
    labels = {r["attempt_no"]: (r["label"], r["outcome"], r["image_sha256"]) for r in rows}
    assert labels[1] == ("rejected_by_redo:colour", "replaced_by_redo", replaced.image_sha256)
    assert labels[2][1] == "current" and labels[2][0] != "rejected_by_redo:colour"
    assert {r["output_status"] for r in rows if r["outcome"] == "replaced_by_redo"} == {None}
    assert {r["attempt_no"]: r["look_source"] for r in rows} == {1: "shoot", 2: "image"}
    with sync_session() as db:
        ex.check_no_raw_ids(rows, ex._workspace_ids(db), "attempt_id")  # the leak check passes


def test_attempt_export_groups_by_garment_and_passes_the_leak_check(tmp_path):
    ws = new_workspace()
    garments = [new_garment(ws) for _ in range(10)]
    oids = []
    for g in garments:
        shoot = new_shoot(ws, g)
        for p in range(2):
            oid = new_output(ws, shoot, p, image_sha256=fake_sha())
            with sync_session() as db:  # two attempts per slot: one replaced by a redo, one current
                db.add(
                    OutputAttempt(
                        output_id=oid,
                        attempt_no=1,
                        image_key=f"ws/{ws}/outputs/old-{p}.png",
                        image_sha256=fake_sha(),
                        outcome="replaced_by_redo",
                        redo_reason="fit",
                    )
                )
                db.add(OutputAttempt(output_id=oid, attempt_no=2, image_key=f"ws/{ws}/outputs/{p}.png",
                                     image_sha256=fake_sha(), outcome="current"))  # fmt: skip
            oids.append(oid)
    with sync_session() as db:
        rows = ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=oids, unit="attempt")
        ws_ids = ex._workspace_ids(db)
    assert len(rows) == 40
    assert sum(r["label"] == "rejected_by_redo:fit" for r in rows) == 20
    ex.assign_splits(rows, SALT)
    ex.check_split_integrity(rows)
    for g in garments:
        assert len({r["split"] for r in rows if r["garment_id"] == str(g)}) == 1
    ex.check_no_raw_ids(rows, ws_ids, "attempt_id")
    assert str(ws) not in json.dumps(rows, default=str)

    argv = ["--version", "1.0.0", "--since", str(SINCE), "--until", str(UNTIL), "--out", str(tmp_path)]
    manifest = ex.run_export(ex.parse_args([*argv, "--unit", "attempt", "--format", "jsonl"]))
    target = tmp_path / "showpic_v1.0.0-attempts"
    lines = (target / "records.jsonl").read_text(encoding="utf-8").splitlines()
    assert manifest["unit"] == "attempt" and manifest["source_view"] == "v_generation_attempt_v1"
    assert len(lines) == manifest["row_count"] >= 40
    assert list(json.loads(lines[0])) == [n for n, _ in ex.ATTEMPT_COLUMNS]
    assert "ws/" not in (target / "records.jsonl").read_text(encoding="utf-8")
    with pytest.raises(SystemExit):  # attempts have no signature: no semantic tier
        ex.parse_args([*argv, "--unit", "attempt", "--dedup", "semantic"])


def test_exact_dedup_on_attempts():
    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    sha = fake_sha()
    oid = new_output(ws, shoot)
    t0 = datetime.now(UTC) - timedelta(minutes=5)
    with sync_session() as db:  # a redo that produced byte-identical output
        db.add(OutputAttempt(output_id=oid, attempt_no=1, image_key="k1", image_sha256=sha, created_at=t0,
                             outcome="replaced_by_redo", redo_reason="pose"))  # fmt: skip
        db.add(OutputAttempt(output_id=oid, attempt_no=2, image_key="k2", image_sha256=sha, outcome="current"))
    with sync_session() as db:
        rows = ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=[oid], unit="attempt")
    kept, stats = ex.dedup(rows, "phash", id_col="attempt_id")
    assert [r["attempt_no"] for r in kept] == [1] and stats["dropped"]["exact"] == 1


def test_backfill_attempts_from_outputs_and_redo_history():
    from app.core import storage
    from app.scripts import backfill_output_attempts

    ws = new_workspace()
    shoot = new_shoot(ws, new_garment(ws))
    old_key, gone_key = f"ws/{ws}/outputs/{shoot}/0-old.png", f"ws/{ws}/outputs/{shoot}/0-gone.png"
    storage.put_bytes(old_key, _photo(quality=70), "image/jpeg")
    history = [
        {"reason": "fit", "previous_key": gone_key, "at": "2026-12-01T10:00:00+00:00"},  # deleted since
        {"reason": "colour", "previous_key": old_key, "at": "2026-12-02T10:00:00+00:00"},
    ]
    oid = new_output(ws, shoot, redo_count=2, redo_reasons=history, image_sha256=fake_sha(), image_phash=7,
                     qa_score=Decimal("0.9"), prompt="p", attempt_nonce=5, cost_usd=Decimal("0.3"))  # fmt: skip

    dry = backfill_output_attempts.run(dry_run=True)
    assert attempts_of(oid) == [] and dry["replaced_missing"] >= 1
    summary = backfill_output_attempts.run()
    rows = attempts_of(oid)
    assert [(a.attempt_no, a.outcome, a.redo_reason) for a in rows] == [
        (2, "replaced_by_redo", "colour"),  # attempt 1's image is gone: a gap, never an invented row
        (3, "current", None),
    ]
    assert rows[0].image_sha256 == fingerprint.fingerprint(_photo(quality=70))[0]
    assert rows[0].created_at == datetime(2026, 12, 1, 10, tzinfo=UTC)  # made when redo 1 was asked for
    assert (rows[1].attempt_nonce, rows[1].prompt, rows[1].cost_usd) == (5, "p", None)  # cost spans all attempts: unknown
    assert summary["replaced_missing"] >= 1 and summary["current"] >= 1
    backfill_output_attempts.run()  # resumable: a second run leaves this output alone
    assert len(attempts_of(oid)) == 2


# ---------------------------------------------------------------- --include-generated-tool-inputs
def new_tool_shoot(ws, garment, *, tool="change_pose", source_output=None, uploaded=False, params=None):
    with sync_session() as db:
        preset = db.scalar(select(Preset).where(Preset.slug == "studio-white"))
        s = Shoot(
            workspace_id=ws,
            Apparel_id=garment,
            preset_id=preset.id,  # tool runs point at studio-white only to satisfy the FK
            preset_snapshot={
                "slug": tool,
                "uploaded": uploaded,
                "source_output_id": str(source_output) if source_output else None,
            },  # fmt: skip
            params=params or {"pose": "walking", "pose_reference_key": f"ws/{ws}/uploads/legacy.png"},
            num_images=1,
            status="done",
            tool=tool,
            source_keys=[f"ws/{ws}/uploads/photo.png"] if uploaded else [],
            idempotency_key=str(uuid.uuid4()),
        )
        db.add(s)
        db.flush()
        return s.id


def test_tool_runs_only_on_generated_inputs_and_only_when_asked(tmp_path):
    ws = new_workspace()
    g = new_garment(ws)
    root_shoot = new_shoot(ws, g)
    root = new_output(ws, root_shoot, image_sha256=fake_sha())
    on_generated = new_output(ws, new_tool_shoot(ws, g, source_output=root), image_sha256=fake_sha())
    chained = new_output(ws, new_tool_shoot(ws, g, tool="enhance_image", source_output=on_generated))
    on_upload = new_output(ws, new_tool_shoot(ws, None, uploaded=True))
    on_garment_photo = new_output(ws, new_tool_shoot(ws, g))  # no source output: the garment photo itself
    no_consent = new_brand_model(ws, consent=False)
    blocked_root = new_output(ws, new_shoot(ws, g, no_consent, ref_mode="same_person"))
    on_blocked = new_output(ws, new_tool_shoot(ws, g, source_output=blocked_root))
    ids = [root, on_generated, chained, on_upload, on_garment_photo, blocked_root, on_blocked]

    def ids_of(include_tools):
        with sync_session() as db:
            return {r["output_id"]: r for r in ex.fetch_records(db, SINCE, UNTIL, SALT, output_ids=ids,
                                                                  include_tools=include_tools)}  # fmt: skip

    assert set(ids_of(False)) == {str(root)}  # off (default): photoshoots only
    on = ids_of(True)
    assert set(on) == {str(root), str(on_generated), str(chained)}  # never uploads, garment photos, blocked roots
    tool_row = on[str(on_generated)]
    assert tool_row["tool"] == "change_pose" and tool_row["tool_params"] == {"pose": "walking"}  # legacy key scrubbed
    assert tool_row["preset_slug"] is None and tool_row["preset_kind"] is None  # not studio-white
    assert on[str(chained)]["root_shoot_id"] == str(root_shoot) == on[str(root)]["root_shoot_id"]
    rows = list(on.values())
    ex.assign_splits(rows, SALT)
    assert len({r["split"] for r in rows}) == 1  # derived images stay with their source garment
    assert on[str(root)]["tool_params"] is None

    argv = ["--since", str(SINCE), "--until", str(UNTIL), "--out", str(tmp_path), "--format", "jsonl"]
    off = ex.run_export(ex.parse_args(["--version", "1.0.0", *argv]))
    with_tools = ex.run_export(ex.parse_args(["--version", "1.1.0", *argv, "--include-generated-tool-inputs"]))
    assert off["include_generated_tool_inputs"] is False and "change_pose" not in off["tool_distribution"]
    assert off["privacy_gate_excluded_rows"]["generated_tool_rows_not_requested"] >= 2
    assert with_tools["tool_distribution"]["change_pose"] >= 1
    assert with_tools["row_count"] - off["row_count"] >= 2
    exported = (tmp_path / "showpic_v1.1.0" / "records.jsonl").read_text(encoding="utf-8")
    assert str(on_upload) not in exported and str(on_blocked) not in exported and "ws/" not in exported
