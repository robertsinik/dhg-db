"""
load_predictions.py — load a stage4 predictions CSV into Postgres.

Usage [WINDOWS PowerShell]:
  python load_predictions.py --csv "C:\\HuntingProject\\NewModel\\predictions_AK_Moose.csv" --run-tag ak_moose_pilot
  python load_predictions.py --csv ... --run-tag ak_moose_pilot --replace-run   # reload that run

Creates the predictions table if missing. Each run_tag is replaced as a whole.
Must sit next to load_master.py. Reads DHG_DB_URL from the environment.
"""
import argparse
import re
import time

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from load_master import db_url, stage_scheme

DDL = """
create table if not exists predictions (
    prediction_id   bigserial primary key,
    run_tag         text not null,
    state           char(2) not null references states(state),
    species_id      integer not null references species(species_id),
    unit_code       text not null,
    unit_type       text,
    region          text,
    season_stage    text not null,
    rank            smallint not null,
    lat             double precision not null,
    lon             double precision not null,
    geom            geometry(Point, 4326)
                    generated always as (ST_SetSRID(ST_MakePoint(lon, lat), 4326)) stored,
    probability     real,
    confidence_tier text,
    n_in_unit       integer,
    n_within_50km   integer,
    basis           text,
    display_label   text,
    created_at      timestamptz not null default now(),
    unique (run_tag, state, species_id, unit_code, season_stage, rank)
);
create index if not exists predictions_geom_idx  on predictions using gist (geom);
create index if not exists predictions_lookup_idx on predictions (state, species_id, season_stage, unit_code, rank);
"""


def parse_basis(s):
    """'model+kde:72_in_unit;66_within_50km' -> (72, 66)"""
    if not isinstance(s, str):
        return (None, None)
    a = re.search(r"(\d+)_in_unit", s)
    b = re.search(r"(\d+)_within_50km", s)
    return (int(a.group(1)) if a else None, int(b.group(1)) if b else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--run-tag", required=True)
    ap.add_argument("--replace-run", action="store_true")
    a = ap.parse_args()

    df = pd.read_csv(a.csv)
    need = {"state", "gmu", "species", "season_stage", "rank", "latitude", "longitude"}
    missing = need - set(df.columns)
    if missing:
        raise SystemExit(f"CSV missing columns: {sorted(missing)}")

    print(f"rows: {len(df):,}   states: {sorted(df['state'].unique())}   species: {sorted(df['species'].unique())}")
    print(f"units: {df['gmu'].nunique()}   stages: {sorted(df['season_stage'].unique())}   max rank: {df['rank'].max()}")
    print(df.groupby(["gmu", "season_stage"]).size().unstack(fill_value=0).to_string())

    conn = psycopg2.connect(db_url())
    conn.autocommit = False
    cur = conn.cursor()
    try:
        cur.execute(DDL)

        cur.execute("select count(*) from predictions where run_tag = %s", (a.run_tag,))
        existing = cur.fetchone()[0]
        if existing and not a.replace_run:
            raise SystemExit(f"run_tag '{a.run_tag}' already has {existing:,} rows. Use --replace-run to reload.")
        if existing:
            cur.execute("delete from predictions where run_tag = %s", (a.run_tag,))

        names = sorted({str(s).strip().title() for s in df["species"].unique()})
        execute_values(cur, "insert into species (name, stage_scheme) values %s on conflict (name) do nothing",
                       [(n, stage_scheme(n)) for n in names])
        cur.execute("select name, species_id from species")
        sp_id = dict(cur.fetchall())

        vals = []
        for r in df.itertuples(index=False):
            n_unit, n_50 = parse_basis(getattr(r, "basis", None))
            vals.append((
                a.run_tag, str(r.state).upper(), sp_id[str(r.species).strip().title()],
                str(r.gmu).strip(), getattr(r, "unit_type", None), str(getattr(r, "region", "")) or None,
                str(r.season_stage).lower(), int(r.rank), float(r.latitude), float(r.longitude),
                float(r.probability) if pd.notna(getattr(r, "probability", None)) else None,
                getattr(r, "confidence_tier", None), n_unit, n_50,
                getattr(r, "basis", None), getattr(r, "display_label", None),
            ))
        cols = ["run_tag","state","species_id","unit_code","unit_type","region","season_stage","rank",
                "lat","lon","probability","confidence_tier","n_in_unit","n_within_50km","basis","display_label"]
        t0 = time.time()
        execute_values(cur, f"insert into predictions ({','.join(cols)}) values %s", vals, page_size=2000)
        conn.commit()
        print(f"\nloaded {len(vals):,} predictions in {time.time()-t0:.1f}s — committed (run_tag = {a.run_tag}).")

        cur.execute("""select unit_code, season_stage, count(*), max(probability)
                       from predictions where run_tag = %s group by 1,2 order by 1,2""", (a.run_tag,))
        print("\nin database:")
        for u, s, n, p in cur.fetchall():
            print(f"  {u:6} {s:6} {n:4}  top p={p:.3f}")
    except Exception:
        conn.rollback()
        print("\nROLLED BACK — nothing was written.")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()