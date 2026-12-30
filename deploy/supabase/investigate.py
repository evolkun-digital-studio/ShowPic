"""Read-only integration evidence. Never emits connection strings or credentials."""
import json
import os

import httpx
import psycopg


def main():
    raw = os.environ["DATABASE_URL"].split("://", 1)[1].split("?", 1)[0]
    with psycopg.connect("postgresql://" + raw + "?sslmode=require", autocommit=True,
                          prepare_threshold=None, options="-c default_transaction_read_only=on") as conn:
        def query(name, statement):
            try:
                with conn.cursor() as cur:
                    cur.execute(statement)
                    cols = [c.name for c in cur.description]
                    print(json.dumps({name: [dict(zip(cols, row)) for row in cur.fetchall()]}, default=str), flush=True)
            except Exception as exc:
                print(json.dumps({name: {"error": type(exc).__name__, "sqlstate": getattr(exc, "sqlstate", None)}}))

        query("server", "select current_database(),current_user,version(),current_setting('max_connections') max_connections,current_setting('superuser_reserved_connections') reserved,current_setting('reserved_connections',true) role_reserved")
        query("migration", "select version_num from alembic_version")
        query("vector", "select extversion,extnamespace::regnamespace::text schema from pg_extension where extname='vector'")
        query("vector_indexes", "select indexname,indexdef from pg_indexes where schemaname='public' and indexdef ilike '%hnsw%'")
        query("activity", "select usename,application_name,state,count(*),max(now()-xact_start) oldest_transaction from pg_stat_activity where pid<>pg_backend_pid() group by 1,2,3 order by 1,2,3")
        query("client_connections", "select usename,application_name,state,count(*) from pg_stat_activity where backend_type='client backend' and pid<>pg_backend_pid() group by 1,2,3 order by 1,2,3")
        query("idle_transactions", "select application_name,usename,state,now()-xact_start age,wait_event_type,wait_event,left(query,240) query from pg_stat_activity where state like 'idle in transaction%' and pid<>pg_backend_pid()")
        query("masks", "select s.tool,o.provider,o.model,o.qa_details->>'mask_source' mask_source,count(*),min(o.created_at) first_created,max(o.created_at) last_created,min((o.qa_details->>'mask_coverage')::float) min_coverage,max((o.qa_details->>'mask_coverage')::float) max_coverage from outputs o join shoots s on s.id=o.shoot_id group by 1,2,3,4 order by 1,2,3,4")
        query("cleaning", "select clean_status,count(*),min(created_at) first_created,max(created_at) last_created,max(cleaned_at) last_cleaned from outputs group by 1")
        query("failed_cleaning", "select o.id,o.created_at,o.updated_at,o.kept_at,o.clean_status,o.clean_error,s.tool,(u.email like 'validate-%@example.com') validation_account from outputs o join shoots s on s.id=o.shoot_id left join members m on m.workspace_id=o.workspace_id and m.role='owner' left join users u on u.id=m.user_id where o.clean_status='failed' order by o.created_at")
        query("roles", "select r.rolname,r.rolsuper,r.rolbypassrls,r.rolconnlimit,has_schema_privilege(r.oid,'public','usage') schema_usage,(select count(*) from pg_class c where c.relnamespace='public'::regnamespace and c.relkind in ('r','v','m','p') and has_table_privilege(r.oid,c.oid,'select,insert,update,delete,truncate,references,trigger')) relation_privileges,(select count(*) from pg_proc p where p.pronamespace='public'::regnamespace and has_function_privilege(r.oid,p.oid,'execute')) executable_functions from pg_roles r where rolname in ('anon','authenticated','service_role','authenticator',current_user)")
        query("rest_settings", "select rolname,rolconfig from pg_roles where rolname='authenticator'")
        query("public_functions", "select p.oid::regprocedure::text function,p.prosecdef security_definer,p.proacl::text acl from pg_proc p where p.pronamespace='public'::regnamespace")
        query("default_privileges", "select pg_get_userbyid(defaclrole) owner,defaclobjtype,defaclacl::text from pg_default_acl where defaclnamespace='public'::regnamespace")
        query("role_memberships", "select member::regrole::text member,roleid::regrole::text granted_role,admin_option,inherit_option,set_option from pg_auth_members where member in (select oid from pg_roles where rolname in ('anon','authenticated','service_role','authenticator'))")
        for role in ("anon", "authenticated", "service_role"):
            for table in ("users", "workspaces", "garments", "credit_ledger"):
                try:
                    with conn.transaction():
                        conn.execute("SET LOCAL ROLE " + role)
                        conn.execute("SELECT 1 FROM public." + table + " LIMIT 1")
                    result = "UNEXPECTED_ACCESS"
                except psycopg.Error as exc:
                    result = exc.sqlstate
                print(json.dumps({"direct_role_probe": role, "table": table, "result": result}), flush=True)
        query("ledger", "select count(*) drift from workspace_balances b where b.balance<>(select coalesce(sum(amount),0) from credit_ledger l where l.workspace_id=b.workspace_id)")
        query("negative_balances", "select count(*) negative from workspace_balances where balance<0")
        query("statements_available", "select extname from pg_extension where extname='pg_stat_statements'")
        query("slow_queries", "select calls,round(mean_exec_time::numeric,2) mean_ms,round(max_exec_time::numeric,2) max_ms,left(query,350) query from pg_stat_statements where dbid=(select oid from pg_database where datname=current_database()) and query not ilike '%pg_stat_statements%' order by total_exec_time desc limit 15")
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("ANON_KEY")
    if url and key:
        with httpx.Client(timeout=20) as client:
            for table in ("users", "workspaces", "garments", "credit_ledger"):
                response = client.get(url + "/rest/v1/" + table, params={"select": "*", "limit": 1}, headers={"apikey": key})
                try:
                    body = response.json()
                    code = body.get("code") if isinstance(body, dict) else "ROWS_RETURNED"
                except ValueError:
                    code = "non-json"
                print(json.dumps({"rest_probe": table, "status": response.status_code, "code": code,
                                  "security_verdict": "INCONCLUSIVE" if response.status_code >= 500 else "REVIEW"}))


if __name__ == "__main__":
    main()
