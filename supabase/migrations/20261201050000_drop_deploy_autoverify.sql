-- Removes the canary table created by 20261201040000_deploy_autoverify.sql.
--
-- That table existed only to prove the push trigger applies migrations to
-- production. The proof is in the run logs and public.schema_migrations, which
-- stays as the permanent record, so the table itself is not worth keeping in a
-- production database.

drop table if exists public.deploy_autoverify;
