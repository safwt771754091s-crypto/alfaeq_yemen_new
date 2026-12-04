-- Platform functions that a hosted Supabase project provides but the bare
-- supabase/postgres image does not. Local replay harness only: never applied
-- to a project, and not a migration.
--
-- auth.uid() exists in the image; auth.jwt() does not. The migrations read JWT
-- claims through auth.jwt(), so without this every policy that inspects a claim
-- fails with "function auth.jwt() does not exist".
--
-- These mirror what GoTrue installs: claims come from the request.jwt.claims
-- setting that PostgREST sets per request.

create or replace function auth.jwt()
returns jsonb
language sql
stable
as $function$
  select coalesce(
    nullif(current_setting('request.jwt.claim', true), ''),
    nullif(current_setting('request.jwt.claims', true), '')
  )::jsonb;
$function$;

create or replace function auth.role()
returns text
language sql
stable
as $function$
  select coalesce(
    nullif(current_setting('request.jwt.claim.role', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role')
  );
$function$;

create or replace function auth.email()
returns text
language sql
stable
as $function$
  select coalesce(
    nullif(current_setting('request.jwt.claim.email', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'email')
  );
$function$;
