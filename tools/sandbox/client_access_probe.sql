-- Counts client-callable RPCs that cannot actually run.
--
-- A wrapper in public that delegates to a private function is executable by
-- authenticated, but the call fails at run time when that private function is
-- not. Nothing in the rebuild notices, because PostgreSQL resolves the inner
-- reference lazily. This probe asks the catalog directly.
select count(*)::int as blocked
from pg_proc pu
join pg_namespace nu on nu.oid = pu.pronamespace
where nu.nspname = 'public'
  and has_function_privilege('authenticated', pu.oid, 'execute')
  and exists (
    select 1
    from pg_proc pd
    join pg_namespace nd on nd.oid = pd.pronamespace
    where nd.nspname = 'private'
      and not has_function_privilege('authenticated', pd.oid, 'execute')
      and pu.prosrc like '%private.' || pd.proname || '%'
  );
