-- Restrict master-only operations to the actual platform owner.
-- Administrators remain platform staff, but cannot manage owner permissions,
-- bank accounts, or owner-only deposit review operations.
create or replace function private.is_master_owner()
returns boolean
language sql
stable
security definer
set search_path = pg_catalog, public, auth, private
as $$
  select exists (
    select 1
    from public.users u
    where u.uid = auth.uid()::text
      and (coalesce(u.owner, false) or u.role = 'owner')
  );
$$;

revoke all on function private.is_master_owner() from public, anon;
grant execute on function private.is_master_owner() to authenticated, service_role;
