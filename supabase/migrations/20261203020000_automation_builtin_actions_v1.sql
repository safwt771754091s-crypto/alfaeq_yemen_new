-- Automation stops depending on an external n8n webhook.
--
-- The worker forwarded every event to the single row in automation_endpoints (id='n8n').
-- That host returns 404 for the whole domain, so since 2026-10-04 every event was retried
-- 10 times and marked failed: 7642 rows, 0 processed. Business data was never lost (order and
-- inventory writes happen in their own transactions, and notifications are created by
-- database triggers), but no automation side effect ever ran.
--
-- The worker now executes a built-in action per event type and only calls the external
-- endpoint when one is actually reachable. This migration adds the bookkeeping the worker
-- needs to report what it did.
--
-- Deleting the endpoint row was rejected: automation_event_inbox_worker_dispatch reads its
-- shared_secret to authenticate the pg_net call, so removing it would silently stop the
-- worker from ever being invoked.

alter table public.automation_event_inbox
  add column if not exists action text,
  add column if not exists action_result jsonb;

alter table public.automation_events
  add column if not exists action text,
  add column if not exists action_result jsonb;

comment on column public.automation_event_inbox.action is
  'Built-in handler the worker ran for this event, e.g. order.notify. Null when the event only used the external endpoint.';
comment on column public.automation_event_inbox.action_result is
  'Outcome of the built-in handler: { ok, skipped?, ... } so a processed row says what it did.';

-- Failed rows hit the attempts cap (10), and the worker only claims attempts < 10. Release
-- them so they can be replayed once the built-in handlers exist.
update public.automation_event_inbox
   set status = 'received',
       attempts = 0,
       available_at = now(),
       processing_at = null,
       last_error = null
 where status = 'failed';

-- Rows stuck in processing after a crashed worker never returned to the queue.
update public.automation_event_inbox
   set status = 'received',
       processing_at = null,
       available_at = now()
 where status = 'processing'
   and processing_at < now() - interval '5 minutes';

update public.automation_events
   set status = 'pending'
 where status = 'processing';

create index if not exists automation_event_inbox_claim_idx
  on public.automation_event_inbox (status, available_at, received_at)
  where status = 'received';
