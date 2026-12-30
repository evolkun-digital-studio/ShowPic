-- Run once on a new Supabase project, as "postgres", BEFORE `alembic upgrade head` and before any data is loaded.
-- Safe to run again. See docs/SUPABASE.md.
\set ON_ERROR_STOP on
begin;

-- pgvector goes in "extensions" (Supabase's convention). Migration 0001's CREATE EXTENSION IF NOT EXISTS then does
-- nothing. The connecting role needs "extensions" on its search_path: verify.sql checks that.
create schema if not exists extensions;
create extension if not exists vector with schema extensions;

-- This app has its own auth and no RLS policies, so the Data API roles get nothing in "public". This is the second
-- barrier: the first is turning the Data API off in the dashboard.
revoke all on schema public from public, anon, authenticated, service_role;
revoke all on all tables in schema public from anon, authenticated, service_role;
revoke all on all sequences in schema public from anon, authenticated, service_role;
revoke all on all functions in schema public from anon, authenticated, service_role;
alter default privileges in schema public revoke all on tables from anon, authenticated, service_role;
alter default privileges in schema public revoke all on sequences from anon, authenticated, service_role;
alter default privileges in schema public revoke all on functions from anon, authenticated, service_role;

commit;
