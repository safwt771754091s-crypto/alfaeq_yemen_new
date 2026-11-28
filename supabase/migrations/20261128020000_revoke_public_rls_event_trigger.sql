-- The RLS auto-enable routine is an event-trigger callback, not an API.
-- It must not be directly callable through PostgREST by anonymous or signed-in users.
revoke all on function public.rls_auto_enable() from public, anon, authenticated;
