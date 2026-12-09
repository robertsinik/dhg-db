"""
enrich_db.py — fill null elev_ft and season_stage in Postgres. Idempotent.

  season_stage : from the database's own history — the most common stage already
                 recorded for that state × species × month; falls back to the
                 species × month mode across all states when a state has no history.
                 Every fill is logged with which rule produced it.
  elev_ft      : Google Elevation API, batches of 512, reads GOOGLE_ELEVATION_KEY.

Usage [WINDOWS PowerShell]:
  python enrich_db.py --dry-run     # counts only
  python enrich_db.py               # fill both
  python enrich_db.py --no-elev     # season stage only (no API calls)

Reads DHG_DB_URL from the environment.
"""
import argparse
import os
import time

import psycopg2
import requests
from psycopg2.extras import execute_values

from load_master import db_url

ELEV_URL = "https://maps.googleapis.com/maps/api/elevation/json"
BATCH = 512

SEASON_SQL = """
with hist as (
    select state, species_id, extract(month from sighted_on)::int as m,
           mode() within group (order by season_stage) as stage
    from sightings
    where season_stage is not null and sighted_on is not null
    group by 1, 2, 3
),
hist_sp as (
    select species_id, extract(month from sighted_on)::int as m,
           mode() within group (order by season_stage) as stage
    from sightings
    where season_stage is not null and sighted_on is not null
    group by 1, 2
),
target as (
    select s.sighting_id,
           coalesce(h.stage, hs.stage) as stage,
           case when h.stage is not null then 'season_mode_state_species_month'
                when hs.stage is not null then 'season_mode_species_month'
           end as rule
    from sightings s
    left join hist    h  on h.state = s.state and h.species_id = s.species_id
                        and h.m = extract(month from s.sighted_on)::int
    left join hist_sp hs on hs.species_id = s.species_id
                        and hs.m = extract(month from s.sighted_on)::int
    where s.season_stage is null and s.sighted_on is not null
),
logged as (
    insert into enrichment_log (sighting_id, field, old_value, new_value, source)
    select sighting_id, 'season_stage', null, stage, rule from target where stage is not null
    returning sighting_id
)
update sightings s set season_stage = t.stage
from target t where t.sighting_id = s.sighting_id and t.stage is not null
returning t.rule
"""


def fill_season(cur, dry):
    cur.execute("select count(*) from sightings where season_stage is null")
    before = cur.fetchone()[0]
    cur.execute("select count(*) from sightings where season_stage is null and sighted_on is null")
    no_date = cur.fetchone()[0]
    print(f"season_stage null      : {before:,}  (of which {no_date:,} have no date — cannot fill)")
    if dry or before == 0:
        return
    cur.execute(SEASON_SQL)
    rules = [r[0] for r in cur.fetchall()]
    print(f"  filled                : {len(rules):,}")
    print(f"    by state×species×mo : {rules.count('season_mode_state_species_month'):,}")
    print(f"    by species×month    : {rules.count('season_mode_species_month'):,}  (new state, no local history)")
    cur.execute("select count(*) from sightings where season_stage is null and sighted_on is not null")
    print(f"  still null (no history for species×month): {cur.fetchone()[0]:,}")


def fill_elevation(cur, dry):
    key = os.environ.get("GOOGLE_ELEVATION_KEY")
    cur.execute("select sighting_id, lat, lon from sightings where elev_ft is null order by sighting_id")
    todo = cur.fetchall()
    print(f"elev_ft null           : {len(todo):,}")
    if dry or not todo:
        return
    if not key:
        raise SystemExit("GOOGLE_ELEVATION_KEY not set.")
    done, failed = 0, 0
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        locs = "|".join(f"{lat:.6f},{lon:.6f}" for _, lat, lon in chunk)
        r = requests.get(ELEV_URL, params={"locations": locs, "key": key}, timeout=60)
        j = r.json()
        if j.get("status") != "OK":
            print(f"  batch {i//BATCH}: API status {j.get('status')} — {j.get('error_message','')}")
            failed += len(chunk)
            continue
        vals = [(sid, round(res["elevation"] * 3.28084))
                for (sid, _, _), res in zip(chunk, j["results"])]
        execute_values(cur,
            "update sightings s set elev_ft = v.e from (values %s) as v(sid, e) where s.sighting_id = v.sid",
            vals)
        execute_values(cur,
            "insert into enrichment_log (sighting_id, field, old_value, new_value, source) values %s",
            [(sid, "elev_ft", None, str(e), "google_elevation") for sid, e in vals])
        done += len(vals)
        print(f"  {done:,}/{len(todo):,}", end="\r")
        time.sleep(0.2)
    print(f"  filled                : {done:,}   failed: {failed:,}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-elev", action="store_true")
    a = ap.parse_args()

    conn = psycopg2.connect(db_url())
    conn.autocommit = False
    cur = conn.cursor()
    try:
        fill_season(cur, a.dry_run)
        if not a.no_elev:
            fill_elevation(cur, a.dry_run)
        if a.dry_run:
            conn.rollback()
            print("\n--dry-run: nothing written.")
        else:
            conn.commit()
            print("\ncommitted.")
            cur.execute("select count(*) from sightings where elev_ft is null or season_stage is null")
            print(f"rows still needing enrichment: {cur.fetchone()[0]:,}")
    except Exception:
        conn.rollback()
        print("\nROLLED BACK — nothing was written.")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()