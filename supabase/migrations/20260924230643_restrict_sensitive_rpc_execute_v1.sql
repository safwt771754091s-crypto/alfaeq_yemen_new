-- Restrict privileged SECURITY DEFINER RPCs to signed-in clients.
-- The functions retain SECURITY DEFINER because they implement controlled server-side mutations;
-- anonymous/public execution is not required by the Flutter application.
--
-- Some of these RPCs are only defined by a later migration, so a statement here
-- can reference a function that does not exist yet. Each pair is therefore
-- applied only when the function is present; the later file re-issues the same
-- revoke, so nothing is left granted on a fresh rebuild.

do $r$ begin
  if to_regprocedure('public.redeem_merchant_invite(text)') is not null then
    revoke execute on function public.redeem_merchant_invite(text) from public, anon;
    grant execute on function public.redeem_merchant_invite(text) to authenticated;
  end if;
end $r$;
do $r$ begin
  if to_regprocedure('public.transition_order(text,text,text)') is not null then
    revoke execute on function public.transition_order(text,text,text) from public, anon;
    grant execute on function public.transition_order(text,text,text) to authenticated;
  end if;
end $r$;
do $r$ begin
  if to_regprocedure('public.wallet_credit(numeric,text,text,text,text)') is not null then
    revoke execute on function public.wallet_credit(numeric,text,text,text,text) from public, anon;
    grant execute on function public.wallet_credit(numeric,text,text,text,text) to authenticated;
  end if;
end $r$;
do $r$ begin
  if to_regprocedure('public.wallet_debit(numeric,text,text,text,text)') is not null then
    revoke execute on function public.wallet_debit(numeric,text,text,text,text) from public, anon;
    grant execute on function public.wallet_debit(numeric,text,text,text,text) to authenticated;
  end if;
end $r$;
do $r$ begin
  if to_regprocedure('public.assign_order_driver(text,text)') is not null then
    revoke execute on function public.assign_order_driver(text,text) from public, anon;
    grant execute on function public.assign_order_driver(text,text) to authenticated;
  end if;
end $r$;
do $r$ begin
  if to_regprocedure('public.create_order(jsonb,text,text,double precision,double precision)') is not null then
    revoke execute on function public.create_order(jsonb,text,text,double precision,double precision) from public, anon;
    grant execute on function public.create_order(jsonb,text,text,double precision,double precision) to authenticated;
  end if;
end $r$;
