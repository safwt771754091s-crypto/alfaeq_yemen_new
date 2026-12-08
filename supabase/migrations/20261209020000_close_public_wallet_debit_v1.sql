-- Re-close public.wallet_debit for client roles.
--
-- 20261004000000_revoke_self_serve_wallet_minting_v1 revoked wallet_credit and
-- wallet_debit from public, anon and authenticated, then granted only
-- service_role. 20261203003243_restrict_private_schema_client_execute_v1 ran
-- `REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA private FROM PUBLIC, anon,
-- authenticated`, and that statement also stripped what authenticated inherited
-- from PUBLIC on public.wallet_debit, so the wrapper stopped working. The repair
-- that followed re-granted the private internals and, with them, restored the
-- client path to wallet_debit.
--
-- wallet_credit came back closed; wallet_debit came back open. The diagnostic
-- reports it as `money-minting wrappers: wallet_debit ... OPEN`.
--
-- Debit moves money out of the caller's own wallet, so it cannot mint balance,
-- but it must still not be client-callable: it books a debit entry with a
-- caller-chosen idempotency key and reference type, which lets a client write
-- arbitrary ledger rows and desynchronise wallet_ledger from the orders that
-- are supposed to justify it. Checkout debits through
-- private.wallet_debit_internal inside create_order_paid, which is SECURITY
-- DEFINER and does not need this grant.
--
-- No grant is added back for anon or PUBLIC.

revoke execute on function public.wallet_debit(numeric, text, text, text, text)
  from public, anon, authenticated;

grant execute on function public.wallet_debit(numeric, text, text, text, text)
  to service_role;
