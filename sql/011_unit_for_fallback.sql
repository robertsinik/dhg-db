-- 011 — unit_for falls back to the default (unscoped) polygon when no species-specific one contains the point
create or replace function unit_for(p_state text, p_species text, p_geom geometry)
returns text language sql stable as $$
  select u.unit_code
  from units u
  where u.state = p_state and ST_Contains(u.geom, p_geom)
    and (p_species = any(u.species_scope) or u.species_scope is null)
  order by (u.species_scope is not null) desc
  limit 1
$$;
delete from units where state = 'WY' and species_scope is null;
