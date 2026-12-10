-- End-to-end purchase on a throwaway local Postgres.
-- Every id is a literal so the run is repeatable and leaves no fixtures behind.
begin;

insert into auth.users (id, email) values
  ('11111111-1111-1111-1111-111111111111', 'buyer@sandbox.test'),
  ('22222222-2222-2222-2222-222222222222', 'merchant@sandbox.test')
on conflict (id) do nothing;

-- Act as the signed-in buyer: this is how Supabase fills auth.uid().
-- public.users was created by the auth trigger, so only the display name is set.
select set_config('request.jwt.claim.sub', '11111111-1111-1111-1111-111111111111', true);
select set_config('request.jwt.claim.role', 'authenticated', true);

update public.users set name = 'Sandbox Buyer'
where uid = '11111111-1111-1111-1111-111111111111';

insert into public.stores (id, owner_id, name, status) values
  ('store-sandbox-1', '22222222-2222-2222-2222-222222222222', 'Sandbox Store', 'approved')
on conflict (id) do update set status = excluded.status;

insert into public.products (id, store_id, owner_id, name, price, currency, stock, stock_base, status) values
  ('product-sandbox-1', 'store-sandbox-1', '22222222-2222-2222-2222-222222222222',
   'Sandbox Item', 1500.00, 'YER', 10, 10, 'active')
on conflict (id) do update set stock = 10, stock_base = 10, price = 1500.00;

-- Act as the signed-in buyer: this is how Supabase fills auth.uid().
select set_config('request.jwt.claim.sub', '11111111-1111-1111-1111-111111111111', true);
select set_config('request.jwt.claim.role', 'authenticated', true);

\echo '--- calling create_order ---'
select public.create_order(
  '[{"product_id":"product-sandbox-1","quantity":2}]'::jsonb,
  'Sandbox Street 1',
  'cash_on_delivery'
) as order_id;

\echo '--- resulting order ---'
select id, customer_id, merchant_id, merchant_ids, status, total, currency,
       payment_method, jsonb_array_length(items) as line_count
from public.orders order by created_at desc limit 1;

\echo '--- stock after purchase (expected 8) ---'
select id, stock, sold_quantity from public.products where id = 'product-sandbox-1';

rollback;
