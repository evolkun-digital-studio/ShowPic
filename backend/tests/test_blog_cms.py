"""Blog CMS contracts against the disposable integration-test database."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.db.models import BlogPost
from app.db.session import sync_session
from app.workers.tasks import publish_due_blogs
from tests.conftest import Apparel_photo, admin_headers, signup

ADMIN = "/v1/admin/blogs"
PUBLIC = "/v1/blog"
pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_editorial_workflow(client):
    suffix = uuid.uuid4().hex[:8]
    headers = await admin_headers(client)
    customer = await signup(client, f"reader-{suffix}@example.com")
    assert (await client.get(ADMIN)).status_code == 401
    assert (await client.get(ADMIN, headers=customer)).status_code == 403
    terms = {}
    for kind in ("category", "tag", "author"):
        response = await client.post(f"{ADMIN}/catalog/{kind}", headers=headers, json={"name": f"{kind} {suffix}"})
        assert response.status_code == 201, response.text
        terms[kind] = response.json()
    settings = await client.put(f"{ADMIN}/configuration/settings", headers=headers,
                                json={"heading": "Field notes", "per_page": 6, "show_toc": True})
    assert settings.status_code == 200, settings.text
    asset_response = await client.post(f"{ADMIN}/media", headers=headers,
                                       files={"file": ("example.jpg", Apparel_photo(size=(240, 320)), "image/jpeg")})
    assert asset_response.status_code == 201, asset_response.text
    asset = asset_response.json()
    public_image = f"{PUBLIC}/media/{asset['id']}"
    assert (await client.get(public_image)).status_code == 404
    assert (await client.get(f"{ADMIN}/media/{asset['id']}")).status_code == 401
    assert (await client.get(f"{ADMIN}/media/{asset['id']}", headers=headers)).headers["content-type"] == "image/webp"

    publication_date = (datetime.now(UTC) - timedelta(days=1)).replace(microsecond=0)
    body = {
        "published_at": publication_date.isoformat(),
        "title": f"Article {suffix}", "excerpt": "A photography guide", "featured": True,
        "category": terms["category"]["name"], "tags": [terms["tag"]["name"]], "author_name": terms["author"]["name"],
        "cover_image": asset["url"], "cover_image_alt": "A sample shirt", "robots_follow": False,
        "seo_title": "Photography guide", "og_description": "Social summary",
        "editorial": {"translations": {"fr": {"title": "Guide photo", "content": "<h2>Conseils</h2><p>Texte</p>"}}},
        "content": '<h2>Setup</h2><p style="text-align:center;color:red">Keep this</p>'
                   '<svg><script>bad content</script></svg><a href="jav&#x61;script:alert(1)">Link</a>'
                   '<table><tbody><tr><td colspan="2">Cell</td></tr></tbody></table><h3>Camera</h3>',
    }
    result = await client.post(ADMIN, headers=headers, json=body)
    assert result.status_code == 201, result.text
    draft = result.json()
    post = f"{ADMIN}/{draft['id']}"
    url = f"{PUBLIC}/{draft['slug']}"
    assert (await client.get(post, headers=headers)).json()["status"] == "draft"
    assert draft["published_at"] is None
    assert draft["draft_publication_at"] == publication_date.isoformat()
    assert (await client.get(url)).status_code == 404
    assert "bad content" not in draft["content"] and "javascript" not in draft["content"]
    assert 'style="text-align:center"' in draft["content"] and 'colspan="2"' in draft["content"]
    review = await client.patch(f"{post}/review", headers=headers, json={"status": "in_review", "note": "Private review"})
    assert review.status_code == 200, review.text
    assert (await client.patch(f"{post}/status/publish", headers=headers)).status_code == 200

    live = (await client.get(url)).json()
    assert live["published_at"] == publication_date.isoformat()
    assert "draft_publication_at" not in live
    assert live["seo_title"] == body["seo_title"] and live["robots_follow"] is False
    assert "review_note" not in live
    assert [item["title"] for item in live["toc"]] == ["Setup", "Camera"]
    localized = (await client.get(url, params={"lang": "fr"})).json()
    assert (localized["title"], localized["language"], localized["toc"][0]["title"]) == ("Guide photo", "fr", "Conseils")
    media = await client.get(public_image)
    assert media.status_code == 200
    assert (await client.get(public_image, headers={"If-None-Match": media.headers["etag"]})).status_code == 304
    for kind in ("category", "tag"):
        feed = (await client.get(f"{PUBLIC}/feed", params={"kind": kind, "slug": terms[kind]["slug"]})).json()
        assert [item["id"] for item in feed["items"]] == [draft["id"]]
        assert feed["settings"]["heading"] == "Field notes"
    assert any(item["slug"] == draft["slug"] for item in (await client.get(f"{PUBLIC}/sitemap")).json())
    assert (await client.post(f"{url}/views")).status_code == 204
    dashboard = (await client.get(ADMIN, headers=headers, params={"q": suffix, "status": "published"})).json()
    assert dashboard["items"][0]["views"] == 1

    updated = await client.put(post, headers=headers, json={**body, "slug": f"updated-{suffix}", "status": "published",
                                                           "expected_updated_at": live["updated_at"], "robots_index": False})
    assert updated.status_code == 200, updated.text
    assert (await client.get(url)).json() == {"redirect": f"updated-{suffix}"}
    assert not any(item["slug"] == f"updated-{suffix}" for item in (await client.get(f"{PUBLIC}/sitemap")).json())
    stale = await client.put(post, headers=headers, json={**body, "expected_updated_at": draft["updated_at"]})
    assert stale.status_code == 409
    assert (await client.post(f"{post}/duplicate", headers=headers)).json()["status"] == "draft"
    assert (await client.patch(f"{post}/status/unpublish", headers=headers)).json()["status"] == "unpublished"
    assert (await client.get(url)).status_code == 404
    assert (await client.get(public_image, headers={"If-None-Match": media.headers["etag"]})).status_code == 404
    assert (await client.post(f"{ADMIN}/bulk", headers=headers, json={"ids": [draft["id"]], "action": "archive"})).status_code == 200
    assert (await client.get(post, headers=headers)).json()["status"] == "archived"
    assert (await client.patch(f"{post}/restore", headers=headers)).json()["status"] == "draft"
    assert (await client.delete(post, headers=headers)).status_code == 200
    assert (await client.patch(f"{post}/restore", headers=headers)).json()["deleted_at"] is None


async def test_publication_worker_publishes_due_drafts_once(client):
    headers = await admin_headers(client)
    title = f"Scheduled {uuid.uuid4().hex[:8]}"
    result = await client.post(ADMIN, headers=headers, json={"title": title, "content": "<p>Scheduled body.</p>"})
    assert result.status_code == 201, result.text
    post = result.json()
    when = datetime.now(UTC) + timedelta(hours=1)
    response = await client.patch(f"{ADMIN}/{post['id']}/schedule", headers=headers, json={"scheduled_at": when.isoformat()})
    assert response.status_code == 200, response.text
    url = f"{PUBLIC}/{post['slug']}"
    assert (await client.get(url)).status_code == 404
    blank = await client.put(f"{ADMIN}/{post['id']}", headers=headers,
                             json={"title": title, "content": "", "status": "draft"})
    assert blank.status_code == 422
    with sync_session() as db:
        db.get(BlogPost, uuid.UUID(post["id"])).scheduled_at = datetime.now(UTC) - timedelta(seconds=1)
    assert publish_due_blogs() == 1
    assert publish_due_blogs() == 0
    assert (await client.get(url)).json()["status"] == "published"


async def test_translation_media_and_filtered_schedule(client):
    headers = await admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    response = await client.post(f"{ADMIN}/media", headers=headers,
                                 files={"file": ("localized.jpg", Apparel_photo(size=(120, 180)), "image/jpeg")})
    assert response.status_code == 201, response.text
    asset = response.json()
    url = f"{PUBLIC}/media/{asset['id']}"
    response = await client.post(ADMIN, headers=headers, json={
        "title": f"News {suffix}", "content": "<p>Article with a translated image.</p>",
        "editorial": {"content_type": "news", "translations": {"fr": {
            "title": "Mise a jour", "content": f'<p>Bonjour</p><img src="{asset["preview_url"]}" alt="Exemple">'}},
        },
    })
    assert response.status_code == 201, response.text
    post = response.json()
    assert (await client.get(url)).status_code == 404
    endpoint = f"{ADMIN}/{post['id']}"
    due = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (await client.patch(f"{endpoint}/schedule", headers=headers, json={"scheduled_at": due})).status_code == 200
    params = {"status": "scheduled", "sort": "scheduled", "q": suffix, "content_type": "news"}
    result = await client.get(ADMIN, headers=headers, params=params)
    assert [item["id"] for item in result.json()["items"]] == [post["id"]]
    params["content_type"] = "journal"
    assert (await client.get(ADMIN, headers=headers, params=params)).json()["total"] == 0
    assert (await client.patch(f"{endpoint}/status/publish", headers=headers)).status_code == 200
    assert (await client.get(url)).status_code == 200
    localized = await client.get(f"{PUBLIC}/{post['slug']}", params={"lang": "fr"})
    assert asset["url"] in localized.json()["content"]
