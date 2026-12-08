-- Minimal Supabase-shaped bootstrap for a throwaway local Postgres.
-- Mirrors what the hosted platform provides so migrations and RPCs can run.
-- auth.uid() is normally filled from the JWT; here it is set per transaction
-- with set_config('request.jwt.claim.sub', ...), which is what Supabase does.
do $outer$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    create role anon nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    create role authenticated nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then
    create role service_role nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticator') then
    create role authenticator login password 'postgres';
  end if;
end
$outer$;

-- The hosted platform pre-grants schema and table access to its roles. Without
-- these, a rebuilt database answers every client call with "permission denied"
-- and tests pass only because they connect as a superuser, which bypasses RLS.
alter default privileges in schema public
  grant select, insert, update, delete on tables to anon, authenticated, service_role;
alter default privileges in schema public
  grant execute on functions to anon, authenticated, service_role;
alter default privileges in schema public grant usage on sequences to anon, authenticated, service_role;

create schema if not exists auth;
create schema if not exists extensions;
create schema if not exists private;
create extension if not exists pgcrypto with schema extensions;

grant usage on schema public to anon, authenticated, service_role;
grant usage on schema private to anon, authenticated, service_role;
alter default privileges in schema private
  grant execute on functions to anon, authenticated, service_role;

create or replace function auth.uid() returns uuid
language sql stable
as $fn$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $fn$;

-- Supabase ships these with EXECUTE granted to the API roles. Without the grants
-- every SECURITY DEFINER function that reads auth.uid() fails locally with
-- "permission denied for schema auth", which looks like a broken migration.
grant usage on schema auth to anon, authenticated, service_role;
grant execute on function auth.uid() to anon, authenticated, service_role;

create or replace function auth.role() returns text
language sql stable
as $fn$ select nullif(current_setting('request.jwt.claim.role', true), '')::text $fn$;

create or replace function auth.jwt() returns jsonb
language sql stable
as $fn$ select coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb, '{}'::jsonb) $fn$;

create table if not exists auth.users (
  id uuid primary key default gen_random_uuid(),
  email text,
  raw_user_meta_data jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
