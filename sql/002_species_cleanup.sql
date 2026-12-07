-- 002 — columns added at load time, subspecies, species merges (run 2026-12-06)

alter table sightings add column if not exists n_animals           integer;
alter table sightings add column if not exists description         text;
alter table sightings add column if not exists location_confidence text;
alter table sightings add column if not exists popularity          text;
alter table sightings add column if not exists subspecies          text;
alter table sightings drop constraint if exists sightings_date_precision_check;
alter table sightings add constraint sightings_date_precision_check
    check (date_precision in ('exact','month','unknown'));

-- keep the original deer / boar type before collapsing
update sightings set subspecies = 'Mule Deer'
 where species_id = (select species_id from species where name = 'Mule Deer');
update sightings set subspecies = 'White Tail Deer'
 where species_id = (select species_id from species where name = 'White Tail Deer');
update sightings set subspecies = 'Boar'
 where species_id = (select species_id from species where name = 'Boar');

-- reusable: move all sightings from one species name to another, drop the old name
create or replace function merge_species(from_name text, to_name text) returns int
language plpgsql as $$
declare n int;
begin
  update sightings set species_id = (select species_id from species where name = to_name)
   where species_id = (select species_id from species where name = from_name);
  get diagnostics n = row_count;
  delete from species where name = from_name;
  return n;
end $$;

select merge_species('Moo',             'Moose')         as moo,
       merge_species('Wolves',          'Wolf')          as wolves,
       merge_species('Mount',           'Mountain Lion') as mount,
       merge_species('Boar',            'Hog')           as boar,
       merge_species('Mule Deer',       'Deer')          as mule,
       merge_species('White Tail Deer', 'Deer')          as whitetail,
       merge_species('Trout',           'Fish')          as trout;

update species set name = 'Ptarmigan' where name = 'Ptarmagin';

-- kept separate on purpose: Goat vs Mountain Goat, Reindeer vs Caribou
