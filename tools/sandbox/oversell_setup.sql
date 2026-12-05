-- Two buyers racing for the last unit. Without row locking both succeed and the
-- store oversells. This runs the two transactions on separate connections so
-- they genuinely interleave instead of sharing a snapshot.
\echo '--- setup: one unit left ---'
begin;
insert into auth.users (id, email) values
  ('11111111-1111-1111-1111-111111111111', 'buyer1@sandbox.test'),
  ('33333333-3333-3333-3333-333333333333', 'buyer2@sandbox.test'),
  ('22222222-2222-2222-2222-222222222222', 'merchant@sandbox.test')
on conflict (id) do nothing;

insert into public.stores (id, owner_id, name, status) values
  ('store-sandbox-1', '22222222-2222-2222-2222-222222222222', 'Sandbox Store', 'approved')
on conflict (id) do update set status = excluded.status;

insert into public.products (id, store_id, owner_id, name, price, currency, stock, stock_base, status) values
  ('product-sandbox-1', 'store-sandbox-1', '22222222-2222-2222-2222-222222222222',
   'Last Unit', 1500.00, 'YER', 1, 1, 'active')
on conflict (id) do update set stock = 1, stock_base = 1;

select id, stock from public.products where id = 'product-sandbox-1';
commit;
