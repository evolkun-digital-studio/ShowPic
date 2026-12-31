"""The style library: every entry validates, and who may see it.

The library is ShowPic's own editorial material. Site admins manage it; a customer sees which looks exist and
nothing about how they are shot. test_style_library_private.py covers the other half of that: the photos are
never copied into apps/web/public, where Next.js would serve them to anyone.
"""

import io
import copy
import json
import uuid

import pytest
from PIL import Image

from app.ai import prompts
from app.ai import style_library as sl
from app.core.config import settings
from tests.conftest import signup, admin_headers as site_admin_headers

# only the HTTP tests are async; marking the whole module would warn on every sync test
async_test = pytest.mark.asyncio(loop_scope="session")

PHOTOGRAPHY_ONLY_KEYS = ("photography", "framing", "angle", "setting", "light", "file")
# Everything a signed-in customer may see of an entry: which look it is, who is in it, and a downscaled preview
# of the photograph they are choosing. Anything else about how the photo was made stays admin-only.
CUSTOMER_KEYS = {"id", "name", "subject_gender", "preview_url"}


def test_a_running_worker_observes_metadata_photo_and_retirement():
    import subprocess
    import sys
    from app.core import storage
    from app.db.models import StyleLibraryEntry
    from app.db.session import sync_session
    from tests.conftest import Apparel_photo
    entry = copy.deepcopy(sl._data()["entries"][0])
    entry["id"] = f"worker_{uuid.uuid4().hex[:10]}"
    key = f"style-library/{uuid.uuid4()}.jpg"
    new_key = f"style-library/{uuid.uuid4()}.jpg"
    storage.put_bytes(key, Apparel_photo(), "image/jpeg")
    storage.put_bytes(new_key, Apparel_photo(colour=(200, 0, 0)), "image/jpeg")
    entry["file"] = key
    with sync_session() as db:
        db.add(StyleLibraryEntry(id=entry["id"], metadata_json=entry, photo_key=key))
    script = """
import hashlib, json, sys
from app.ai import style_library as sl
key = sys.argv[1]
before = hashlib.sha256(sl.library_png(key)).hexdigest()
sl.preview_webp(key)
print('ready', flush=True)
input()
print(json.dumps({'entry': sl.get_entry(key), 'changed': before != hashlib.sha256(sl.library_png(key)).hexdigest(),
                  'offered': key in {e['id'] for e in sl.load_library()}}), flush=True)
"""
    worker = subprocess.Popen([sys.executable, "-c", script, entry["id"]], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert worker.stdout.readline().strip() == "ready"
        entry["photography"]["lens_mm"] = 51
        entry["file"] = new_key
        with sync_session() as db:
            row = db.get(StyleLibraryEntry, entry["id"])
            row.metadata_json, row.photo_key, row.retired = entry, new_key, True
        stdout, stderr = worker.communicate("read\n", timeout=30)
        assert worker.returncode == 0, stderr
        seen = json.loads(stdout)
        assert seen["entry"]["photography"]["lens_mm"] == 51
        assert seen["changed"] and not seen["offered"]
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.communicate()


@async_test
async def test_runtime_entry_lifecycle(client, monkeypatch):
    from app.core import storage
    from app.locked import preflight
    from tests.conftest import Apparel_photo
    headers = await admin_headers(client, monkeypatch)
    customer = await signup(client, f"library-customer-{uuid.uuid4().hex[:8]}@example.com")
    entry = copy.deepcopy(sl._data()["entries"][0])
    entry["id"] = f"runtime_{uuid.uuid4().hex[:10]}"
    assert sl.get_entry(entry["id"]) is None  # prime the already-running process before creation
    entry["subject"]["hair"] = ""
    bad = await client.post("/v1/admin/style-library", headers=headers,
                            data={"metadata": json.dumps(entry)}, files={"file": ("photo.jpg", Apparel_photo(), "image/jpeg")})
    assert bad.status_code == 422, bad.text
    assert bad.json()["error"]["details"]["errors"][0]["loc"] == ["body", "subject", "hair"]
    entry["subject"]["hair"] = "short hair"
    r = await client.post("/v1/admin/style-library", headers=headers,
                          data={"metadata": json.dumps(entry)}, files={"file": ("photo.jpg", Apparel_photo(), "image/jpeg")})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["subject"] == entry["subject"]
    assert created["file"].startswith("style-library/")
    assert storage.head(created["file"])
    live = sl.get_entry(entry["id"])
    assert live and preflight.decide("shirt", {"view": "back"}, live).compatible
    listing = (await client.get("/v1/style-library", headers=customer)).json()
    public = next(e for e in listing if e["id"] == entry["id"])
    assert set(public) == CUSTOMER_KEYS
    preview = await client.get(public["preview_url"], headers=customer)
    assert preview.status_code == 200
    with Image.open(io.BytesIO(preview.content)) as img:
        assert max(img.size) <= sl.PREVIEW_MAX_SIDE
    photo = await client.get(created["image_url"], headers=customer)
    assert photo.status_code == 403
    photo = await client.get(created["image_url"], headers=headers)
    with Image.open(io.BytesIO(photo.content)) as img:
        assert max(img.size) == 1600
    metadata = {k: created[k] for k in sl.ENTRY_KEYS}
    metadata["photography"]["lens_mm"] = 301
    bad = await client.put(f"/v1/admin/style-library/{entry['id']}", headers=headers, json=metadata)
    assert bad.status_code == 422 and "photography.lens_mm" in bad.text
    metadata["photography"]["lens_mm"] = 50
    saved = await client.put(f"/v1/admin/style-library/{entry['id']}", headers=headers, json=metadata)
    assert saved.status_code == 200, saved.text
    assert sl.get_entry(entry["id"])["photography"]["lens_mm"] == 50
    old_preview = preview.content
    replaced = await client.put(f"/v1/admin/style-library/{entry['id']}/image", headers=headers,
                                files={"file": ("new.jpg", Apparel_photo(colour=(200, 20, 20)), "image/jpeg")})
    assert replaced.status_code == 200, replaced.text
    assert sl.preview_webp(entry["id"]) != old_preview  # no stale image cache
    retired = await client.delete(f"/v1/admin/style-library/{entry['id']}", headers=headers)
    assert retired.status_code == 200
    assert entry["id"] not in {e["id"] for e in sl.load_library()}
    assert sl.get_entry(entry["id"])  # queued shoots and redos can still resolve it
    assert sl.library_png(entry["id"])
    full = (await client.get("/v1/admin/style-library", headers=headers)).json()
    assert next(e for e in full if e["id"] == entry["id"])["retired"] is True


async def admin_headers(client, monkeypatch) -> dict:
    return await site_admin_headers(client)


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
async def test_a_customer_sees_the_name_gender_and_preview_and_nothing_else(client, monkeypatch):
    monkeypatch.setattr(settings, "site_admin_user_ids", "")
    headers = await signup(client, f"cust-{uuid.uuid4().hex[:8]}@example.com")
    r = await client.get("/v1/style-library", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body, "no entries returned"
    for item in body:
        assert set(item) == CUSTOMER_KEYS, item
        for leaked in PHOTOGRAPHY_ONLY_KEYS:
            assert leaked not in item


@async_test
async def test_a_customer_can_fetch_a_preview(client, monkeypatch):
    monkeypatch.setattr(settings, "site_admin_user_ids", "")
    headers = await signup(client, f"cust-{uuid.uuid4().hex[:8]}@example.com")
    entry_id = sl.load_library()[0]["id"]
    r = await client.get(f"/v1/style-library/{entry_id}/preview", headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/webp"
    assert "noindex" in r.headers.get("x-robots-tag", "")


def test_the_preview_is_downscaled_and_smaller_than_the_original():
    """What the picker serves can never stand in for the editorial asset."""
    entry = sl.load_library()[0]
    preview = sl.preview_webp(entry)
    with Image.open(io.BytesIO(preview)) as img:
        assert img.format == "WEBP"
        assert max(img.size) <= sl.PREVIEW_MAX_SIDE
    with Image.open(sl.IMAGES_DIR / entry["file"]) as original:
        assert max(img.size) <= max(original.size)
    assert len(preview) < (sl.IMAGES_DIR / entry["file"]).stat().st_size


def test_a_preview_is_built_once_per_photo(monkeypatch):
    entry = sl.load_library()[0]
    sl._preview_webp.cache_clear()
    reads = []
    original = sl.original_photo
    monkeypatch.setattr(sl, "original_photo", lambda e: reads.append(e["file"]) or original(e))
    assert sl.preview_webp(entry) == sl.preview_webp(entry["id"])
    assert reads == [entry["file"]]


@async_test
async def test_slow_previews_block_neither_the_server_nor_the_database_pool(client, monkeypatch):
    """The picker loads every preview at once. That used to hold the event loop and the pooled connections until the
    health check timed out, so `docker compose up` reported the api as unhealthy."""
    import asyncio
    import time

    from app.db.session import async_engine

    headers = await signup(client, f"cust-{uuid.uuid4().hex[:8]}@example.com")
    entry_id = sl.load_library()[0]["id"]
    monkeypatch.setattr(sl, "preview_webp", lambda entry: time.sleep(1.5) or b"webp")
    previews = [asyncio.create_task(client.get(f"/v1/style-library/{entry_id}/preview", headers=headers))
                for _ in range(4)]
    await asyncio.sleep(0.8)  # all four are past the auth check, two are building
    assert async_engine.pool.checkedout() == 0
    start = time.perf_counter()
    assert (await client.get("/healthz")).status_code == 200
    assert time.perf_counter() - start < 1
    assert not any(t.done() for t in previews)
    assert [r.status_code for r in await asyncio.gather(*previews)] == [200] * 4


@async_test
async def test_a_preview_needs_a_session(client):
    entry_id = sl.load_library()[0]["id"]
    r = await client.get(f"/v1/style-library/{entry_id}/preview")
    assert r.status_code == 401, r.text


@async_test
async def test_batch_previews_require_auth_and_skip_missing_entries(client):
    from base64 import b64decode

    ids = [entry["id"] for entry in sl.load_library()[:2]]
    params = [("ids", entry_id) for entry_id in [*ids, ids[0], "unknown"]]
    url = "/v1/style-library/previews"
    assert (await client.get(url, params=params)).status_code == 401
    headers = await signup(client, f"cust-{uuid.uuid4().hex[:8]}@example.com")
    batch = await client.get(url, headers=headers, params=params)
    assert batch.status_code == 200, batch.text
    assert set(batch.json()) == set(ids)
    for entry_id, image in batch.json().items():
        assert b64decode(image) == sl.preview_webp(entry_id)
    assert (await client.get(url, headers=headers, params=[("ids", ids[0])] * 9)).status_code == 422


@async_test
async def test_an_unknown_entry_has_no_preview(client, monkeypatch):
    """entry_id is matched against the library, so it can never name a file of the caller's choosing."""
    monkeypatch.setattr(settings, "site_admin_user_ids", "")
    headers = await signup(client, f"cust-{uuid.uuid4().hex[:8]}@example.com")
    r = await client.get("/v1/style-library/..%2F..%2Fetc%2Fpasswd/preview", headers=headers)
    assert r.status_code in (400, 404), r.text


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
    r = await client.get("/v1/admin/style-library", headers=headers)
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


# ---------------------------------------------------------------- subject: hair, styling, background
GARAGE = "garage"  # strict entry, a man, pose_gendered false
MATCH_RULE_FACE = "a different adult model with a different face"
NO_LOGO_RULE = "Do NOT copy any clothing, logo, text or print from it."
SUBJECT_PREFIXES = ("SUBJECT (", "STYLING (", "BACKGROUND (")


def _look(**fields) -> dict:
    return prompts._resolve_look(fields, 0)


def _prompt(entry: dict, strength: str = "match", copy_look: bool = False, brand_model=None, **look) -> str:
    return prompts.build_prompt(
        {"kind": "lifestyle", "prompt_template": "A street."},
        {"category": "tee"},
        brand_model,
        look=look,
        image_labels=[prompts.PRODUCT, prompts.STYLE_REFERENCE],
        style={"guide": sl.style_guide(), "entry": entry},
        style_strength=strength,
        copy_look=copy_look,
    )


def _line(prompt: str, prefix: str) -> tuple[int, str]:
    lines = prompt.split("\n")
    found = [(i, ln) for i, ln in enumerate(lines) if ln.startswith(prefix)]
    assert len(found) == 1, (prefix, found)
    return found[0]


def test_every_entry_has_a_complete_subject_block():
    for entry in sl.load_library():
        assert set(entry["subject"]) == set(sl.SUBJECT_KEYS), entry["id"]
        for key, value in entry["subject"].items():
            assert isinstance(value, str) and value.strip(), (entry["id"], key)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (lambda s: s.update(hair=None), "subject.hair must be non-empty text"),
        (lambda s: s.update(props="  "), "subject.props must be non-empty text"),
        (lambda s: s.pop("gaze"), "missing subject keys"),
        (lambda s: s.update(face="copied"), "unknown subject keys"),
    ],
)
def test_a_bad_subject_block_is_rejected(change, match):
    entry = dict(sl.load_library()[0])
    entry["subject"] = dict(entry["subject"])
    change(entry["subject"])
    with pytest.raises(sl.LibraryError, match=match):
        sl.validate_entry(entry)


def test_an_entry_without_a_subject_block_is_rejected():
    entry = {k: v for k, v in sl.load_library()[0].items() if k != "subject"}
    with pytest.raises(sl.LibraryError, match="missing keys"):
        sl.validate_entry(entry)


def test_subject_blocks_never_describe_the_person():
    """Region, skin tone and the like are the brand's choice; the library must not carry them."""
    forbidden = ("asian", "african", "latino", "hispanic", "european", "caucasian", "middle eastern", "pacific",
                 "ethnic", "heritage", "skin", "complexion")  # fmt: skip
    for entry in sl.load_library():
        text = " ".join(entry["subject"].values()).lower()
        assert not [w for w in forbidden if w in text], entry["id"]


def test_hair_left_open_copies_the_reference_hair():
    entry = sl.get_entry(GARAGE)
    prompt = _prompt(entry)
    _, subject = _line(prompt, "SUBJECT (match the style reference exactly)")
    assert entry["subject"]["hair"] in subject
    assert entry["subject"]["expression"] in subject and entry["subject"]["hands"] in subject
    assert entry["subject"]["props"] in _line(prompt, "STYLING (")[1]
    assert entry["subject"]["background_detail"] in _line(prompt, "BACKGROUND (")[1]
    assert not [ln for ln in prompt.split("\n") if ln.startswith("HAIR:")]


def test_a_chosen_hair_overrides_after_the_subject_line():
    entry = sl.get_entry(GARAGE)
    prompt = _prompt(entry, hair="bob")
    subject_at, _ = _line(prompt, "SUBJECT (")
    hair_at, hair = _line(prompt, "HAIR:")
    assert hair_at > subject_at
    assert "bob" in hair and "replaces the style reference's hair" in hair


def test_copy_look_lets_the_reference_hair_win():
    entry = sl.get_entry(GARAGE)
    prompt = _prompt(entry, copy_look=True, hair="bob", style="goth_dark", extras=["beard"])
    assert entry["subject"]["hair"] in _line(prompt, "SUBJECT (")[1]
    assert "bob" not in prompt  # not in the MODEL line either: the prompt does not contradict itself
    assert "full groomed beard" not in prompt and prompts.STYLES["goth_dark"] not in prompt
    for label in ("HAIR:", "GROOMING:", "ACCESSORIES:", "FOOTWEAR:", "OTHER GARMENTS:"):
        assert not [ln for ln in prompt.split("\n") if ln.startswith(label)], label
    assert prompts.STYLE_RULE in prompt  # the product-first styling rule stays


def test_a_chosen_style_overrides_the_reference_outfit_without_copy_look():
    entry = sl.get_entry(GARAGE)
    prompt = _prompt(entry, style="goth_dark")
    styling_at, _ = _line(prompt, "STYLING (")
    for label in ("ACCESSORIES:", "FOOTWEAR:", "OTHER GARMENTS:"):
        at, line = _line(prompt, label)
        assert at > styling_at and "Goth / dark" in line
    src = prompts.subject_source(entry, _look(style="goth_dark"))
    assert src["other_garments"] == src["footwear"] == src["accessories"] == "customer"
    assert src["hair"] == src["props"] == src["expression"] == "reference"


@pytest.mark.parametrize("copy_look", [False, True])
def test_region_and_skin_tone_never_come_from_the_reference(copy_look):
    entry = sl.get_entry("fence")
    chosen = _prompt(entry, copy_look=copy_look, region="south_asian", skin_tone="light_medium")
    model = _line(chosen, "MODEL:")[1]
    assert "South Asian" in model and "light-medium skin" in model
    src = prompts.subject_source(entry, _look(region="south_asian", skin_tone="light_medium"), copy_look=copy_look)
    assert src["region"] == src["skin_tone"] == "customer"
    open_src = prompts.subject_source(entry, _look(), copy_look=copy_look)
    assert open_src["region"] == open_src["skin_tone"] == open_src["age"] == open_src["gender"] == "open"
    assert "reference" not in {open_src[f] for f in prompts.PERSON_FIELDS}


@pytest.mark.parametrize("copy_look", [False, True])
def test_every_match_prompt_keeps_the_face_and_no_logo_rules(copy_look):
    for entry in sl.load_library():
        prompt = _prompt(entry, copy_look=copy_look, hair="bob")
        assert MATCH_RULE_FACE in prompt, entry["id"]
        assert NO_LOGO_RULE in prompt, entry["id"]
        assert prompts.STYLING_REFERENCE_RULE in prompt, entry["id"]
        # PRODUCT fidelity comes after every reference directive
        assert prompt.index(prompts.FIDELITY_RULES) > prompt.index("BACKGROUND (")


def test_a_softened_entry_uses_the_softened_wording():
    entry = next(e for e in sl.load_library() if not e["match_strict"])
    prompt = _prompt(entry)
    for prefix in SUBJECT_PREFIXES:
        assert "follow the style reference, softened for the product" in _line(prompt, prefix)[1]


@pytest.mark.parametrize("strength", ["light_only", "loose"])
def test_no_subject_lines_outside_match(strength):
    prompt = _prompt(sl.get_entry(GARAGE), strength=strength, hair="bob")
    assert not [ln for ln in prompt.split("\n") if ln.startswith(SUBJECT_PREFIXES) or ln.startswith("HAIR:")]


def test_custom_mode_gets_no_subject_lines():
    prompt = prompts.build_prompt(
        {"kind": "lifestyle"}, {}, None, mode="custom", custom_prompt="On a roof.",
        image_labels=[prompts.PRODUCT, prompts.STYLE_REFERENCE],
        style={"guide": sl.style_guide(), "entry": sl.get_entry(GARAGE)}, style_strength="match",
    )  # fmt: skip
    assert not [ln for ln in prompt.split("\n") if ln.startswith(SUBJECT_PREFIXES)]


def test_without_copy_look_only_the_subject_lines_are_new(monkeypatch):
    """A match shoot without copy_look builds the prompt it built before, plus the subject lines."""
    entry = sl.get_entry(GARAGE)
    look = {"hair": "bob", "style": "goth_dark", "extras": ["beard"], "region": "black"}
    with_subject = _prompt(entry, **look).split("\n")
    added = prompts.subject_lines(entry, _look(**look), copy_look=False)
    monkeypatch.setattr(prompts, "subject_lines", lambda *a, **k: [])
    before = _prompt(entry, **look).split("\n")
    assert [ln for ln in with_subject if ln not in added] == before


def test_a_brand_model_keeps_its_own_hair_and_grooming():
    entry = sl.get_entry(GARAGE)
    prompt = _prompt(entry, brand_model={"attributes": {}})
    subject = _line(prompt, "SUBJECT (")[1]
    assert "as in the BRAND MODEL photos" in subject and entry["subject"]["hair"] not in subject
    src = prompts.subject_source(entry, _look(), brand_model=True)
    assert src["hair"] == src["grooming"] == src["region"] == "brand_model"


# ---------------------------------------------------------------- subject under a gender-adapted pose
def test_an_adapted_pose_restages_hair_and_grooming():
    """pose_mode 'adapted' (the ninth case beside test_pose_mode): the reference's hair is not asserted as exact."""
    entry = dict(sl.get_entry("ledge_seated"))  # a woman, hands in the hair: pose_gendered true
    assert prompts.pose_mode(entry, "man") == "adapted"
    prompt = _prompt(entry, gender="man")
    subject = _line(prompt, "SUBJECT (")[1]
    assert entry["subject"]["hair"] not in subject and entry["subject"]["grooming"] not in subject
    _, restage = _line(prompt, "HAIR, GROOMING AND HANDS:")
    assert "a man" in restage and "Do not copy them literally." in restage
    src = prompts.subject_source(entry, _look(gender="man"))
    assert src["hair"] == src["grooming"] == src["hands"] == "adapted"
    # same gender: copied exactly
    same = _line(_prompt(entry, gender="woman"), "SUBJECT (")[1]
    assert entry["subject"]["hair"] in same


def test_an_adapted_pose_with_a_chosen_hair_uses_the_pick():
    entry = dict(sl.get_entry("ledge_seated"))
    prompt = _prompt(entry, gender="man", hair="buzz")
    _, restage = _line(prompt, "GROOMING AND HANDS:")
    assert entry["subject"]["hair"] not in restage
    assert "buzz cut" in _line(prompt, "HAIR:")[1]


# ---------------------------------------------------------------- recorded on the output
@async_test
async def test_copy_look_and_subject_source_are_recorded(client):
    from sqlalchemy import select

    from app.db.models import Output
    from app.db.session import sync_session
    from tests.test_flow import ready_Apparel
    from tests.test_generation_speed import one_image_shoot

    h = await signup(client, f"subject-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}
    common = {"style_id": GARAGE, "style_strength": "match", "look": {"hair": "bob"}}

    async def meta(**extra) -> tuple[dict, str]:
        s = await one_image_shoot(client, h, g, presets, f"subj-{uuid.uuid4().hex[:6]}", **common, **extra)
        with sync_session() as db:
            row = db.execute(
                select(Output.generation_meta, Output.prompt).where(Output.id == uuid.UUID(s["outputs"][0]["id"]))
            ).one()
        return row[0], row[1]

    off, prompt_off = await meta()
    assert off["copy_look"] is False and off["subject_source"]["hair"] == "customer"
    assert off["subject_source"]["props"] == "reference"
    assert "HAIR: sleek bob" in prompt_off

    on, prompt_on = await meta(copy_look=True)
    assert on["copy_look"] is True and on["subject_source"]["hair"] == "reference"
    assert "HAIR:" not in prompt_on and sl.get_entry(GARAGE)["subject"]["hair"] in prompt_on
    assert on["prompt_version"] == prompts.PROMPT_VERSION
