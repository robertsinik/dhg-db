-- 012 — unit boundaries as GeoJSON for the app (free content). Species-aware like unit_for.
create or replace function units_geojson(p_state text, p_species text default null)
returns json language sql stable as $$
  with pick as (
    select unit_code, unit_type, species_scope, geom
    from units
    where state = upper(p_state)
      and (species_scope is null or p_species = any(species_scope))),
  chosen as (
    select * from pick
    where species_scope is not null
       or not exists (select 1 from pick x where x.species_scope is not null))
  select json_build_object(
    'type', 'FeatureCollection',
    'features', coalesce(json_agg(json_build_object(
        'type', 'Feature',
        'properties', json_build_object('unit', unit_code, 'unit_type', unit_type),
        'geometry', ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, 0.0005), 5)::json)), '[]'::json))
  from chosen
$$;
grant execute on function units_geojson(text, text) to anon, authenticated;
