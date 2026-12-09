"""
load_master.py — load the DHG master CSV into Supabase Postgres.

Usage [WINDOWS PowerShell]:
  python load_master.py --dry-run      # parse + report only, no database connection
  python load_master.py                # load (refuses if sightings table already has rows)
  python load_master.py --replace      # truncate sightings + enrichment_log, then load

Reads DHG_DB_URL from the environment. Never hardcode the connection string.
Loads in ONE transaction: any failure rolls back everything.
"""
import argparse
import os
import re
import sys
import time
from datetime import datetime

import pandas as pd

CSV = r"C:\HuntingProject\Claude Code\DHG Data Warehouse - Data Set.csv"

STATE_NAMES = {
 "AL":"Alabama","AK":"Alaska","AZ":"Arizona","AR":"Arkansas","CA":"California","CO":"Colorado",
 "CT":"Connecticut","DE":"Delaware","FL":"Florida","GA":"Georgia","HI":"Hawaii","ID":"Idaho",
 "IL":"Illinois","IN":"Indiana","IA":"Iowa","KS":"Kansas","KY":"Kentucky","LA":"Louisiana",
 "ME":"Maine","MD":"Maryland","MA":"Massachusetts","MI":"Michigan","MN":"Minnesota",
 "MS":"Mississippi","MO":"Missouri","MT":"Montana","NE":"Nebraska","NV":"Nevada",
 "NH":"New Hampshire","NJ":"New Jersey","NM":"New Mexico","NY":"New York","NC":"North Carolina",
 "ND":"North Dakota","OH":"Ohio","OK":"Oklahoma","OR":"Oregon","PA":"Pennsylvania",
 "RI":"Rhode Island","SC":"South Carolina","SD":"South Dakota","TN":"Tennessee","TX":"Texas",
 "UT":"Utah","VT":"Vermont","VA":"Virginia","WA":"Washington","WV":"West Virginia",
 "WI":"Wisconsin","WY":"Wyoming",
}
OPEN_UNLESS_POSTED = {"ME", "VT", "NH"}
RUT_SPECIES = ("deer", "elk", "moose", "pronghorn", "antelope")

# columns added to the v1 schema after seeing the CSV header
EXTRA_COLUMNS = """
alter table sightings add column if not exists n_animals          integer;
alter table sightings add column if not exists description        text;
alter table sightings add column if not exists location_confidence text;
alter table sightings add column if not exists popularity         text;
alter table sightings drop constraint if exists sightings_date_precision_check;
alter table sightings add constraint sightings_date_precision_check
    check (date_precision in ('exact','month','unknown'));
"""


# ---------------------------------------------------------------- parsing
def parse_coord(v):
    """'32.90889' or '32°54\\'N' or mojibake 'Â°' -> float, else None."""
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none"):
        return None
    s = re.sub(r"[Â°NSEW\s]", "", s)
    try:
        return float(s)
    except ValueError:
        return None


def parse_gps(v):
    """'32.90889, -110.55128' -> (lat, lon) or (None, None)."""
    if v is None:
        return (None, None)
    parts = str(v).split(",")
    if len(parts) != 2:
        return (None, None)
    return (parse_coord(parts[0]), parse_coord(parts[1]))


def parse_date(v):
    """m/d/yyyy -> (date, precision). Unparseable -> (None, 'unknown')."""
    if v is None:
        return (None, "unknown")
    s = str(v).strip()
    if not s or s.lower() == "nan" or s.startswith("#"):
        return (None, "unknown")
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s, fmt).date()
            if d.year < 1990 or d.year > 2030:
                return (None, "unknown")
            return (d, "month" if d.day == 1 else "exact")
        except ValueError:
            continue
    return (None, "unknown")


def clean_int(v):
    try:
        return int(float(str(v).strip()))
    except (ValueError, TypeError):
        return None


def clean_text(v):
    if v is None:
        return None
    s = str(v).strip()
    return s if s and s.lower() != "nan" else None


def stage_scheme(species_name):
    return "rut" if any(k in species_name.lower() for k in RUT_SPECIES) else "peak"


# ---------------------------------------------------------------- main
def read_csv(path):
    for enc in ("utf-8", "latin-1"):
        try:
            return pd.read_csv(path, dtype=str, encoding=enc, keep_default_na=False)
        except UnicodeDecodeError:
            continue
    raise SystemExit("could not decode CSV as utf-8 or latin-1")


def build_rows(df):
    rows, skipped = [], {"no_coords": 0, "no_state": 0, "no_species": 0}
    for _, r in df.iterrows():
        state = clean_text(r.get("State"))
        species = clean_text(r.get("Species"))
        if not state or state.upper() not in STATE_NAMES:
            skipped["no_state"] += 1
            continue
        if not species:
            skipped["no_species"] += 1
            continue
        lat = parse_coord(r.get("Latitude"))
        lon = parse_coord(r.get("Longitude"))
        if lat is None or lon is None:
            lat, lon = parse_gps(r.get("GPS"))
        if lat is None or lon is None or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            skipped["no_coords"] += 1
            continue
        d, prec = parse_date(r.get("Date"))
        stage = clean_text(r.get("season_stage.1"))
        rows.append(dict(
            legacy_row=clean_int(r.get("Record Number")),
            state=state.upper(),
            species=species.strip().title(),
            sighted_on=d,
            date_precision=prec,
            lat=lat, lon=lon,
            elev_ft=clean_int(r.get("elev_ft.1")),
            season_stage=stage.lower() if stage else None,
            unit_code=clean_text(r.get("Unit")),
            n_animals=clean_int(r.get("# of Animals")),
            description=clean_text(r.get("Description")),
            location_confidence=clean_text(r.get("Location Confidence")),
            popularity=clean_text(r.get("Popularity")),
        ))
    return rows, skipped


def report(rows, skipped, df_len):
    print(f"CSV rows            : {df_len:,}")
    print(f"loadable rows       : {len(rows):,}")
    for k, v in skipped.items():
        print(f"  skipped {k:11}: {v:,}")
    s = pd.DataFrame(rows)
    print(f"states              : {s['state'].nunique()}")
    print(f"species             : {sorted(s['species'].unique())}")
    print(f"date_precision      : {s['date_precision'].value_counts().to_dict()}")
    print(f"null elev_ft        : {s['elev_ft'].isna().sum():,}")
    print(f"null season_stage   : {s['season_stage'].isna().sum():,}")
    print(f"null unit_code      : {s['unit_code'].isna().sum():,}")
    print("\nrows per state:")
    print(s.groupby("state").size().to_string())


def db_url():
    url = os.environ.get("DHG_DB_URL")
    if not url:
        raise SystemExit("DHG_DB_URL not set. Open a NEW PowerShell window after setting it.")
    # tolerate a string copied without the trailing port/database
    if not re.search(r":\d+/\w+$", url):
        url = url.rstrip("/") + ":5432/postgres"
    return url


def load(rows, replace):
    import psycopg2
    from psycopg2.extras import execute_values

    conn = psycopg2.connect(db_url())
    conn.autocommit = False
    try:
        cur = conn.cursor()
        cur.execute("select count(*) from sightings")
        existing = cur.fetchone()[0]
        if existing and not replace:
            raise SystemExit(f"sightings already has {existing:,} rows. Re-run with --replace to reload.")
        if replace:
            cur.execute("truncate enrichment_log, sightings restart identity")

        cur.execute(EXTRA_COLUMNS)

        # seed states
        execute_values(cur,
            "insert into states (state, name, huntability_mode) values %s on conflict (state) do nothing",
            [(k, v, "open_unless_posted" if k in OPEN_UNLESS_POSTED else "public_only")
             for k, v in STATE_NAMES.items()])

        # seed species
        names = sorted({r["species"] for r in rows})
        execute_values(cur,
            "insert into species (name, stage_scheme) values %s on conflict (name) do nothing",
            [(n, stage_scheme(n)) for n in names])
        cur.execute("select name, species_id from species")
        sp_id = dict(cur.fetchall())

        # sightings
        cols = ["legacy_row","state","species_id","sighted_on","date_precision","lat","lon",
                "elev_ft","season_stage","unit_code","n_animals","description",
                "location_confidence","popularity","source"]
        vals = [(r["legacy_row"], r["state"], sp_id[r["species"]], r["sighted_on"], r["date_precision"],
                 r["lat"], r["lon"], r["elev_ft"], r["season_stage"], r["unit_code"], r["n_animals"],
                 r["description"], r["location_confidence"], r["popularity"], "master_csv_2026-12")
                for r in rows]
        t0 = time.time()
        execute_values(cur, f"insert into sightings ({','.join(cols)}) values %s", vals, page_size=2000)
        conn.commit()
        print(f"\nloaded {len(vals):,} rows in {time.time()-t0:.1f}s — committed.")

        cur.execute("select state, count(*) from sightings group by state order by state")
        print("\ndatabase rows per state:")
        for st, n in cur.fetchall():
            print(f"  {st}  {n:,}")
    except Exception:
        conn.rollback()
        print("\nROLLED BACK — nothing was written.")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--replace", action="store_true")
    a = ap.parse_args()

    df = read_csv(CSV)
    rows, skipped = build_rows(df)
    report(rows, skipped, len(df))
    if a.dry_run:
        print("\n--dry-run: no database connection made.")
        sys.exit(0)
    load(rows, a.replace)