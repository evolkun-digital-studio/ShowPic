-- Read-only checks, run after `alembic upgrade head`. See docs/SUPABASE.md.
\echo '1. pgvector: expect >= 0.8'
select extversion, extnamespace::regnamespace as schema from pg_extension where extname = 'vector';
\echo '2. search_path must include the schema above'
show search_path;
\echo '3. alembic revision: compare with `alembic heads`'
select version_num from alembic_version;
\echo '4. expect ix_garments_signature and ix_outputs_signature, both hnsw + vector_cosine_ops'
select indexname, indexdef from pg_indexes where schemaname = 'public' and indexdef ilike '%hnsw%';
\echo '5. Data API roles: schema_usage must be f and reachable_relations 0 (any privilege, TRUNCATE included) for every role'
select r.rolname, has_schema_privilege(r.rolname, 'public', 'usage') as schema_usage,
       (select count(*) from pg_class c where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'v', 'm', 'p')
          and has_table_privilege(r.rolname, c.oid, 'select,insert,update,delete,truncate,references,trigger')) as reachable_relations
  from pg_roles r where r.rolname in ('anon', 'authenticated', 'service_role') order by 1;
\echo '6. ledger drift: expect 0'
select count(*) as workspaces_with_drift from workspace_balances b
 where b.balance <> (select coalesce(sum(l.amount), 0) from credit_ledger l where l.workspace_id = b.workspace_id);
\echo '7. connections'
select count(*) from pg_stat_activity;
