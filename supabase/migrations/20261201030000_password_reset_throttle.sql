-- Throttle password-recovery mail.
--
-- request-password-reset is unauthenticated by necessity and always answers
-- `{ok:true}`, so nothing in the response limits it. Without a server-side cap
-- anyone can loop it: every call that reaches the mail path mints a recovery
-- link and sends an email, which lets an attacker flood a victim's inbox and
-- burn the Resend quota until legitimate resets stop working.
--
-- The cap is keyed on the address, not the caller: the caller is anonymous and
-- an IP is trivially rotated, but the address being bombed is fixed. Keying on
-- the address also means the throttle cannot be used to probe for accounts,
-- because the response never differs.
--
-- Only the service role may call this. Granting it to `authenticated` would let
-- any signed-in user suppress another person's password reset.

create table if not exists private.password_reset_throttle (
  email_key text primary key,
  window_start timestamptz not null,
  request_count integer not null,
  last_sent_at timestamptz not null
);

create index if not exists password_reset_throttle_window_idx
  on private.password_reset_throttle (window_start);

alter table private.password_reset_throttle enable row level security;
revoke all on private.password_reset_throttle from anon, authenticated;

comment on table private.password_reset_throttle is
  'Per-address cap on password-recovery mail; written by claim_password_reset.';

-- Returns true when the caller may send this address a recovery mail now.
--
-- One statement so two concurrent requests cannot both pass: the conditional
-- ON CONFLICT DO UPDATE either takes the slot or updates nothing, and an empty
-- RETURNING means the cap held.
create or replace function public.claim_password_reset(p_email text)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_key text := lower(btrim(coalesce(p_email, '')));
  v_ok boolean;
begin
  if v_key = '' then
    return false;
  end if;

  with claimed as (
    insert into private.password_reset_throttle as t
      (email_key, window_start, request_count, last_sent_at)
    values (v_key, now(), 1, now())
    on conflict (email_key) do update
      set request_count = case
            when t.window_start > now() - interval '24 hours' then t.request_count + 1
            else 1
          end,
          window_start = case
            when t.window_start > now() - interval '24 hours' then t.window_start
            else now()
          end,
          last_sent_at = now()
      -- 5 minutes between mails to one address, and 5 per address per day.
      where t.last_sent_at <= now() - interval '5 minutes'
        and (t.window_start <= now() - interval '24 hours' or t.request_count < 5)
    returning 1
  )
  select exists(select 1 from claimed) into v_ok;

  -- Bounded growth: unique addresses are cheap to invent, so drop old rows now
  -- and then instead of keeping one per address forever.
  if random() < 0.01 then
    delete from private.password_reset_throttle
     where window_start < now() - interval '30 days';
  end if;

  return v_ok;
end;
$$;

revoke all on function public.claim_password_reset(text) from public, anon, authenticated;
grant execute on function public.claim_password_reset(text) to service_role;

comment on function public.claim_password_reset(text) is
  'Service-role only: reserve one password-recovery mail for an address.';
