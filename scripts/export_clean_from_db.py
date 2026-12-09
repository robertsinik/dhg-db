"""
export_clean_from_db.py — write cleaned/sightings_clean.csv from Postgres.

Replaces clean_sightings.py. Produces the same 22 columns in the same order,
so stage2_enrich.py and everything downstream run unchanged.

Usage [WINDOWS PowerShell]:
  python export_clean_from_db.py                 # active states from clean_sightings.py
  python export_clean_from_db.py --states AZ CO  # explicit list
  python export_clean_from_db.py --all           # every state in the database

Reads DHG_DB_URL from the environment.
"""
import argparse
import os
import re
import sys

import pandas as pd
import psycopg2

OUT = r"C:\HuntingProject\NewModel\cleaned\sightings_clean.csv"
CLEAN_SCRIPT = r"C:\HuntingProject\NewModel\clean_sightings.py"

COLUMNS = ["Last Upload", "Record Number", "State", "Species", "# of Animals", "Description",
           "Location Confidence", "Date", "Popularity", "Source", "Unit", "GPS", "Latitude",
           "Longitude", "Month", "season_stage", "elev_ft", "if", "Unit.1", "elev_ft.1",
           "season_stage.1", "Unit_Legacy"]

SQL = """
select s.legacy_row, s.state, sp.name as species, s.n_animals, s.description,
       s.location_confidence, s.sighted_on, s.popularity, s.unit_code,
       s.lat, s.lon, s.elev_ft, s.season_stage
from sightings s
join species sp using (species_id)
where s.state = any(%s)
order by s.legacy_row
"""


def db_url():
    url = os.environ.get("DHG_DB_URL")
    if not url:
        raise SystemExit("DHG_DB_URL not set.")
    if not re.search(r":\d+/\w+$", url):
        url = url.rstrip("/") + ":5432/postgres"
    return url


def active_states_from_script():
    """Pull ACTIVE_STATES out of clean_sightings.py without executing it."""
    try:
        src = open(CLEAN_SCRIPT, encoding="utf-8", errors="ignore").read()
    except OSError:
        return None
    m = re.search(r"ACTIVE_STATES\s*=\s*[\[\{\(](.*?)[\]\}\)]", src, re.S)
    if not m:
        return None
    states = re.findall(r"['\"]([A-Z]{2})['\"]", m.group(1))
    return sorted(set(states)) or None


def fmt_date(d):
    return f"{d.month}/{d.day}/{d.year}" if d else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--states", nargs="+")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()

    if a.states:
        states = [s.upper() for s in a.states]
    elif a.all:
        states = None
    else:
        states = active_states_from_script()
        if not states:
            raise SystemExit("could not read ACTIVE_STATES from clean_sightings.py; pass --states or --all")

    conn = psycopg2.connect(db_url())
    if states is None:
        df = pd.read_sql(SQL.replace("where s.state = any(%s)", ""), conn)
    else:
        df = pd.read_sql(SQL, conn, params=(states,))
    conn.close()

    stage = df["season_stage"].fillna("").str.upper()
    gps = df["lat"].map(lambda v: f"{v:.5f}") + ", " + df["lon"].map(lambda v: f"{v:.5f}")

    out = pd.DataFrame({
        "Last Upload":         "",
        "Record Number":       df["legacy_row"].astype(float),
        "State":               df["state"],
        "Species":             df["species"],
        "# of Animals":        df["n_animals"].astype("Int64"),
        "Description":         df["description"].fillna(""),
        "Location Confidence": df["location_confidence"].fillna(""),
        "Date":                df["sighted_on"].map(fmt_date),
        "Popularity":          df["popularity"].fillna(""),
        "Source":              "",
        "Unit":                df["unit_code"].fillna(""),
        "GPS":                 gps,
        "Latitude":            df["lat"],
        "Longitude":           df["lon"],
        "Month":               df["sighted_on"].map(lambda d: d.strftime("%B") if d else ""),
        "season_stage":        stage,
        "elev_ft":             df["elev_ft"].astype("Int64"),
        "if":                  "",
        "Unit.1":              "",
        "elev_ft.1":           df["elev_ft"].astype("Int64"),
        "season_stage.1":      stage,
        "Unit_Legacy":         df["unit_code"].fillna(""),
    })[COLUMNS]

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out.to_csv(OUT, index=False)

    print(f"wrote {len(out):,} rows -> {OUT}")
    print(f"states ({len(out['State'].unique())}): {', '.join(sorted(out['State'].unique()))}")
    print("\nrows per state × species (top 25):")
    print(out.groupby(["State", "Species"]).size().sort_values(ascending=False).head(25).to_string())


if __name__ == "__main__":
    main()