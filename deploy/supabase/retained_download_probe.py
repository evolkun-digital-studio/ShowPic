"""Exercise retained validation images through ASGI + Supabase + the real cleaner.

Downloads can repair their failed clean copies and cache JPEGs. Never generates or charges credits.
Only pre-existing validate-*@example.com accounts are selected. Tokens use this isolated process's test key.
"""
import asyncio
import io
import json
import os
import zipfile

import httpx
from PIL import Image
from sqlalchemy import text


async def main():
    from app.core.config import settings
    from app.core.security import create_token
    from app.db.session import sync_engine, async_engine, sync_session
    from app.main import app

    assert settings.use_mock_ai
    with sync_session() as db:
        rows = db.execute(text("""
            SELECT o.id,o.shoot_id,o.workspace_id,m.user_id,o.clean_status
            FROM outputs o JOIN members m ON m.workspace_id=o.workspace_id AND m.role='owner'
            JOIN users u ON u.id=m.user_id
            WHERE o.kept_at IS NOT NULL AND o.image_key IS NOT NULL
              AND u.email LIKE 'validate-%@example.com' ORDER BY o.created_at
        """)).all()
        before_ledger = db.execute(text("SELECT count(*),coalesce(sum(amount),0) FROM credit_ledger")).one()
    assert rows
    groups = {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://validation", timeout=120) as client:
        for row in rows:
            headers = {"Authorization": "Bearer " + create_token(row.user_id, row.workspace_id)}
            groups[row.shoot_id] = headers
            path = f"/v1/shoots/{row.shoot_id}/outputs/{row.id}/download"
            for fmt in ("png", "jpeg"):
                response = await client.get(path, params={"format": fmt}, headers=headers)
                assert response.status_code == 200, (str(row.id), fmt, response.status_code, response.text[:100])
                with Image.open(io.BytesIO(response.content)) as image:
                    image.verify()
                    assert image.format == ("PNG" if fmt == "png" else "JPEG")
                    size = image.size
                print(json.dumps({"output": str(row.id), "prior_clean_status": row.clean_status,
                                  "format": fmt, "status": response.status_code, "size": size}), flush=True)
            other = next((r for r in rows if r.workspace_id != row.workspace_id), None)
            assert other
            foreign = {"Authorization": "Bearer " + create_token(other.user_id, other.workspace_id)}
            assert (await client.get(path, headers=foreign)).status_code == 404
            print(json.dumps({"cross_workspace_output_denied": str(row.id)}), flush=True)
        for sid, headers in groups.items():
            response = await client.post(f"/v1/shoots/{sid}/download-zip", headers=headers)
            assert response.status_code == 200, (str(sid), response.status_code)
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                for name in archive.namelist():
                    Image.open(io.BytesIO(archive.read(name))).verify()
                print(json.dumps({"shoot": str(sid), "zip_status": response.status_code,
                                  "zip_images": len(archive.namelist())}), flush=True)
    with sync_session() as db:
        after_ledger = db.execute(text("SELECT count(*),coalesce(sum(amount),0) FROM credit_ledger")).one()
        assert before_ledger == after_ledger
        states = db.execute(text("SELECT clean_status,count(*) FROM outputs WHERE id=ANY(:ids) GROUP BY clean_status"),
                            {"ids": [r.id for r in rows]}).all()
        assert states == [("clean", len(rows))], states
        print(json.dumps({"retained_images_clean": len(rows), "credit_ledger_unchanged": True}), flush=True)
    await async_engine.dispose()
    sync_engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
