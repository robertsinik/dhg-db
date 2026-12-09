"""
sync_from_sheet.py â€” append NEW rows from the Sheet export into Postgres.

Only rows whose Record Number is not already in the database are inserted.
Existing rows are never modified, so cleanups done in the database survive.

Usage [WINDOWS PowerShell]:
  python sync_from_sheet.py --dry-run   # report what would be added
  python sync_from_sheet.py             # add them

Must sit in the same folder as load_master.py (reuses its parsers).
Reads DHG_DB_URL from the environment.
"""
import argparse
import sys
import time
from datetime import date

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from load_master import CSV, read_csv, build_rows, db_url, stage_scheme, EXTRA_COLUMNS

# names the Sheet may still contain -> canonical name in the database
SPECIES_ALIASES = {
    "Moo": "Moose",
    "Wolves": "Wolf",
    "Mount": "Mountain Lion",
    "Boar": "Hog",
    "Mule Deer": "Deer",
    "White Tail Deer": "Deer",
    "Whitetail Deer": "Deer",
    "Whitetail": "Deer",
    "Ptarmagin": "Ptarmigan",
    "Trout": "Fish",
}
# aliases whose original value is worth keeping in sightings.subspecies
KEEP_AS_SUBSPECIES = {"Mule Deer", "White Tail Deer", "Whitetail Deer", "Whitetail", "Boar"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    df = read_csv(CSV)
    rows, skipped = build_rows(df)
    for r in rows:
        raw = r["species"]
        r["subspecies"] = raw if raw in KEEP_AS_SUBSPECIES else None
        r["species"] = SPECIES_ALIASES.get(raw, raw)

    conn = psycopg2.connect(db_url())
    conn.autocommit = False
    cur = conn.cursor()
    try:
        cur.execute(EXTRA_COLUMNS)
        cur.execute("alter table sightings add column if not exists subspecies text")

        cur.execute("select legacy_row from sightings where legacy_row is not null")
        existing = {x[0] for x in cur.fetchall()}
        cur.execute("select name, species_id from species")
        sp_id = dict(cur.fetchall())

        new = [r for r in rows if r["legacy_row"] is not None and r["legacy_row"] not in existing]
        no_id = sum(1 for r in rows if r["legacy_row"] is None)

        print(f"CSV rows               : {len(df):,}")
        print(f"loadable (US) rows     : {len(rows):,}")
        print(f"already in database    : {len(rows) - len(new) - no_id:,}")
        print(f"missing Record Number  : {no_id:,}  (skipped â€” give them a number in the Sheet)")
        print(f"NEW rows to add        : {len(new):,}")
        if not new:
            conn.rollback()
            return

        nd = pd.DataFrame(new)
        print("\nnew rows per state:")
        print(nd.groupby("state").size().to_string())

        new_species = sorted({r["species"] for r in new} - set(sp_id))
        if new_species:
            print(f"\nNEW species (will be created): {new_species}")

        future = nd[nd["sighted_on"].map(lambda d: d is not None and d > date.today())]
        if len(future):
            print(f"\nWARNING {len(future)} new rows have FUTURE dates â€” fix in the Sheet, they load as-is:")
            print(future[["legacy_row", "state", "species", "sighted_on"]].to_string(index=False))

        if a.dry_run:
            conn.rollback()
            print("\n--dry-run: nothing written.")
            return

        if new_species:
            execute_values(cur, "insert into species (name, stage_scheme) values %s",
                           [(n, stage_scheme(n)) for n in new_species])
            cur.execute("select name, species_id from species")
            sp_id = dict(cur.fetchall())

        cols = ["legacy_row","state","species_id","sighted_on","date_precision","lat","lon",
                "elev_ft","season_stage","unit_code","n_animals","description",
                "location_confidence","popularity","subspecies","source"]
        tag = f"sheet_sync_{date.today().isoformat()}"
        vals = [(r["legacy_row"], r["state"], sp_id[r["species"]], r["sighted_on"], r["date_precision"],
                 r["lat"], r["lon"], r["elev_ft"], r["season_stage"], r["unit_code"], r["n_animals"],
                 r["description"], r["location_confidence"], r["popularity"], r["subspecies"], tag)
                for r in new]
        t0 = time.time()
        execute_values(cur, f"insert into sightings ({','.join(cols)}) values %s", vals, page_size=2000)
        conn.commit()
        print(f"\nadded {len(vals):,} rows in {time.time()-t0:.1f}s â€” committed (source = {tag}).")

        cur.execute(""" 
            with tgt as (
              select s.sighting_id, s.unit_code as old_code, unit_for(s.state, sp.name, s.geom) as new_code
              from sightings s join species sp using (species_id)
              where s.source = %s
                and (s.unit_code is null or upper(trim(s.unit_code)) not in (select unit_code from units x where x.state = s.state))
                and coalesce(upper(trim(s.unit_code)),'') not in ('NATIONAL PARK','PARK','IGNORE','EMP')),
            chg as (select * from tgt where new_code is not null and new_code is distinct from upper(trim(old_code))),
            logged as (insert into enrichment_log (sighting_id, field, old_value, new_value, source)
                       select sighting_id, 'unit_code', old_code, new_code, 'sheet_sync_spatial' from chg returning sighting_id)
            update sightings s set unit_code = c.new_code, unit_legacy = coalesce(s.unit_legacy, s.unit_code)
            from chg c where c.sighting_id = s.sighting_id returning s.state, c.old_code, c.new_code""", (tag,))
        fixes = cur.fetchall()
        conn.commit()
        print(f"unit codes corrected on import: {len(fixes):,}" + (f"  e.g. {fixes[:5]}" if fixes else ""))
        cur.execute("""select s.state, count(*) from sightings s join species sp using (species_id)
                       where s.source = %s and s.unit_code is not null
                         and unit_for(s.state, sp.name, s.geom) is distinct from upper(trim(s.unit_code))
                       group by 1 order by 1""", (tag,))
        mism = cur.fetchall()
        if mism:
            print("Sheet unit disagrees with polygon (left as entered): " + ", ".join(f"{s}:{n}" for s, n in mism))
        cur.execute("select count(*), count(distinct state) from sightings")
        n, s = cur.fetchone()
        print(f"database now: {n:,} rows, {s} states")
        cur.execute("select count(*) from sightings where elev_ft is null or season_stage is null")
        print(f"rows needing enrichment (null elev_ft or season_stage): {cur.fetchone()[0]:,}")
    except Exception:
        conn.rollback()
        print("\nROLLED BACK â€” nothing was written.")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
