-- 013 — ecoregions: L1/L2 names, subdivided copy for fast point-in-polygon, sightings.ecoregion_code
-- (data loaded by scripts/load_ecoregions.py; this records the schema changes it makes)
alter table ecoregions add column if not exists l2_name text, add column if not exists l1_name text;
-- ecoregions_sub: create table as select ecoregion_id, level, code, ST_Subdivide(geom, 256) as geom from ecoregions;
--                 gist index on geom
alter table sightings add column if not exists ecoregion_code text;
