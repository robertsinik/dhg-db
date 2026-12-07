-- 006 — tap hit-test: nearest prediction and sighting within a radius. Worker-only.

drop function if exists hit_near(float8,float8,float8,text,text,int);

create or replace function hit_near(p_lon float8, p_lat float8, p_radius_m float8,
                                    p_species text, p_stage text,
                                    p_per_unit int default null, p_state text default null)
returns jsonb language sql security definer stable as $$
  with pt as (select ST_SetSRID(ST_MakePoint(p_lon, p_lat), 4326)::geography as g),
  pred as (
    select jsonb_build_object('rank', p.rank, 'stage', p.season_stage, 'tier', p.confidence_tier,
             'probability', p.probability, 'n_in_unit', p.n_in_unit, 'n_within_50km', p.n_within_50km,
             'unit', p.unit_code, 'lat', p.lat, 'lon', p.lon,
             'dist_m', round(ST_Distance(p.geom::geography, pt.g))) as j
    from predictions p join species sp using (species_id), pt
    where sp.name = p_species and p.season_stage = p_stage and p.rank <= 5
      and (p_state is null or p.state = p_state)
      and ST_DWithin(p.geom::geography, pt.g, p_radius_m)
    order by ST_Distance(p.geom::geography, pt.g) limit 1),
  ranked as (
    select s.*, row_number() over (partition by s.state, s.unit_code, s.species_id
                                   order by md5(s.sighting_id::text)) as rn
    from sightings s join species sp using (species_id)
    where sp.name = p_species and (p_state is null or s.state = p_state)),
  sgt as (
    select jsonb_build_object('species', p_species, 'date', r.sighted_on, 'precision', r.date_precision,
             'animals', r.n_animals, 'description', r.description, 'unit', r.unit_code,
             'lat', r.lat, 'lon', r.lon, 'dist_m', round(ST_Distance(r.geom::geography, pt.g))) as j
    from ranked r, pt
    where (p_per_unit is null or r.rn <= p_per_unit) and ST_DWithin(r.geom::geography, pt.g, p_radius_m)
    order by ST_Distance(r.geom::geography, pt.g) limit 1)
  select jsonb_build_object('prediction', (select j from pred), 'sighting', (select j from sgt))
$$;

revoke execute on function hit_near(float8,float8,float8,text,text,int,text) from public, anon, authenticated;
grant  execute on function hit_near(float8,float8,float8,text,text,int,text) to service_role;
