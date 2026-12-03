-- Remove the wallet when the auth user is deleted.
--
-- public.wallets has no foreign key to public.users (its primary key is uid and nothing
-- references it), so deleting the profile left the wallet row behind. The signup trigger now
-- provisions a wallet for every account, which turns that leak from occasional into one row
-- per deletion. Clean the wallet before the profile, in the same trigger that already runs on
-- auth.users delete.

create or replace function private.handle_deleted_user_profile()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.wallets where uid = old.id::text;
  delete from public.users where uid = old.id::text;
  return old;
end;
$$;

-- Sweep wallets whose account is already gone. Safe to run repeatedly.
delete from public.wallets w
where not exists (
  select 1 from public.users u where u.uid = w.uid
);
