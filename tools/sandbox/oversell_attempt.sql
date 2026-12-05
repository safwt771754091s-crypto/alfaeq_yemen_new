-- One buyer's attempt, run on its own connection. $1 is the buyer uid.
begin;
select set_config('request.jwt.claim.sub', :'uid', true);
select public.create_order(
  '[{"product_id":"product-sandbox-1","quantity":1}]'::jsonb,
  'Sandbox Street 1',
  'cash_on_delivery'
) as order_id;
select pg_sleep(0.5);
commit;
