-- 007 — accounts: profiles table, auto-create on sign-up, entitlement lookup for the Worker

create table if not exists profiles (
    user_id     uuid primary key references auth.users(id) on delete cascade,
    tier        text not null default 'free' check (tier in ('free','state','all')),
    states      text[] not null default '{}',
    valid_until timestamptz,
    created_at  timestamptz not null default now()
);
alter table profiles enable row level security;
drop policy if exists "own profile" on profiles;
create policy "own profile" on profiles for select using (auth.uid() = user_id);
grant select on profiles to authenticated;

-- runs inside Supabase Auth on every sign-up; must be schema-qualified
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (user_id) values (new.id) on conflict do nothing;
  return new;
end $$;
drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- 'all' | 'state' (p_state purchased) | 'free'
create or replace function entitlement(p_user uuid, p_state text)
returns text language sql security definer stable as $$
  select coalesce((
    select case
      when p.valid_until is not null and p.valid_until < now() then 'free'
      when p.tier = 'all' then 'all'
      when p.tier = 'state' and p_state = any(p.states) then 'state'
      else 'free' end
    from profiles p where p.user_id = p_user), 'free')
$$;
revoke execute on function entitlement(uuid, text) from public, anon, authenticated;
grant  execute on function entitlement(uuid, text) to service_role;

-- to make a test account paid:
--   update profiles set tier = 'all' where user_id = (select id from auth.users where email = 'you@example.com');
--   update profiles set tier = 'state', states = '{NM}' where user_id = (select id from auth.users where email = 'you@example.com');
