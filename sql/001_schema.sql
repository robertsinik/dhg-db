-- DHG master database — v1 schema
-- Run once in the Supabase SQL editor. Safe to re-run (IF NOT EXISTS throughout).
-- Scope: pipeline tables only. App tables (users, waypoints, tracks, subscriptions)
-- come with the app build in January and get RLS at that point.

create extension if not exists postgis;

-- ---------------------------------------------------------------
-- Reference tables
-- ---------------------------------------------------------------

create table if not exists states (
    state             char(2) primary key,
    name              text not null,
    -- public_only        : predictions only on PAD-US open/restricted (western default)
    -- open_unless_posted : ME, VT, NH — also predict on state conserved-lands layer
    huntability_mode  text not null default 'public_only'
                      check (huntability_mode in ('public_only','open_unless_posted')),
    unit_system       text,            -- gmu | subunit | county | zone | dmz | statewide
    notes             text
);

create table if not exists species (
    species_id    serial primary key,
    name          text unique not null,          -- 'Elk', 'Mule Deer', 'Black Bear', ...
    -- rut  : Pre-rut / Rut / Post-rut   (deer, elk, moose, pronghorn)
    -- peak : Early / Peak / Late        (bear, turkey, javelina)
    stage_scheme  text not null check (stage_scheme in ('rut','peak'))
);

create table if not exists units (
    unit_id     serial primary key,
    state       char(2) not null references states(state),
    unit_code   text not null,                   -- '70', '14C', 'Cook', 'Zone 1'
    unit_type   text not null,                   -- gmu | subunit | county | zone | dmz | statewide
    name        text,
    geom        geometry(MultiPolygon, 4326),
    unique (state, unit_code)
);
create index if not exists units_geom_idx on units using gist (geom);

create table if not exists ecoregions (
    ecoregion_id  serial primary key,
    level         smallint not null default 3,   -- EPA Level III
    code          text not null,
    name          text not null,
    geom          geometry(MultiPolygon, 4326),
    unique (level, code)
);
create index if not exists ecoregions_geom_idx on ecoregions using gist (geom);

-- ---------------------------------------------------------------
-- Sightings (the master)
-- ---------------------------------------------------------------

create table if not exists sightings (
    sighting_id     bigserial primary key,
    legacy_row      integer,                     -- row number in the Sheet export, for traceability
    state           char(2) not null references states(state),
    species_id      integer not null references species(species_id),
    sighted_on      date,
    -- exact : day-of-month != 1 in source
    -- month : day-of-month == 1 in source (month-level approximation)
    date_precision  text not null check (date_precision in ('exact','month')),
    lat             double precision not null check (lat between -90 and 90),
    lon             double precision not null check (lon between -180 and 180),
    geom            geometry(Point, 4326)
                    generated always as (ST_SetSRID(ST_MakePoint(lon, lat), 4326)) stored,
    elev_ft         integer,
    season_stage    text,                        -- early | mid | late today; renamed in the Feb recast
    unit_code       text,                        -- as assigned today; re-derived spatially from units.geom
    unit_legacy     text,
    source          text,
    notes           text,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);
create index if not exists sightings_geom_idx     on sightings using gist (geom);
create index if not exists sightings_state_sp_idx on sightings (state, species_id);
create index if not exists sightings_date_idx     on sightings (sighted_on);

-- keep updated_at honest
create or replace function touch_updated_at() returns trigger language plpgsql as $$
begin new.updated_at = now(); return new; end $$;
drop trigger if exists sightings_touch on sightings;
create trigger sightings_touch before update on sightings
    for each row execute function touch_updated_at();

-- ---------------------------------------------------------------
-- Enrichment audit trail (replaces "did the script run?" guessing)
-- ---------------------------------------------------------------

create table if not exists enrichment_log (
    log_id       bigserial primary key,
    sighting_id  bigint not null references sightings(sighting_id) on delete cascade,
    field        text not null,                  -- 'elev_ft', 'season_stage', 'unit_code'
    old_value    text,
    new_value    text,
    source       text not null,                  -- 'google_elevation', 'season_lookup_v3', ...
    run_at       timestamptz not null default now()
);
create index if not exists enrichment_log_sighting_idx on enrichment_log (sighting_id);

-- ---------------------------------------------------------------
-- Convenience views for the pipeline
-- ---------------------------------------------------------------

-- exactly what clean_sightings.py consumes today
create or replace view v_sightings_clean as
select s.sighting_id, s.state, sp.name as species, s.sighted_on, s.date_precision,
       extract(year  from s.sighted_on)::int as year,
       extract(month from s.sighted_on)::int as month,
       s.lat, s.lon, s.elev_ft, s.season_stage, s.unit_code
from sightings s
join species sp using (species_id);

-- data-depth counts per state × species × unit (feeds the unit card)
create or replace view v_unit_depth as
select state, species_id, unit_code, count(*) as n_sightings,
       min(sighted_on) as first_seen, max(sighted_on) as last_seen
from sightings
group by state, species_id, unit_code;
