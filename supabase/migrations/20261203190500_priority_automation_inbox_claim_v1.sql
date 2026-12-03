-- Atomically claim durable automation inbox events in business priority order.
-- Orders and payments must not wait behind historical bulk product sync events.
create index if not exists automation_event_inbox_claim_idx
  on public.automation_event_inbox (available_at, received_at, id)
  where status = 'received' and attempts < 10;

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
     order by
       case
         when e.event_type like 'order.%' or e.event_type like 'payment.%' then 0
         when e.event_type like 'wallet_ledger.%' then 1
         when e.event_type like 'inventory.%' then 2
         when e.event_type like 'chat_message.%' or e.event_type like 'chat_thread.%'
           or e.event_type like 'chat_member.%' then 3
         when e.event_type like 'store.%' or e.event_type like 'merchant_%' then 4
         when e.event_type like 'product.%' then 9
         else 5
       end,
       e.available_at asc,
       e.received_at asc,
       e.id asc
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
