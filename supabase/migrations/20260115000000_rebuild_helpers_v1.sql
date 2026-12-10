-- Functions that exist in the live project but that no migration creates.
--
-- Migrations call these before any file defines them, so a rebuild from the
-- repo alone stops on the first such call. This file is a *forward* definition
-- only: every block is skipped when the function already exists, so applying it
-- to production cannot overwrite the real implementation.
--
-- Sourced from the live catalog (captured by tools/audit_schema.py), not
-- guessed. Functions whose body was never captured are listed at the bottom and
-- deliberately left undefined rather than stubbed with a placeholder.

-- ---------------------------------------------------------------------------
-- current_user_uid(): the caller's uid as text.
--
-- Used inside RLS predicates such as `uid = current_user_uid()`. Those columns
-- are text, and the live function returns text -- returning uuid here would
-- make every predicate fail with "operator does not exist: text = uuid".
-- ---------------------------------------------------------------------------
do $fn$ begin
  if to_regprocedure('public.current_user_uid()') is null then
    execute $ddl$
      create function public.current_user_uid()
      returns text
      language sql stable
      set search_path = pg_catalog, public, auth
      as $$ select auth.jwt()->>'sub' $$
    $ddl$;
  end if;
end $fn$;

-- ---------------------------------------------------------------------------
-- is_platform_staff(): staff check backed by JWT claims and the users table.
--
-- Migrations 20260925010000 and 20260925023000 call it; the file that defines
-- it (20260927011810) runs two days later. The body below is the one that file
-- installs, so this is not a competing definition.
-- ---------------------------------------------------------------------------
do $fn$ begin
  if to_regprocedure('private.is_platform_staff()') is null then
    execute $ddl$
      create function private.is_platform_staff()
      returns boolean
      language sql stable security definer
      set search_path = pg_catalog, public, auth, private
      as $$
        select
          coalesce(auth.jwt()->>'app_role','') in ('admin','owner','developer')
          or coalesce((auth.jwt()->>'admin')::boolean,false)
          or coalesce((auth.jwt()->>'owner')::boolean,false)
          or coalesce((auth.jwt()->>'developer')::boolean,false)
          or coalesce(auth.jwt()->'app_metadata'->>'app_role','') in ('admin','owner','developer')
          or coalesce((auth.jwt()->'app_metadata'->>'admin')::boolean,false)
          or coalesce((auth.jwt()->'app_metadata'->>'owner')::boolean,false)
          or coalesce((auth.jwt()->'app_metadata'->>'developer')::boolean,false)
          or exists (
            select 1 from public.users u
            where u.uid = auth.uid()::text
              and (coalesce(u.owner,false) or coalesce(u.admin,false)
                   or coalesce(u.developer,false)
                   or u.role in ('owner','admin','developer'))
          );
      $$
    $ddl$;
  end if;
end $fn$;

-- ---------------------------------------------------------------------------
-- Still undefined on purpose.
--
-- These are called by migrations but their bodies were never captured, and
-- nothing in the repo describes what they do:
--
--   public.create_support_thread(text)
--   public.adjust_product_inventory(text, numeric)
--   public.rls_auto_enable()
--
-- Inventing a body would let a rebuild pass while shipping behaviour that
-- differs from production, which is worse than a visible failure. Capture them
-- with tools/audit_schema.py --functions and add them here with the same
-- skip-if-exists guard.
