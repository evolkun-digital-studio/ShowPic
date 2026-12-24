"""The style library: every entry validates, and who may see it.

The library is ShowPic's own editorial material. Site admins manage it; a customer sees which looks exist and
nothing about how they are shot. test_style_library_private.py covers the other half of that: the photos are
never copied into apps/web/public, where Next.js would serve them to anyone.
"""

import uuid

import pytest

from app.ai import prompts
from app.ai import style_library as sl
from app.ai.providers.mock import MockProvider
from app.core.config import settings
from app.db.models import Output
from app.db.session import sync_session
from tests.conftest import signup
from tests.test_flow import ready_Apparel

# only the HTTP tests are async; marking the whole module would warn on every sync test
async_test = pytest.mark.asyncio(loop_scope="session")

PHOTOGRAPHY_ONLY_KEYS = ("photography", "framing", "angle", "setting", "light", "file", "subject_gender")


async def admin_headers(client, monkeypatch) -> dict:
    headers = await signup(client, f"libadmin-{uuid.uuid4().hex[:8]}@example.com")
    me = (await client.get("/v1/auth/me", headers=headers)).json()
    monkeypatch.setattr(settings, "site_admin_user_ids", me["user_id"])
    return headers


# ---------------------------------------------------------------- schema
def test_every_entry_validates():
    entries = sl.load_library()
    assert entries, "the library is empty"
    for entry in entries:
        sl.validate_entry(entry)  # raises LibraryError naming the entry and the problem


def test_subject_gender_is_one_of_the_allowed_values():
    for entry in sl.load_library():
        assert entry["subject_gender"] in sl.SUBJECT_GENDERS, entry["id"]


def test_pose_gendered_is_a_boolean_on_every_entry():
    for entry in sl.load_library():
        assert isinstance(entry["photography"]["pose_gendered"], bool), entry["id"]


def test_an_entry_missing_subject_gender_is_rejected():
    entry = {k: v for k, v in sl.load_library()[0].items() if k != "subject_gender"}
    with pytest.raises(sl.LibraryError, match="missing keys"):
        sl.validate_entry(entry)


def test_an_unknown_subject_gender_is_rejected():
    entry = dict(sl.load_library()[0], subject_gender="female")
    with pytest.raises(sl.LibraryError, match="subject_gender"):
        sl.validate_entry(entry)


# ---------------------------------------------------------------- pose adapts to the chosen gender
def _entry(gender: str, gendered: bool) -> dict:
    base = dict(sl.load_library()[0])
    base["subject_gender"] = gender
    base["photography"] = dict(base["photography"], pose=".", pose_gendered=gendered)
    return base


@pytest.mark.parametrize(
    ("ref", "gendered", "chosen", "expected"),
    [
        ("woman", True, "woman", "exact"),  # same gender: copy the pose
        ("woman", True, "man", "adapted"),  # different gender AND a gendered pose: restage it
        ("woman", False, "man", "exact"),  # different gender, neutral pose: it transfers as it is
        ("woman", True, "any", "exact"),  # customer left gender open: nothing to adapt to
        ("woman", True, None, "exact"),  # brand model sets the person
        ("androgynous", True, "man", "exact"),  # the reference suits any gender
        ("none", True, "man", "exact"),  # no person in the reference
        ("man", True, "woman", "adapted"),
    ],
)
def test_pose_mode(ref, gendered, chosen, expected):
    assert prompts.pose_mode(_entry(ref, gendered), chosen) == expected


def test_an_exact_pose_line_quotes_the_reference_pose():
    entry = _entry("woman", True)
    entry["photography"]["pose"] = "Hands behind the head."
    line = prompts.pose_line(entry, "woman", "match the style reference exactly")
    assert line.startswith("POSE (match")
    assert "Hands behind the head." in line
    assert "adapt" not in line


def test_an_adapted_pose_line_names_both_genders_and_forbids_copying():
    entry = _entry("woman", True)
    line = prompts.pose_line(entry, "man", "match the style reference exactly")
    assert "woman" in line and "man" in line
    assert "Do not copy the reference's pose literally." in line


def test_pick_reference_prefers_an_entry_showing_the_chosen_gender():
    """Adapting a pose is a fallback; a reference that already shows the right person is better."""
    genders = {e["subject_gender"] for e in sl.load_library()}
    if not {"woman", "man"} <= genders:
        pytest.skip("library has no entry for both genders")
    for gender in ("woman", "man"):
        picked = [
            sl.pick_reference({"kind": "lifestyle"}, None, seed, gender=gender)["subject_gender"]
            for seed in range(12)
        ]
        assert all(g in (gender, "androgynous", "none") for g in picked), picked


# ---------------------------------------------------------------- who may see it
@async_test
async def test_a_customer_sees_names_only(client, monkeypatch):
    monkeypatch.setattr(settings, "site_admin_user_ids", "")
    headers = await signup(client, f"cust-{uuid.uuid4().hex[:8]}@example.com")
    r = await client.get("/v1/style-library", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body, "no entries returned"
    for item in body:
        assert set(item) == {"id", "name"}, item
        for leaked in PHOTOGRAPHY_ONLY_KEYS:
            assert leaked not in item


@async_test
async def test_a_customer_cannot_fetch_a_reference_photo(client, monkeypatch):
    monkeypatch.setattr(settings, "site_admin_user_ids", "")
    headers = await signup(client, f"cust-{uuid.uuid4().hex[:8]}@example.com")
    entry_id = sl.load_library()[0]["id"]
    r = await client.get(f"/v1/admin/style-library/{entry_id}/image", headers=headers)
    assert r.status_code == 403, r.text


@async_test
async def test_a_site_admin_sees_the_whole_entry_and_the_photo(client, monkeypatch):
    headers = await admin_headers(client, monkeypatch)
    r = await client.get("/v1/style-library", headers=headers)
    assert r.status_code == 200, r.text
    first = r.json()[0]
    for key in PHOTOGRAPHY_ONLY_KEYS:
        assert key in first, key
    assert first["photography"]["pose"]

    img = await client.get(f"/v1/admin/style-library/{first['id']}/image", headers=headers)
    assert img.status_code == 200, img.text
    assert img.headers["content-type"].startswith("image/")
    assert len(img.content) > 1000


@async_test
async def test_an_unknown_entry_id_is_404_not_a_file_read(client, monkeypatch):
    headers = await admin_headers(client, monkeypatch)
    r = await client.get("/v1/admin/style-library/..%2F..%2Fconfig/image", headers=headers)
    assert r.status_code == 404, r.text


# ---------------------------------------------------------------- what a shoot sends (restored from ref/newidea)
@pytest.fixture
def provider_spy(monkeypatch):
    calls = []
    original = MockProvider.generate

    def spy(self, req):
        calls.append(req)
        return original(self, req)

    monkeypatch.setattr(MockProvider, "generate", spy)
    return calls


def _realism_free(prompt: str) -> bool:
    return prompts.ANATOMY_RULES not in prompt and prompts.LEGACY_REALISM_RULES not in prompt


@async_test
async def test_shoots_send_one_style_reference_and_flat_lays_none(client, provider_spy):
    h = await signup(client, f"style-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}

    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"style-onmodel-{uuid.uuid4().hex}"},
        json={"Apparel_id": g["id"], "preset_id": presets["street-lifestyle"]["id"], "num_images": 2},
    )
    assert r.status_code == 201, r.text
    s = r.json()
    pngs = [sl.library_png(e) for e in sl.load_library()]
    assert provider_spy
    for req in provider_spy:
        assert sum(ref in pngs for ref in req.reference_pngs) == 1
        assert "Do NOT copy the person" in req.prompt
    with sync_session() as db:
        outs = [db.get(Output, uuid.UUID(o["id"])) for o in s["outputs"]]
        ids = [o.generation_meta["style_reference"] for o in outs]
        assert all(sl.get_entry(i) for i in ids) and ids[0] != ids[1]
        assert all(o.generation_meta["input_images"] == ["PRODUCT", "STYLE REFERENCE"] for o in outs)

    # a redo keeps the same library entry
    provider_spy.clear()
    out = s["outputs"][0]
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{out['id']}/redo", headers=h, json={"reason": "pose"})
    assert r.status_code == 200, r.text
    expected = sl.library_png(ids[0])
    assert provider_spy and all(expected in req.reference_pngs for req in provider_spy)
    with sync_session() as db:
        assert db.get(Output, uuid.UUID(out["id"])).generation_meta["style_reference"] == ids[0]

    # flat lays send no style reference and no person-realism rules ("Keep realism rules out of flat lays")
    provider_spy.clear()
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"style-flatlay-{uuid.uuid4().hex}"},
        json={"Apparel_id": g["id"], "preset_id": presets["flatlay-linen"]["id"], "num_images": 1},
    )
    assert r.status_code == 201, r.text
    assert provider_spy and all(req.reference_pngs == [] for req in provider_spy)
    assert all("STYLE REFERENCE" not in req.prompt for req in provider_spy)
    assert all(_realism_free(req.prompt) for req in provider_spy)
    with sync_session() as db:
        flat = db.get(Output, uuid.UUID(r.json()["outputs"][0]["id"]))
        assert flat.generation_meta["style_reference"] is None
