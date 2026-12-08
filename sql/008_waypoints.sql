-- 008 — private waypoints. RLS: a user sees and edits only their own rows.
-- Creating waypoints requires a paid profile; reading existing ones never expires.
create table if not exists waypoints (
    waypoint_id bigserial primary key,
    user_id     uuid not null default auth.uid() references auth.users(id) on delete cascade,
    name        text not null,
    icon        text not null default 'pin'
                check (icon in ('pin','glass','camp','truck','water','sign','kill','bed','trail')),
    lat         double precision not null check (lat between -90 and 90),
    lon         double precision not null check (lon between -180 and 180),
    notes       text,
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now()
);
create index if not exists waypoints_user_idx on waypoints (user_id);
drop trigger if exists waypoints_touch on waypoints;
create trigger waypoints_touch before update on waypoints
    for each row execute function touch_updated_at();
alter table waypoints enable row level security;
drop policy if exists "wp select own"  on waypoints;
drop policy if exists "wp insert paid" on waypoints;
drop policy if exists "wp update own"  on waypoints;
drop policy if exists "wp delete own"  on waypoints;
create policy "wp select own"  on waypoints for select using (auth.uid() = user_id);
create policy "wp insert paid" on waypoints for insert
    with check (auth.uid() = user_id
                and exists (select 1 from profiles p where p.user_id = auth.uid() and p.tier <> 'free'));
create policy "wp update own"  on waypoints for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "wp delete own"  on waypoints for delete using (auth.uid() = user_id);
grant select, insert, update, delete on waypoints to authenticated;
grant usage, select on sequence waypoints_waypoint_id_seq to authenticated;
select 'ok' as done;
