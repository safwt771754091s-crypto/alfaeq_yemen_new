-- A thread member may read only the member count of their own conversation.
-- This helper is also used by chat_transfer_send, which checks membership first.
create or replace function public.thread_member_count(p_thread_id uuid)
returns integer
language sql
stable
security definer
set search_path = pg_catalog, public, auth, private
as $$
  select count(*)::integer
  from public.chat_members m
  where m.thread_id = p_thread_id
    and private.is_thread_member(p_thread_id);
$$;

revoke all on function public.thread_member_count(uuid) from public, anon;
grant execute on function public.thread_member_count(uuid) to authenticated;
