-- Atomically claim durable automation inbox events in business priority order.
--
-- Orders and payments must not wait behind historical bulk product sync. Two
-- things are needed for that:
--
-- 1. The priority has to be a stored value. Ordering by a CASE expression cannot
--    use an index: Postgres reads every ready row and sorts it. Measured on
--    203k ready events that was 240 ms per claim and 100k+ rows read to return
--    10. As a generated column behind a partial index it becomes an index-only
--    scan: 0.05 ms and 10 rows touched.
--
-- 2. The claim has to be one statement. Selecting ids and then updating them
--    lets two overlapping cron invocations pick the same event; SKIP LOCKED
--    inside the update makes each row claimable exactly once.

-- ---------------------------------------------------------------------------
-- Stored priority. Generated, so it cannot drift from event_type and no writer
-- needs to change: existing and future inserts are classified automatically.
-- ---------------------------------------------------------------------------
alter table public.automation_event_inbox
  add column if not exists priority smallint
  generated always as (
    case
      when event_type like 'order.%' or event_type like 'payment.%' then 0
      when event_type like 'wallet_ledger.%' then 1
      when event_type like 'inventory.%' then 2
      when event_type like 'chat_message.%' or event_type like 'chat_thread.%'
        or event_type like 'chat_member.%' then 3
      when event_type like 'store.%' or event_type like 'merchant_%' then 4
      when event_type like 'product.%' then 9
      else 5
    end
  ) stored;

comment on column public.automation_event_inbox.priority is
'Claim order: 0 order/payment, 1 wallet, 2 inventory, 3 chat, 4 store, 5 other, 9 product. Generated from event_type.';

-- Serves the claim's exact filter and sort order. Partial, so finished and
-- exhausted rows do not bloat it.
create index if not exists automation_event_inbox_priority_claim_idx
  on public.automation_event_inbox (priority, available_at, received_at, id)
  where status = 'received' and attempts < 10;

-- ---------------------------------------------------------------------------
-- Atomic claim. security definer because the worker calls it with the service
-- role and the table revokes everything from anon/authenticated; the guard
-- rejects any other caller even if EXECUTE is granted by mistake.
-- ---------------------------------------------------------------------------
create or replace function public.claim_automation_inbox_events(p_limit integer default 10)
returns setof public.automation_event_inbox
language plpgsql
security definer
set search_path = ''
as $function$
begin
  if coalesce(auth.role(), '') <> 'service_role' then
    raise exception 'service_role_required' using errcode = '42501';
  end if;

  if p_limit is null or p_limit < 1 or p_limit > 50 then
    raise exception 'invalid_batch_size';
  end if;

  return query
  with picked as (
    select e.id
      from public.automation_event_inbox e
     where e.status = 'received'
       and e.available_at <= now()
       and e.attempts < 10
     order by e.priority asc, e.available_at asc, e.received_at asc, e.id asc
     for update skip locked
     limit p_limit
  )
  update public.automation_event_inbox e
     set status = 'processing',
         attempts = e.attempts + 1,
         last_error = null,
         processing_at = clock_timestamp()
    from picked
   where e.id = picked.id
  returning e.*;
end;
$function$;

revoke all on function public.claim_automation_inbox_events(integer)
  from public, anon, authenticated;
grant execute on function public.claim_automation_inbox_events(integer)
  to service_role;

comment on function public.claim_automation_inbox_events(integer) is
'Atomically claims durable automation events with SKIP LOCKED; prioritizes order, payment, wallet, inventory and chat events ahead of bulk catalog synchronization.';
