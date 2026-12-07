-- 005 — tile functions, called only by the Cloudflare Worker with the service-role key.
-- Return raw points for one map tile (+10% margin). p_state = null means no state filter.
-- anon / authenticated are explicitly denied: coordinates never reach the app directly.

create or replace function tile_env(z int, x int, y int)
returns geometry language sql immutable as $$
  select ST_Transform(
           ST_Expand(ST_TileEnvelope(z, x, y),
                     (ST_XMax(ST_TileEnvelope(z, x, y)) - ST_XMin(ST_TileEnvelope(z, x, y))) * 0.1),
           4326)
$$;

drop function if exists tile_sightings(int,int,int,text,int);
drop function if exists tile_predictions(int,int,int,text,text,int);

-- p_per_unit = null -> all sightings (paid); 5 -> fixed hash-chosen 5 per unit per species (free)
create or replace function tile_sightings(z int, x int, y int, p_species text,
                                          p_per_unit int default null, p_state text default null)
returns table (lon float8, lat float8)
language sql security definer stable as $$
  with ranked as (
    select s.lon, s.lat, s.geom,
           row_number() over (partition by s.state, s.unit_code, s.species_id
                              order by md5(s.sighting_id::text)) as rn
    from sightings s join species sp using (species_id)
    where sp.name = p_species and (p_state is null or s.state = p_state))
  select r.lon, r.lat from ranked r
  where r.geom && tile_env(z, x, y) and (p_per_unit is null or r.rn <= p_per_unit)
$$;

create or replace function tile_predictions(z int, x int, y int, p_species text, p_stage text,
                                            p_top int default 5, p_state text default null)
returns table (lon float8, lat float8, rank int, tier text)
language sql security definer stable as $$
  select p.lon, p.lat, p.rank::int, p.confidence_tier
  from predictions p join species sp using (species_id)
  where sp.name = p_species and p.season_stage = p_stage and p.rank <= p_top
    and (p_state is null or p.state = p_state) and p.geom && tile_env(z, x, y)
$$;

revoke execute on function tile_sightings(int,int,int,text,int,text)        from public, anon, authenticated;
revoke execute on function tile_predictions(int,int,int,text,text,int,text) from public, anon, authenticated;
grant  execute on function tile_sightings(int,int,int,text,int,text)        to service_role;
grant  execute on function tile_predictions(int,int,int,text,text,int,text) to service_role;
