-- Provision a wallet alongside the profile when an auth user is created.
--
-- Before this, nothing created a public.wallets row on signup: there was no trigger and the
-- client never inserts one. Every new account therefore started without a wallet, so any
-- payment path that expects one had to handle its absence. Existing rows follow the
-- convention account_id = 'acct-<uid>-customer', account_type = 'customer', currency USD,
-- zero balance; this trigger reproduces exactly that.
--
-- Backfill is separate and explicit (see the companion statement at the bottom) so the
-- trigger stays cheap and idempotent: on conflict do nothing makes a retried signup safe.

create or replace function private.handle_new_user_profile()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_name text;
  v_provider text;
begin
  v_name := coalesce(
    nullif(trim(new.raw_user_meta_data->>'full_name'), ''),
    nullif(trim(new.raw_user_meta_data->>'name'), ''),
    ''
  );
  v_provider := coalesce(new.raw_app_meta_data->>'provider', 'email');

  insert into public.users (
    uid, email, name, role, metadata, updated_at
  )
  values (
    new.id::text,
    new.email,
    v_name,
    'customer',
    jsonb_build_object('provider', v_provider),
    now()
  )
  on conflict (uid) do update
    set email = excluded.email,
        name = case
          when nullif(excluded.name, '') is not null then excluded.name
          else public.users.name
        end,
        updated_at = now();

  insert into public.wallets (
    uid, currency, status, available_balance, account_id, account_type, owner_uid
  )
  values (
    new.id::text,
    'USD',
    'active',
    0,
    'acct-' || new.id::text || '-customer',
    'customer',
    new.id::text
  )
  on conflict (uid) do nothing;

  return new;
end;
$$;

-- Accounts created before this migration have no wallet. Give them one, using the same
-- convention. Balances are untouched: this only inserts rows that are missing.
insert into public.wallets (
  uid, currency, status, available_balance, account_id, account_type, owner_uid
)
select
  u.uid,
  'USD',
  'active',
  0,
  'acct-' || u.uid || '-customer',
  'customer',
  u.uid
from public.users u
left join public.wallets w on w.uid = u.uid
where w.uid is null
on conflict (uid) do nothing;
