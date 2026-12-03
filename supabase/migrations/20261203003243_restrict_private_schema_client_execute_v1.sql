-- Restrict the private implementation schema to trusted server-side callers.
-- Keep only the read-only helpers referenced by RLS policies callable by clients.
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA private FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION private.is_platform_staff() TO anon, authenticated;
GRANT EXECUTE ON FUNCTION private.is_master_owner() TO anon, authenticated;
GRANT EXECUTE ON FUNCTION private.is_thread_member(uuid) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION private.is_message_member(uuid) TO anon, authenticated;

-- Prevent future functions created by postgres in this schema from becoming
-- executable by PUBLIC by default.
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA private
  REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
