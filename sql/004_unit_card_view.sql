-- 004 — unit card: sightings aggregated per unit × species, readable by the app (no coordinates)

create or replace view v_unit_card as
select s.state,
       upper(trim(s.unit_code)) as unit_code,
       sp.name as species,
       count(*)::int as n_sightings,
       (count(*) filter (where s.date_precision = 'exact'))::int as n_exact,
       min(extract(year from s.sighted_on))::int as first_year,
       max(extract(year from s.sighted_on))::int as last_year,
       case when count(*) >= 100 then 'Deep'
            when count(*) >= 19  then 'Moderate'
            else 'Thin' end as depth_band
from sightings s
join species sp using (species_id)
where s.unit_code is not null
group by 1, 2, 3;

grant select on v_unit_card to anon, authenticated;
