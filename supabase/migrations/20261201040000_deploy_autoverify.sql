-- Proves the automatic apply path end to end.
--
-- The only way to confirm that merging a migration reaches production is to
-- merge one that leaves a durable, readable trace, then read it back. This
-- migration is additive and idempotent, so re-running it is harmless.

create table if not exists public.deploy_autoverify (
  id integer primary key,
  note text not null,
  created_at timestamptz not null default now()
);

alter table public.deploy_autoverify enable row level security;
revoke all on public.deploy_autoverify from anon, authenticated;

insert into public.deploy_autoverify (id, note)
values (1, 'applied by the push trigger, not by hand')
on conflict (id) do update set note = excluded.note;
