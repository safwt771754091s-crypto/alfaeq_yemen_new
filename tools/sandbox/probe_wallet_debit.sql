-- Recreate the roles PostgREST uses.
create role anon nologin;
create role authenticated nologin;
create role service_role nologin;

-- Stand in for auth.uid() so the bodies compile.
create schema auth;
create or replace function auth.uid() returns uuid language sql as $$ select null::uuid $$;

create schema private;
create table public.wallets(uid text primary key, available_balance numeric, currency text);
create table public.wallet_ledger(wallet_uid text, user_id text, entry_type text, amount numeric,
                                  balance_after numeric, reference_type text, reference_id text,
                                  idempotency_key text);

-- The private internal: SECURITY DEFINER, bound to auth.uid().
create or replace function private.wallet_debit_internal(p_amount numeric, p_currency text default 'YER',
  p_idempotency_key text default null, p_reference_type text default null, p_reference_id text default null)
returns numeric language plpgsql security definer set search_path = pg_catalog, public, auth, private
as $$
declare w public.wallets%rowtype; b numeric;
begin
  if auth.uid() is null or p_amount <= 0 or p_idempotency_key is null then
    raise exception 'invalid wallet operation';
  end if;
  select * into w from public.wallets where uid = auth.uid()::text for update;
  if w.uid is null or w.available_balance < p_amount then
    raise exception 'insufficient wallet balance';
  end if;
  b := w.available_balance - p_amount;
  update public.wallets set available_balance = b where uid = w.uid;
  insert into public.wallet_ledger(wallet_uid,user_id,entry_type,amount,balance_after,reference_type,reference_id,idempotency_key)
  values(w.uid, auth.uid()::text,'debit',p_amount,b,p_reference_type,p_reference_id,p_idempotency_key);
  return b;
end $$;

-- The public wrapper: SECURITY INVOKER, delegating to the private one.
create or replace function public.wallet_debit(p_amount numeric, p_currency text default 'YER',
  p_idempotency_key text default null, p_reference_type text default null, p_reference_id text default null)
returns numeric language sql security invoker set search_path=''
as $$ select private.wallet_debit_internal(p_amount,p_currency,p_idempotency_key,p_reference_type,p_reference_id) $$;

-- Step 1: the 20261004 minting fix.
revoke execute on function public.wallet_debit(numeric,text,text,text,text) from public, anon, authenticated;
grant  execute on function public.wallet_debit(numeric,text,text,text,text) to service_role;

-- Step 2: the 20261203 hardening, then the repair that re-granted the internals.
revoke execute on all functions in schema private from public, anon, authenticated;
grant execute on function private.wallet_debit_internal(numeric,text,text,text,text) to authenticated;
-- Production also has this for the server path; the repair above only touched
-- authenticated, so mirror what the live database actually has.
grant execute on function private.wallet_debit_internal(numeric,text,text,text,text) to service_role;

\echo '=== A: after the migrations in this repo'
select has_function_privilege('authenticated','public.wallet_debit(numeric,text,text,text,text)','execute')
  as authenticated_can_execute;

-- Step 3: the out-of-band grant measured on production. No migration in this
-- repo contains it, so it was applied by hand. This is the step that reopened
-- the hole, and the repo cannot explain it.
grant execute on function public.wallet_debit(numeric,text,text,text,text) to anon, authenticated;

\echo '=== B: after the out-of-band grant (matches the production ACL)'
select has_function_privilege('authenticated','public.wallet_debit(numeric,text,text,text,text)','execute')
  as authenticated_can_execute,
       has_function_privilege('anon','public.wallet_debit(numeric,text,text,text,text)','execute')
  as anon_can_execute;

-- Step 4: the fix under review.
revoke execute on function public.wallet_debit(numeric,text,text,text,text)
  from public, anon, authenticated;
grant execute on function public.wallet_debit(numeric,text,text,text,text) to service_role;

\echo '=== C: after 20261209020000_close_public_wallet_debit_v1'
select has_function_privilege('authenticated','public.wallet_debit(numeric,text,text,text,text)','execute')
  as authenticated_can_execute,
       has_function_privilege('anon','public.wallet_debit(numeric,text,text,text,text)','execute')
  as anon_can_execute,
       has_function_privilege('service_role','public.wallet_debit(numeric,text,text,text,text)','execute')
  as service_role_can_execute;

-- The server path must survive: checkout still debits through this internal.
\echo '=== D: the server path still works'
select has_function_privilege('service_role','private.wallet_debit_internal(numeric,text,text,text,text)','execute')
  as service_role_can_execute_internal;
