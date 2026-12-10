-- Failure paths must fail. A purchase that silently succeeds on bad input is
-- worse than one that errors, because the order is placed and nobody notices.
--
-- Each case returns a verdict string instead of raising, so one expected
-- failure cannot abort the run or hide the others.
begin;

insert into auth.users (id, email) values
  ('11111111-1111-1111-1111-111111111111', 'buyer@sandbox.test'),
  ('22222222-2222-2222-2222-222222222222', 'merchant@sandbox.test')
on conflict (id) do nothing;

insert into public.stores (id, owner_id, name, status) values
  ('store-sandbox-1', '22222222-2222-2222-2222-222222222222', 'Sandbox Store', 'approved')
on conflict (id) do update set status = excluded.status;

insert into public.products (id, store_id, owner_id, name, price, currency, stock, stock_base, status) values
  ('product-sandbox-1', 'store-sandbox-1', '22222222-2222-2222-2222-222222222222',
   'Sandbox Item', 1500.00, 'YER', 3, 3, 'active')
on conflict (id) do update set stock = 3, stock_base = 3;

create or replace function pg_temp.expect_rejection(
  p_label text, p_uid text, p_items jsonb
) returns text language plpgsql as $fn$
declare
  v_error text;
begin
  -- The claim is transaction-local, so it is re-established for every case;
  -- a savepoint rollback in another case would otherwise clear it.
  perform set_config('request.jwt.claim.sub', p_uid, true);
  begin
    perform public.create_order(p_items, 'Sandbox Street 1', 'cash_on_delivery');
    return 'FAIL ' || p_label || ': was accepted but should have been rejected';
  exception when others then
    v_error := sqlerrm;
  end;
  return 'PASS ' || p_label || ': ' || v_error;
end
$fn$;

\echo '--- rejected purchases ---'
select pg_temp.expect_rejection(
  'anonymous caller', '',
  '[{"product_id":"product-sandbox-1","quantity":1}]'::jsonb
) as verdict
union all
select pg_temp.expect_rejection(
  'quantity above stock', '11111111-1111-1111-1111-111111111111',
  '[{"product_id":"product-sandbox-1","quantity":99}]'::jsonb
)
union all
select pg_temp.expect_rejection(
  'unknown product', '11111111-1111-1111-1111-111111111111',
  '[{"product_id":"does-not-exist","quantity":1}]'::jsonb
)
union all
select pg_temp.expect_rejection(
  'empty cart', '11111111-1111-1111-1111-111111111111',
  '[]'::jsonb
);

\echo '--- stock must be untouched by every rejected attempt (expect 3) ---'
select id, stock from public.products where id = 'product-sandbox-1';

\echo '--- orders must be empty (expect 0) ---'
select count(*) as orders_created from public.orders;

rollback;
