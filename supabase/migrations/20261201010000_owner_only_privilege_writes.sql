-- HIGH: role/admin/owner writes must be OWNER-only, not "any platform staff".
--
-- private.protect_user_privileges() only enforced its invariants for callers that
-- were NOT staff.  "Staff" was delegated to private.is_platform_staff(), which is
-- true for admin too.  Because public.users has a self-service UPDATE policy
-- (uid = auth.uid()), an ordinary admin could PATCH their own row and promote
-- themselves to owner — the one role the product reserves for the founder.
--
-- Reproduced on PostgreSQL 17 against this exact wiring:
--   as uid(admin): update public.users set role='owner', owner=true where uid = self
--   before: role=admin owner=f   after: role=owner owner=t   (promotion persisted)
--
-- Fix: the trigger allows a role/admin/owner/developer/access_level change only
-- when the caller is the master owner (or the server-side service_role key).
-- Everything else keeps its previous values and only non-privileged columns are
-- written.  This also closes the matching holes in the default grant path: the
-- permissions trigger only fires "after update of owner, admin, role", so with
-- the UPDATE rejected, no privilege rows are seeded either.
--
-- The admin-users Edge Function already refuses staff-role grants to non-owners,
-- so the SQL invariant and the API contract now agree.

create or replace function private.protect_user_privileges()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, public, auth, private
as $$
declare
  is_owner boolean;
  allow_merchant boolean;
begin
  -- Deliberately NOT private.is_master_owner(): that helper also returns true
  -- for admin (see 20261025040000_master_bank_deposits_v1.sql), which is the
  -- exact privilege this trigger must withhold. Only a true owner row, or a
  -- server-side session, may rewrite privileged columns.
  --
  -- auth.role() is NULL for a direct database session (migrations, SQL editor,
  -- psql). Comparing it to 'service_role' would then yield NULL rather than
  -- false, so owner seeding done from SQL would be reverted *silently* — the
  -- trigger must recognise the trusted direct connections explicitly. Note this
  -- has to use session_user, not current_user: SECURITY DEFINER rewrites
  -- current_user to the function owner, and PostgREST connects as
  -- 'authenticator' before switching to anon/authenticated/service_role, so a
  -- leftover direct session is exactly what session_user still names here.
  --
  -- Every branch must be a total boolean. With a bare `auth.role() = ...` the
  -- whole expression is NULL whenever auth.role() is NULL, and `if not is_owner`
  -- then evaluates to false instead of true — the guard would fail OPEN and let
  -- an unknown session promote itself. coalesce() keeps it fail-closed.
  is_owner := coalesce(auth.role(), '') = 'service_role'
    or (auth.role() is null
        and coalesce(session_user in ('postgres', 'supabase_admin', 'supabase_auth_admin'), false))
    or exists (
      select 1 from public.users u
      where u.uid = auth.uid()::text
        and coalesce(u.owner, false)
        and u.role = 'owner'
    );

  -- Merchant self-promotion is an explicit, narrow exception used by invite
  -- redemption; it may set role='merchant' but nothing else.
  allow_merchant := coalesce(current_setting('app.allow_merchant_promotion', true), '') = 'on'
    and coalesce(new.role, '') = 'merchant';

  if not is_owner then
    if not allow_merchant then
      new.role := old.role;
    end if;
    new.admin := old.admin;
    new.owner := old.owner;
    new.developer := old.developer;
    new.access_level := old.access_level;
  end if;

  new.updated_at := now();
  return new;
end;
$$;

revoke all on function private.protect_user_privileges() from public;
