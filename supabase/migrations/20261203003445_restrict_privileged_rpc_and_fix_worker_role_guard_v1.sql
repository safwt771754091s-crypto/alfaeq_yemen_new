-- Keep payment settlement and provider metadata writes server-only.
REVOKE ALL ON FUNCTION public.attach_payment_provider(text, text, text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.attach_payment_provider(text, text, text)
  TO service_role;

REVOKE ALL ON FUNCTION public.mark_order_paid(text, text, text, numeric, text, jsonb)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.mark_order_paid(text, text, text, numeric, text, jsonb)
  TO service_role;

-- Operation snapshots are internal primitives, not client RPC endpoints.
REVOKE ALL ON FUNCTION public.begin_operation_snapshot(text, text, text, text, jsonb)
  FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.complete_operation_snapshot(uuid, jsonb)
  FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.revert_operation_snapshot(uuid, jsonb)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.begin_operation_snapshot(text, text, text, text, jsonb)
  TO service_role;
GRANT EXECUTE ON FUNCTION public.complete_operation_snapshot(uuid, jsonb)
  TO service_role;
GRANT EXECUTE ON FUNCTION public.revert_operation_snapshot(uuid, jsonb)
  TO service_role;

-- AI and legacy automation queue claiming are server-worker operations.
REVOKE ALL ON FUNCTION public.claim_ai_task_for_execution(uuid, text, text, text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_ai_task_for_execution(uuid, text, text, text)
  TO service_role;

REVOKE ALL ON FUNCTION public.claim_automation_events(integer, text)
  FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.finish_automation_event(bigint, boolean, text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_automation_events(integer, text)
  TO service_role;
GRANT EXECUTE ON FUNCTION public.finish_automation_event(bigint, boolean, text)
  TO service_role;

-- SECURITY DEFINER changes current_user to the function owner. Check the JWT
-- role claim instead so legitimate service-role workers are accepted.
DO $$
DECLARE
  v_def text;
BEGIN
  SELECT pg_get_functiondef('public.claim_automation_events(integer,text)'::regprocedure)
    INTO v_def;
  IF position('if current_user <> ''service_role'' then' in v_def) > 0 THEN
    v_def := replace(v_def,
      'if current_user <> ''service_role'' then',
      'if coalesce(auth.role(), '''') <> ''service_role'' then');
    EXECUTE v_def;
  END IF;

  SELECT pg_get_functiondef('public.finish_automation_event(bigint,boolean,text)'::regprocedure)
    INTO v_def;
  IF position('if current_user <> ''service_role'' then' in v_def) > 0 THEN
    v_def := replace(v_def,
      'if current_user <> ''service_role'' then',
      'if coalesce(auth.role(), '''') <> ''service_role'' then');
    EXECUTE v_def;
  END IF;
END
$$;
