-- Restore authenticated EXECUTE only for private SECURITY DEFINER functions
-- reached by existing authenticated SECURITY INVOKER public wrappers.
--
-- Each target was inspected in production: the function itself binds operations
-- to auth.uid() or checks platform-staff/participant authorization.
-- Do NOT grant wallet_credit_internal: its public wrapper is intentionally
-- revoked to prevent self-service wallet minting.
-- Do NOT grant wallet_debit_internal either: create_order_paid reaches it
-- through a SECURITY DEFINER path, so it needs no caller grant, and granting it
-- re-arms the debit path that 20261209020000 closes in the same deploy.
-- Do NOT grant list_couriers: its public wrapper is intentionally inaccessible.
-- No EXECUTE is granted to anon or PUBLIC.

GRANT EXECUTE ON FUNCTION private.approve_courier(text, boolean) TO authenticated;
GRANT EXECUTE ON FUNCTION private.assign_order_driver(text, text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.create_order_internal(jsonb, text, text, double precision, double precision, text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.driver_application_cancel(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION private.driver_application_decide(uuid, boolean, text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.driver_application_submit(text, text, text, text, text, text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.driver_update_order(text, text, double precision, double precision) TO authenticated;
-- This helper exists in production but is not yet captured by the repo's
-- baseline. Keep the grant conditional so a clean rebuild remains honest.
DO $grant$
BEGIN
  IF to_regprocedure('private.ensure_driver_profile()') IS NOT NULL THEN
    GRANT EXECUTE ON FUNCTION private.ensure_driver_profile() TO authenticated;
  END IF;
END
$grant$;
GRANT EXECUTE ON FUNCTION private.ensure_my_wallet_impl(text, text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.merchant_application_cancel(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION private.merchant_application_decide(uuid, boolean, text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.merchant_application_submit(text, text, text, text, text, text, text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.redeem_merchant_invite_internal(text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.settle_order_to_merchant(text) TO authenticated;
GRANT EXECUTE ON FUNCTION private.transition_order_internal(text, text, text) TO authenticated;

-- private.driver_update_location exists in production and in no migration, so a
-- rebuild from the repo alone has nothing to grant. Granting it unguarded fails
-- the rebuild for a function this repository cannot create. The drift is real
-- and still unresolved; this only stops it from breaking the build.
DO $$
BEGIN
  IF to_regprocedure('private.driver_update_location(double precision, double precision)') IS NOT NULL THEN
    EXECUTE 'GRANT EXECUTE ON FUNCTION private.driver_update_location(double precision, double precision) TO authenticated';
  END IF;
END $$;
