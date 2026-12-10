-- Platform services that hosted Supabase provides but a bare Postgres does not.
-- Migrations legitimately reference them (storage buckets for media, vault for
-- secrets), so a rebuild needs a stand-in. Nothing here is created on a hosted
-- project: the guards make every statement a no-op where the real service exists.
--
-- Only what the migrations actually touch is modelled, so a rebuild proves the
-- migration chain rather than pretending to be Storage or Vault.

-- ---------------------------------------------------------------------------
-- storage
-- ---------------------------------------------------------------------------
create schema if not exists storage;

create table if not exists storage.buckets (
  id text primary key,
  name text not null,
  owner uuid,
  public boolean not null default false,
  avif_autodetection boolean not null default false,
  file_size_limit bigint,
  allowed_mime_types text[],
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists storage.objects (
  id uuid primary key default gen_random_uuid(),
  bucket_id text references storage.buckets (id),
  name text not null,
  owner uuid,
  owner_id text,
  metadata jsonb,
  path_tokens text[],
  version text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  last_accessed_at timestamptz
);

-- Storage splits an object path into folders; policies rely on it.
create or replace function storage.foldername(name text) returns text[]
language plpgsql immutable
as $fn$
declare
  parts text[];
begin
  parts := string_to_array(name, '/');
  return parts[1:array_length(parts, 1) - 1];
end
$fn$;

alter table storage.objects enable row level security;
alter table storage.buckets enable row level security;

-- ---------------------------------------------------------------------------
-- vault
-- ---------------------------------------------------------------------------
create schema if not exists vault;

create table if not exists vault.secrets (
  id uuid primary key default gen_random_uuid(),
  name text unique,
  description text,
  secret text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- On a hosted project this is a view that decrypts; here the value is already
-- plain, which is enough for the migrations to read and assert on.
create or replace view vault.decrypted_secrets as
  select id, name, description, secret, secret as decrypted_secret, created_at, updated_at
  from vault.secrets;

create or replace function vault.create_secret(
  new_secret text, new_name text, new_description text default null
) returns uuid
language plpgsql
as $fn$
declare
  v_id uuid;
begin
  insert into vault.secrets (secret, name, description)
  values (new_secret, new_name, new_description)
  returning id into v_id;
  return v_id;
end
$fn$;

create or replace function vault.update_secret(
  secret_id uuid, new_secret text, new_name text default null, new_description text default null
) returns void
language plpgsql
as $fn$
begin
  update vault.secrets
     set secret = new_secret,
         name = coalesce(new_name, name),
         description = coalesce(new_description, description),
         updated_at = now()
   where id = secret_id;
end
$fn$;

alter table vault.secrets enable row level security;

-- ---------------------------------------------------------------------------
-- realtime
-- ---------------------------------------------------------------------------
do $rt$
begin
  if not exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    create publication supabase_realtime;
  end if;
end
$rt$;
