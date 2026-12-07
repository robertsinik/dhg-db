-- 003 — future-dated rows (run 2026-12-06). Every change is logged in enrichment_log.

-- Dec 2026 batch (GA/NC/VA/WV/TN/MD) was a year typo → Dec 2025
insert into enrichment_log (sighting_id, field, old_value, new_value, source)
select sighting_id, 'sighted_on', sighted_on::text, (sighted_on - interval '1 year')::date::text,
       'manual_fix_2026-12-06_year_typo'
from sightings where sighted_on > current_date and sighted_on < '2027-01-01';

update sightings set sighted_on = (sighted_on - interval '1 year')::date
 where sighted_on > current_date and sighted_on < '2027-01-01';

-- 2027–2029 rows: intended year unknown → clear the date, keep the row
insert into enrichment_log (sighting_id, field, old_value, new_value, source)
select sighting_id, 'sighted_on', sighted_on::text, null, 'manual_fix_2026-12-06_unknown_year'
from sightings where sighted_on >= '2027-01-01';

update sightings set sighted_on = null, date_precision = 'unknown'
 where sighted_on >= '2027-01-01';

select count(*) as still_future from sightings where sighted_on > current_date;  -- expect 0
