-- 010 — species-scoped units. A polygon with species_scope = {Deer} applies to deer only;
-- a polygon with null scope is the default for species without their own set in that state.
alter table units add column if not exists species_scope text[];
alter table units drop constraint if exists units_state_unit_code_key;
create unique index if not exists units_key_idx
    on units (state, unit_code, coalesce(array_to_string(species_scope, ','), ''));

-- which unit polygon governs a given sighting: species-specific set if one exists, else default
create or replace function unit_for(p_state text, p_species text, p_geom geometry)
returns text language sql stable as $$
  select u.unit_code
  from units u
  where u.state = p_state and ST_Contains(u.geom, p_geom)
    and (p_species = any(u.species_scope)
         or (u.species_scope is null
             and not exists (select 1 from units v where v.state = p_state and p_species = any(v.species_scope))))
  order by (u.species_scope is not null) desc
  limit 1
$$;
select 'ok' as done;
