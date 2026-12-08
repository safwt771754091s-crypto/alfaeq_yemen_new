-- Calls the customer paths as the `authenticated` role, not as postgres.
--
-- purchase_scenario.sql only sets request.jwt.claim.*, so it runs with superuser
-- privileges and passes even when every grant is wrong. Supabase really connects
-- as `authenticated`, so this script switches role first and lets RLS and the
-- function grants decide the outcome.
begin;

insert into auth.users (id, email) values
  ('11111111-1111-1111-1111-111111111111', 'buyer@sandbox.test'),
  ('22222222-2222-2222-2222-222222222222', 'merchant@sandbox.test')
on conflict (id) do nothing;

update public.users set name = 'Sandbox Buyer'
where uid = '11111111-1111-1111-1111-111111111111';

insert into public.stores (id, owner_id, name, status) values
  ('store-sandbox-1', '22222222-2222-2222-2222-222222222222', 'Sandbox Store', 'approved')
on conflict (id) do update set status = excluded.status;

insert into public.products (id, store_id, owner_id, name, price, currency, stock, stock_base, status) values
  ('product-sandbox-1', 'store-sandbox-1', '22222222-2222-2222-2222-222222222222',
   'Sandbox Item', 1500.00, 'YER', 10, 10, 'active')
on conflict (id) do update set stock = 10, stock_base = 10, price = 1500.00;

select set_config('request.jwt.claim.sub', '11111111-1111-1111-1111-111111111111', true);
select set_config('request.jwt.claim.role', 'authenticated', true);

set local role authenticated;

\echo '--- create_order as authenticated ---'
select public.create_order(
  '[{"product_id":"product-sandbox-1","quantity":2}]'::jsonb,
  'Sandbox Street 1',
  'cash_on_delivery'
) as order_id;

\echo '--- ensure_my_wallet as authenticated ---'
select public.ensure_my_wallet('YER', 'customer') as wallet;

\echo '--- wallet_deposit_create as authenticated ---'
select public.wallet_deposit_create('YER', 5000, 'SANDBOX-RECEIPT-1', 'receipts/sandbox-1.jpg', null) as deposit;

\echo '--- stock after purchase (expected 8) ---'
reset role;
select id, stock, sold_quantity from public.products where id = 'product-sandbox-1';

rollback;
