-- AI run completion and stale-event recovery are backend worker operations.
-- The 4-argument form was superseded by the 6-argument one; it is still
-- referenced because production carried both. Guarded so a rebuild, which only
-- has the current signature, does not stop here.
DO $g$ BEGIN
  IF to_regprocedure('public.complete_ai_agent_run(uuid, text, jsonb, text)') IS NOT NULL THEN
    REVOKE ALL ON FUNCTION public.complete_ai_agent_run(uuid, text, jsonb, text)
      FROM PUBLIC, anon, authenticated;
    GRANT EXECUTE ON FUNCTION public.complete_ai_agent_run(uuid, text, jsonb, text)
      TO service_role;
  END IF;
END $g$;
REVOKE ALL ON FUNCTION public.complete_ai_agent_run(uuid, text, jsonb, text, text, text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.complete_ai_agent_run(uuid, text, jsonb, text, text, text)
  TO service_role;

REVOKE ALL ON FUNCTION public.reap_stale_automation_inbox(integer)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.reap_stale_automation_inbox(integer)
  TO service_role;

-- Order checkout requires a signed-in customer; anonymous callers are not valid.
REVOKE EXECUTE ON FUNCTION public.create_pending_order(jsonb, text, text, text, double precision, double precision)
  FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.create_pending_order(jsonb, text, text, text, double precision, double precision)
  TO authenticated, service_role;
