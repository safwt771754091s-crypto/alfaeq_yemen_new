-- Make the automation audit write atomic.
--
-- automation-worker used to decide "has this event been recorded?" with a SELECT
-- followed by an INSERT in a separate request. That closes the sequential retry
-- window and nothing else:
--
--   worker A: SELECT -> no row
--   worker B: SELECT -> no row          (claim lease expired, or two workers
--   worker A: INSERT                       overlapping after a stale-claim reap)
--   worker B: INSERT                    -> two audit rows for one event
--
-- The check and the write must happen in one transaction, and two transactions
-- racing on the same event must not both pass the check. This migration adds one
-- function that does both under a transaction-scoped advisory lock keyed on
-- (action, event_id), so a second caller waits, then sees the first row and
-- reports it instead of inserting again.
--
-- A partial unique index was the other candidate. It was rejected for two
-- reasons: it would abort the whole worker batch on a duplicate (the insert
-- raises, the caller has to catch a 23505 per event), and it makes the shared
-- audit_logs table reject writes from anything else that ever reuses an event_id.
-- The lock keeps the invariant inside the one function that needs it.

-- ---------------------------------------------------------------------------
-- Refuse to install on data that already violates the invariant.
--
-- Existing rows are not rewritten. If the live table already contains two audit
-- rows for the same (action, event_id), this migration stops with a readable
-- message and the owner decides which row to keep. Silently deduplicating a
-- shared audit table would destroy evidence.
-- ---------------------------------------------------------------------------
do $$
declare
  v_duplicates integer;
  v_sample text;
begin
  select count(*), string_agg(key, ', ')
    into v_duplicates, v_sample
    from (
      select action || ' / ' || (details->>'event_id') as key
        from public.audit_logs
       where details ? 'event_id'
         and coalesce(details->>'event_id', '') <> ''
       group by action, details->>'event_id'
      having count(*) > 1
       limit 10
    ) d;

  if v_duplicates > 0 then
    raise exception
      'audit_logs already holds % duplicated (action, event_id) pair(s): %. Resolve them before applying this migration.',
      v_duplicates, v_sample
      using errcode = 'unique_violation';
  end if;
end;
$$;

-- ---------------------------------------------------------------------------
-- Atomic "record this automation action once per event".
--
-- Returns { recorded: true,  audit_id: <id> }  when this call wrote the row.
-- Returns { recorded: false, audit_id: <id> }  when the event was already
--                                              recorded, including by a
--                                              concurrent caller.
--
-- An empty or missing event_id is not deduplicated: there is no key to compare,
-- and two unrelated events must never collapse into one. Those calls always
-- insert, which matches what the worker did before for keyless events.
-- ---------------------------------------------------------------------------
create or replace function public.record_automation_audit(
  p_action text,
  p_event_id text,
  p_details jsonb,
  p_source text default 'automation-worker',
  p_target_uid text default null
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
declare
  v_event_id text := nullif(btrim(coalesce(p_event_id, '')), '');
  v_action   text := nullif(btrim(coalesce(p_action, '')), '');
  v_details  jsonb := coalesce(p_details, '{}'::jsonb);
  v_id       bigint;
begin
  if v_action is null then
    raise exception 'record_automation_audit: p_action is required' using errcode = 'invalid_parameter_value';
  end if;

  if v_event_id is null then
    insert into public.audit_logs (action, result, source, target_uid, details)
    values (v_action, 'success', coalesce(p_source, 'automation-worker'), p_target_uid, v_details)
    returning id into v_id;
    return jsonb_build_object('recorded', true, 'audit_id', v_id);
  end if;

  -- Two-argument form of the lock, so the key is a single bigint and cannot
  -- collide across unrelated (action, event) pairs.
  perform pg_advisory_xact_lock(
    hashtextextended('automation_audit:' || v_action || ':' || v_event_id, 0)
  );

  select id into v_id
    from public.audit_logs
   where action = v_action
     and details->>'event_id' = v_event_id
   limit 1;

  if v_id is not null then
    return jsonb_build_object('recorded', false, 'audit_id', v_id);
  end if;

  insert into public.audit_logs (action, result, source, target_uid, details)
  values (v_action, 'success', coalesce(p_source, 'automation-worker'), p_target_uid,
          v_details || jsonb_build_object('event_id', v_event_id))
  returning id into v_id;

  return jsonb_build_object('recorded', true, 'audit_id', v_id);
end;
$$;

comment on function public.record_automation_audit(text, text, jsonb, text, text) is
  'Records one automation audit row per (action, event_id) atomically. Callers get recorded=false when the event was already recorded, so a retry or a concurrent worker never appends a second row.';

-- service_role only: this function writes the audit trail with definer rights.
revoke all on function public.record_automation_audit(text, text, jsonb, text, text) from public, anon, authenticated;
grant execute on function public.record_automation_audit(text, text, jsonb, text, text) to service_role;
