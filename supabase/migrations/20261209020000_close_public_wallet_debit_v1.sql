-- Re-close public.wallet_debit for client roles.
--
-- 20261004000000_revoke_self_serve_wallet_minting_v1 revoked wallet_credit and
-- wallet_debit from public, anon and authenticated, then granted only
-- service_role. Every migration in this repository after that point leaves the
-- revoke in force: replaying the chain on a throwaway database ends with
-- authenticated_can_execute = false.
--
-- Production does not match. Its ACL for public.wallet_debit is
--
--   postgres=X/postgres | service_role=X/postgres
--     | anon=X/postgres | authenticated=X/postgres
--
-- which no migration here produces, so the grant was applied by hand. The
-- sibling wrapper wallet_credit still carries only postgres and service_role,
-- so the change touched wallet_debit alone. This is drift, not a defect in the
-- migration chain, and it is why replaying the repo could not explain it.
--
-- Debit moves money out of the caller's own wallet, so it cannot mint balance,
-- but it must still not be client-callable: it books a debit entry under a
-- caller-chosen idempotency key and reference type, so a client can write
-- arbitrary ledger rows and desynchronise wallet_ledger from the orders meant
-- to justify them. Checkout debits through private.wallet_debit_internal inside
-- create_order_paid, which is SECURITY DEFINER and needs no client grant.
--
-- The REVOKE names PUBLIC as well, because a grant to PUBLIC would survive a
-- revoke aimed only at anon and authenticated.
--
-- Second half of the same hole: 20261209010000_restore_authenticated_private_
-- invoker_targets_v1 also granted authenticated EXECUTE on
-- private.wallet_debit_internal. That undoes 20261120010000_security_audit_
-- hardening_v1, which revoked it on purpose. Nothing needs it:
--
--   * the Flutter client never calls wallet_debit_internal (0 call sites);
--   * every caller is SECURITY DEFINER (create_order_paid, create_pending_order,
--     pay_mini_program, refund_program_order, the settlement and refund paths),
--     and a DEFINER caller runs as the owner, so it does not consult the
--     caller's EXECUTE grant;
--   * private is not an exposed PostgREST schema, so the grant opens no HTTP
--     surface either.
--
-- Leaving it granted would also make the public wrapper redundant: the wrapper
-- is only a convenience over a primitive that the client must not reach.
--
-- No grant is added back for anon or PUBLIC.

revoke execute on function public.wallet_debit(numeric, text, text, text, text)
  from public, anon, authenticated;

revoke execute on function private.wallet_debit_internal(numeric, text, text, text, text)
  from public, anon, authenticated;

grant execute on function public.wallet_debit(numeric, text, text, text, text)
  to service_role;

grant execute on function private.wallet_debit_internal(numeric, text, text, text, text)
  to service_role;
