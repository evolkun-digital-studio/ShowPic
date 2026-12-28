"""The style-library reference photos must never be published by the web app.

They live only in backend/app/ai/style_library/images and are served to site admins through the API.
Copying them into apps/web/public puts them on a static path that Next.js serves to anyone, signed in
or not, under a file name equal to the library id - which is how they leaked before. These tests fail
if that copy comes back, or if the front end starts pointing at it again.
"""

from pathlib import Path

import pytest
import uuid


def _repo_root() -> Path | None:
    """The checkout, found by walking up for the folder holding both apps/web and backend. A fixed parents[2]
    silently skips these tests wherever the tests are mounted at another depth (the api image puts them in
    /app/tests), and a privacy guard that quietly skips is no guard at all."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "apps" / "web" / "src").is_dir() and (parent / "backend").is_dir():
            return parent
    return None


REPO = _repo_root() or Path(__file__).resolve().parents[2]
WEB_PUBLIC = REPO / "apps" / "web" / "public"
WEB_SRC = REPO / "apps" / "web" / "src"
PUBLIC_LIBRARY = WEB_PUBLIC / "images" / "style-library"
PRIVATE_LIBRARY = REPO / "backend" / "app" / "ai" / "style_library" / "images"
FORBIDDEN_PATH = "/images/style-library"
SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".css", ".json"}


@pytest.mark.asyncio(loop_scope="session")
@pytest.mark.parametrize("method,path", [
    ("GET", ""), ("GET", "/schema"), ("POST", ""),
    ("PUT", "/garage"), ("PUT", "/garage/image"), ("DELETE", "/garage"), ("GET", "/garage/image"),
])
async def test_every_admin_library_route_rejects_customers(client, monkeypatch, method, path):
    from app.core.config import settings
    from tests.conftest import signup
    monkeypatch.setattr(settings, "site_admin_user_ids", "")
    headers = await signup(client, f"private-lib-{uuid.uuid4().hex[:8]}@example.com")
    r = await client.request(method, f"/v1/admin/style-library{path}", headers=headers)
    assert r.status_code == 403, r.text

web_only = pytest.mark.skipif(
    not WEB_SRC.is_dir(), reason=f"web app not in this checkout (looked under {REPO})"
)


@web_only
def test_no_public_copy_of_the_reference_library():
    assert not PUBLIC_LIBRARY.exists(), (
        f"{PUBLIC_LIBRARY} exists: everything under apps/web/public is served to anyone. "
        "Reference photos stay in backend/app/ai/style_library/images; picker tiles go in "
        "public/images/pickers (see apps/web/src/config/picker-tiles.ts)."
    )


@web_only
def test_the_front_end_does_not_link_to_the_public_library_path():
    offenders = [
        f.relative_to(REPO).as_posix()
        for f in WEB_SRC.rglob("*")
        if f.is_file()
        and f.suffix in SOURCE_SUFFIXES
        and FORBIDDEN_PATH in f.read_text(encoding="utf-8", errors="ignore")
    ]
    assert not offenders, (
        f"{FORBIDDEN_PATH} is referenced by {offenders}. Use pickerTile() from config/picker-tiles.ts: "
        "picker artwork is a separate derived image, not a reference photo."
    )


@web_only
def test_no_reference_file_name_is_reachable_under_public():
    """Even outside images/style-library: a reference's own file name must not appear under public/."""
    names = {f.name for f in PRIVATE_LIBRARY.iterdir() if f.is_file()}
    stems = {Path(n).stem for n in names}
    published = [
        f.relative_to(REPO).as_posix()
        for f in WEB_PUBLIC.rglob("*")
        if f.is_file() and (f.name in names or f.stem in stems)
    ]
    assert not published, f"reference photo file names published under apps/web/public: {published}"
