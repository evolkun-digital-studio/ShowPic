"""Credential-safe admin validation. Snapshots only persist counts and data fingerprints."""
import argparse
import hashlib
import json
from pathlib import Path

import httpx
import jwt
import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from bootstrap_admin import configure


def snapshot(values, email):
    url = make_url(values["DATABASE_URL"]).set(drivername="postgresql", query={"sslmode": "require"})
    result = {}
    with psycopg.connect(url.render_as_string(hide_password=False)) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall()
        for (table,) in tables:
            query = sql.SQL("SELECT to_jsonb(t)::text FROM public.{} t ").format(sql.Identifier(table))
            if table == "users":
                query += sql.SQL("WHERE lower(email) <> %s ")
            query += sql.SQL("ORDER BY to_jsonb(t)::text")
            rows = conn.execute(query, (email,) if table == "users" else None).fetchall()
            digest = hashlib.sha256()
            for (row,) in rows:
                digest.update(row.encode())
                digest.update(b"\n")
            result[table] = {"count": len(rows), "sha256": digest.hexdigest()}
        roles = conn.execute("SELECT rolname,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb FROM pg_roles ORDER BY rolname").fetchall()
        result["database_roles"] = {"count": len(roles), "sha256": hashlib.sha256(json.dumps(roles).encode()).hexdigest()}
        rows = conn.execute("SELECT to_jsonb(u)::text,password_hash,name,site_role,id FROM users u WHERE lower(email)=%s", (email,)).fetchall()
        target = {"count": len(rows)}
        if len(rows) == 1:
            row, hashed, name, role, uid = rows[0]
            from app.core.security import verify_password
            target.update(name=name, role=role, bcrypt=hashed.startswith(("$2a$", "$2b$", "$2y$")),
                          password_matches_initial=verify_password(values["ADMIN_INITIAL_PASSWORD"], hashed),
                          fingerprint=hashlib.sha256(row.encode()).hexdigest())
    return {"non_target_tables": result, "target": target}


def check_http(values, api, web):
    result = {}
    credentials = {"email": ARGS.email, "password": values["ADMIN_INITIAL_PASSWORD"]}
    with httpx.Client(timeout=120, follow_redirects=False) as client:
        health = client.get(api + "/healthz")
        assert health.status_code == 200 and health.json()["ai"] == "mock"
        result["mock_ai_and_database_health"] = True
        login = client.post(api + "/v1/admin/auth/login", json=credentials)
        assert login.status_code == 200, "Administrator login failed; existing passwords are never reset automatically"
        token = login.json()["access_token"]
        claims = jwt.decode(token, options={"verify_signature": False})
        assert claims["kind"] == "admin" and claims["sub"] and claims["exp"] > claims["iat"]
        headers = {"Authorization": "Bearer " + token}
        me = client.get(api + "/v1/admin/auth/me", headers=headers)
        assert me.status_code == 200 and me.json()["role"] == "admin"
        assert me.json()["email"] == ARGS.email
        result["admin_login_and_backend_jwt_verification"] = True
        result["admin_token_rejected_by_customer_auth"] = client.get(api + "/v1/auth/me", headers=headers).status_code == 403
        assert result["admin_token_rejected_by_customer_auth"]
        parts = token.split(".")
        parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
        changed = ".".join(parts)
        assert client.get(api + "/v1/admin/auth/me", headers={"Authorization": "Bearer " + changed}).status_code == 401
        result["tampered_token_rejected"] = True
        paths = ("/v1/admin/blogs", "/v1/admin/style-library", "/v1/admin/style-library/schema",
                 "/v1/admin/homepage/hero", "/v1/admin/datasets")
        result["supported_admin_features"] = {}
        for path in paths:
            response = client.get(api + path, headers=headers)
            assert response.status_code == 200, "Supported admin feature unavailable: " + path
            result["supported_admin_features"][path] = response.status_code
            assert client.get(api + path).status_code == 401
        # Execute inside the isolated API container: use its private signing key to exercise real
        # database role checks for an existing normal user without creating users or granting credits.
        from app.core.security import create_token, create_admin_token
        from app.db.session import sync_session
        from sqlalchemy import text
        with sync_session() as db:
            ordinary = db.execute(text("SELECT u.id,m.workspace_id FROM users u JOIN members m ON m.user_id=u.id "
                                       "WHERE u.site_role='user' ORDER BY u.created_at LIMIT 1")).one()
        for customer_token in (create_token(ordinary.id, ordinary.workspace_id), create_admin_token(ordinary.id)):
            for path in (*paths, "/v1/admin/auth/me"):
                denied = client.get(api + path, headers={"Authorization": "Bearer " + customer_token})
                assert denied.status_code == 403, "Normal-user authorization was not denied"
        result["normal_user_and_false_admin_claim_denied"] = True
        if web:
            anonymous = client.get(web + "/admin")
            assert anonymous.status_code in (307, 308) and "/admin/login" in anonymous.headers.get("location", "")
            result["anonymous_dashboard_status"] = anonymous.status_code
            rejected = client.get(web + "/admin", headers={"Cookie": "showpic_admin_session=" + customer_token})
            assert rejected.status_code in (307, 308) and "/admin/login" in rejected.headers.get("location", "")
            result["normal_user_dashboard_denied"] = True
            signin = client.post(web + "/internal/admin/session", json=credentials)
            assert signin.status_code == 200 and signin.json() == {"ok": True}
            assert "httponly" in signin.headers.get("set-cookie", "").lower()
            assert "samesite=strict" in signin.headers.get("set-cookie", "").lower()
            identity = client.get(web + "/internal/admin/session")
            assert identity.status_code == 200 and identity.json()["role"] == "admin"
            dashboard = client.get(web + "/admin")
            assert dashboard.status_code == 200 and "Overview" in dashboard.text
            assert credentials["password"] not in dashboard.text and token not in dashboard.text
            proxy = client.get(web + "/internal/admin/backend/blogs")
            assert proxy.status_code == 200
            result["dashboard_login_cookie_and_backend_proxy"] = True
            client.delete(web + "/internal/admin/session")
    return result


def main():
    values = configure(ARGS.env_file)
    if ARGS.action == "http":
        import os
        os.environ["JWT_SECRET"] = Path("/tmp/drapecam-admin-preview.jwt").read_text()
        data = check_http(values, ARGS.api.rstrip("/"), ARGS.web.rstrip("/") if ARGS.web else None)
    else:
        data = snapshot(values, ARGS.email)
        if ARGS.before:
            before = json.loads(Path(ARGS.before).read_text())
            assert data["non_target_tables"] == before["non_target_tables"], "Non-target users or existing data changed"
            assert data["target"]["count"] == 1 and data["target"]["role"] == "admin" and data["target"]["bcrypt"]
            assert data["target"]["password_matches_initial"], "Existing password differs; no automatic reset permitted"
            data["non_target_data_unchanged"] = True
        if ARGS.previous:
            previous = json.loads(Path(ARGS.previous).read_text())
            assert data["target"]["fingerprint"] == previous["target"]["fingerprint"], "Account changed after repeat/restart"
            data["account_and_password_unchanged"] = True
    Path(ARGS.output).write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps({"check": ARGS.action, "passed": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--action", choices=("snapshot", "http"), default="snapshot")
    parser.add_argument("--output", required=True)
    parser.add_argument("--before")
    parser.add_argument("--previous")
    parser.add_argument("--api", default="http://drapecam-admin-api:8000")
    parser.add_argument("--web")
    ARGS = parser.parse_args()
    try:
        main()
    except Exception as exc:
        raise SystemExit(f"Admin validation failed ({type(exc).__name__}); credentials and response bodies omitted") from None
