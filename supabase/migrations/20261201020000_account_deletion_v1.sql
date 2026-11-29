-- Account deletion: audit trail and the self-service delete path.
--
-- Google Play requires apps that let people create an account to also let them
-- delete it, in the app and from a public web page. Both routes call the
-- delete-account Edge Function, which removes the auth.users row and therefore
-- cascades every table that references it.
--
-- The audit row cannot live in public.users: that row is deleted with the user.
-- It keeps no personal content beyond the email that was removed, which is what
-- lets support answer "was my account actually deleted?".

create table if not exists public.account_deletions (
  id bigint generated always as identity primary key,
  uid uuid not null,
  email text,
  requested_via text not null default 'self_service'
    check (requested_via in ('self_service','support','admin')),
  deleted_at timestamptz not null default now()
);

create index if not exists account_deletions_deleted_at_idx
  on public.account_deletions (deleted_at desc);
create index if not exists account_deletions_email_idx
  on public.account_deletions (lower(email));

alter table public.account_deletions enable row level security;

-- Nobody reads this through the API: only the service role (the Edge Function
-- and the dashboard) may touch it. No policy is created on purpose, so RLS
-- denies every anon/authenticated request.
revoke all on public.account_deletions from anon, authenticated;

comment on table public.account_deletions is
  'Audit trail for self-service account deletion; written by the delete-account Edge Function.';

-- public.users.uid is `text` and was never linked to auth.users by a foreign
-- key (see 20260927030000_auth_profile_trigger.sql, which only mirrors inserts).
-- Deleting the auth row therefore left the profile behind, and because every
-- user-owned table cascades from public.users rather than from auth.users, an
-- account "deletion" silently kept all of its data. Mirror the insert path with
-- a delete trigger so removing the auth user always removes the profile, and the
-- existing cascades take the rest.
create or replace function private.handle_deleted_user_profile()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.users where uid = old.id::text;
  return old;
end;
$$;

revoke all on function private.handle_deleted_user_profile() from public;

drop trigger if exists on_auth_user_deleted_profile on auth.users;

create trigger on_auth_user_deleted_profile
after delete on auth.users
for each row
execute function private.handle_deleted_user_profile();

