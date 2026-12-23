"""The style library: every entry validates, and who may see it.

The library is ShowPic's own editorial material. Site admins manage it; a customer sees which looks exist and
nothing about how they are shot. test_style_library_private.py covers the other half of that: the photos are
never copied into apps/web/public, where Next.js would serve them to anyone.
"""

import uuid

import pytest

from app.ai import prompts
from app.ai import style_library as sl
from app.core.config import settings
from tests.conftest import signup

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
