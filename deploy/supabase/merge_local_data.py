"""Merge the ShowPic development database into the live Supabase schema.

Run inside the API container with SOURCE_DATABASE_URL set to the local database.
By default, verify the merge inside a transaction and roll it back. Run with
--apply only after the corresponding objects are available in Supabase Storage.
"""

import argparse
import json
import os
from datetime import datetime, timedelta

import psycopg
from psycopg import sql

from app.core.config import settings


TABLES = (
    "users", "workspaces", "members", "presets", "brand_models", "model_references",
    "scenarios", "scenario_references", "garments", "shoots", "outputs",
    "output_attempts", "generation_attempts", "provider_calls", "credit_ledger",
    "workspace_balances", "job_outbox", "upload_intents", "versioned_artifacts",
    "style_library_entries", "blog_posts", "blog_post_revisions", "blog_media_assets",
    "audit_log",
)


def rows(db, table):
    query = sql.SQL("SELECT row_to_json(record)::text FROM public.{} AS record")
    return [json.loads(value) for value, in db.execute(query.format(sql.Identifier(table)))]


def insert(db, table, row):
    columns = sql.SQL(", ").join(map(sql.Identifier, row))
    name = sql.Identifier("public", table)
    query = sql.SQL("INSERT INTO {} ({}) SELECT {} FROM json_populate_record(NULL::{}, %s::json)")
    db.execute(query.format(name, columns, columns, name), (json.dumps(row),))


def merge(source, target):
    source_tables = {name for name, in source.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )}
    if source_tables != set(TABLES) | {"alembic_version"}:
        raise RuntimeError("Source table inventory differs from the supported migration")
    if source.execute("SELECT version_num FROM public.alembic_version").fetchall() != [("0022",)]:
        raise RuntimeError("Expected local schema revision 0022")
    if target.execute("SELECT version_num FROM public.alembic_version").fetchall() not in ([("0026",)], [("0027",)]):
        raise RuntimeError("Expected Supabase schema revision 0026 or 0027")
    if source.execute("SELECT 1 FROM job_outbox WHERE published_at IS NULL LIMIT 1").fetchone():
        raise RuntimeError("Drain pending local jobs before merging")

    counts = {}
    user_ids = {}
    preset_ids = {}
    latest_memberships = {}
    final_memberships = rows(target, "members")
    for member in final_memberships:
        created = datetime.fromisoformat(member["created_at"])
        user_id = member["user_id"]
        latest_memberships[user_id] = max(created, latest_memberships.get(user_id, created))
    existing_memberships = {(row["workspace_id"], row["user_id"]) for row in final_memberships}

    for table in TABLES:
        existing = rows(target, table) if table in ("users", "workspaces", "presets") else []
        by_email = {row["email"].lower(): row for row in existing} if table == "users" else {}
        by_slug = {row["slug"]: row for row in existing} if table == "presets" else {}
        shared_workspaces = {row["id"]: row for row in existing} if table == "workspaces" else {}
        counts[table] = 0
        for row in rows(source, table):
            if table == "users" and row["email"].lower() in by_email:
                current = by_email[row["email"].lower()]
                roles = (row["site_role"], current["site_role"])
                if roles[0] != roles[1] and roles != ("user", "admin"):
                    raise RuntimeError("Conflicting roles for a shared account")
                user_ids[row["id"]] = current["id"]
                continue
            if table == "presets" and row["slug"] in by_slug:
                preset_ids[row["id"]] = by_slug[row["slug"]]["id"]
                continue
            if table == "workspaces" and row["id"] in shared_workspaces:
                current = shared_workspaces[row["id"]]
                if any(value != current[field] for field, value in row.items() if field != "created_at"):
                    raise RuntimeError("Conflicting rows for a shared workspace")
                continue
            if table == "members" and row["user_id"] in user_ids:
                user_id = row["user_id"] = user_ids[row["user_id"]]
                if (row["workspace_id"], user_id) in existing_memberships:
                    raise RuntimeError("Existing membership requires reconciliation")
                created = datetime.fromisoformat(row["created_at"])
                if user_id in latest_memberships and created <= latest_memberships[user_id]:
                    row["created_at"] = (latest_memberships[user_id] + timedelta(microseconds=1)).isoformat()
            if table == "shoots":
                row["preset_id"] = preset_ids.get(row["preset_id"], row["preset_id"])
            if table == "audit_log":
                row["actor_id"] = user_ids.get(row["actor_id"], row["actor_id"])
            insert(target, table, row)
            counts[table] += 1

    if target.execute("""
        SELECT 1 FROM workspace_balances b
        WHERE b.balance <> COALESCE((
            SELECT sum(amount) FROM credit_ledger l WHERE l.workspace_id = b.workspace_id
        ), 0)
        LIMIT 1
    """).fetchone():
        raise RuntimeError("Materialized credits and ledger totals differ")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    source_url = os.environ["SOURCE_DATABASE_URL"]
    target_url = settings.sync_database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(source_url) as source, psycopg.connect(target_url) as target:
        source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        target.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        target.execute("SET LOCAL lock_timeout = '5s'")
        counts = merge(source, target)
        if args.apply:
            target.commit()
        else:
            target.rollback()
    print(json.dumps({"applied": args.apply, "rows_to_merge": counts}, sort_keys=True))


if __name__ == "__main__":
    main()
