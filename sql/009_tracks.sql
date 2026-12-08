-- 009 — private tracks. Same RLS shape as waypoints. Points stored as a JSON array
-- of [lon, lat, epoch_ms]; length computed by the app on stop.
create table if not exists tracks (
    track_id    bigserial primary key,
    user_id     uuid not null default auth.uid() references auth.users(id) on delete cascade,
    name        text not null,
    started_at  timestamptz not null default now(),
    ended_at    timestamptz,
    points      jsonb not null default '[]',
    n_points    integer not null default 0,
    length_m    double precision,
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now()
);
create index if not exists tracks_user_idx on tracks (user_id);
drop trigger if exists tracks_touch on tracks;
create trigger tracks_touch before update on tracks
    for each row execute function touch_updated_at();
alter table tracks enable row level security;
drop policy if exists "tr select own"  on tracks;
drop policy if exists "tr insert paid" on tracks;
drop policy if exists "tr update own"  on tracks;
drop policy if exists "tr delete own"  on tracks;
create policy "tr select own"  on tracks for select using (auth.uid() = user_id);
create policy "tr insert paid" on tracks for insert
    with check (auth.uid() = user_id
                and exists (select 1 from profiles p where p.user_id = auth.uid() and p.tier <> 'free'));
create policy "tr update own"  on tracks for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "tr delete own"  on tracks for delete using (auth.uid() = user_id);
grant select, insert, update, delete on tracks to authenticated;
grant usage, select on sequence tracks_track_id_seq to authenticated;
select 'ok' as done;
