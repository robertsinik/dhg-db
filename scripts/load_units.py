r"""
load_units.py — unit polygons into Postgres (with species scope) + spatial assignment of sightings.

  python load_units.py --dry-run          # report, write nothing
  python load_units.py                    # load/refresh all unit polygons
  python load_units.py --states OR WY     # just these
  python load_units.py --assign --states ...        # fix blank/invalid codes (species-aware)
  python load_units.py --assign --force --states ...  # also overwrite valid-but-elsewhere codes
"""
import argparse
import glob
import json
import os
import time
from collections import Counter

import geopandas as gpd
import psycopg2
from psycopg2.extras import execute_values

from load_master import db_url

NEWMODEL = r"C:\HuntingProject\NewModel"
CONFIG_DIR = os.path.join(NEWMODEL, "state_config")
GMU = os.path.join(NEWMODEL, "raw_downloads", "gmu")

# state -> (path, unit_type, field, species_scope) for the DEFAULT set when convention can't find it
OVERRIDES = {
    "AK": (os.path.join(GMU, r"AK\Subunits.shp"), None, None, None),
    "AZ": (r"C:\HuntingProject\Claude Code\unit_boundaries\units_AZ.shp", None, "unit_id", None),
    "WI": (os.path.join(GMU, r"WI\wi_dmu.geojson"), None, None, None),
    "WY": (os.path.join(GMU, r"WY\Deer\DeerHuntAreas.shp"), "deer_area", None, ["Deer"]),
}
# additional species-specific sets: state -> list of (path, field, unit_type, species_scope)
SPECIES_SETS = {
    "OR": [(os.path.join(GMU, r"OR\OR_deer_units.shp"), "HuntArea", "deer_unit", ["Deer"])],
    "WY": [(os.path.join(GMU, r"WY\Elk\ElkHuntAreas.shp"), "HUNTAREA", "elk_area", ["Elk"])],
}
SKIP_WORDS = ("original", "pilot", "destinations", "census", "deer_units", "herdunits")
SENTINEL = "('NATIONAL PARK','PARK','IGNORE','EMP')"


def load_config(state):
    p = os.path.join(CONFIG_DIR, f"{state}.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def resolve_file(state, cfg):
    if state in OVERRIDES:
        return OVERRIDES[state][0]
    for key in ("shapefile", "gmu_layer_path"):
        if cfg.get(key):
            p = cfg[key]
            return p if os.path.isabs(p) else os.path.join(NEWMODEL, p)
    folder = os.path.join(GMU, state)
    cands = [p for ext in ("*.shp", "*.geojson", "*.gpkg") for p in glob.glob(os.path.join(folder, ext))]
    cands = [p for p in cands if not any(w in os.path.basename(p).lower() for w in SKIP_WORDS)]
    if len(cands) > 1:
        cands = [c for c in cands if c.lower().endswith(".shp")] or cands
    if len(cands) == 1:
        return cands[0]
    raise FileNotFoundError(f"{len(cands)} candidate files in {folder}: {[os.path.basename(c) for c in cands]}")


def read_polys(path, field, filter_out=()):
    if not os.path.exists(path):
        return None, f"file not found: {path}"
    g = gpd.read_file(path)
    if field not in g.columns:
        return None, f"field '{field}' not in {os.path.basename(path)}: {list(g.columns)}"
    g = g.to_crs(4326)
    g["unit_code"] = g[field].astype(str).str.strip().str.upper().str.replace(r"\.0$", "", regex=True)
    g = g[g["unit_code"].ne("") & ~g["unit_code"].isin(["NAN", "NONE", "0"])]
    for suf in filter_out:
        g = g[~g["unit_code"].str.contains(suf, case=False, regex=False)]
    g = g.dissolve(by="unit_code", as_index=False)[["unit_code", "geometry"]]
    g["geometry"] = g["geometry"].make_valid()
    return g, os.path.basename(path)


def unit_sets(state, cfg):
    """yield (gdf_or_None, info, unit_type, species_scope) for the default set and any species sets"""
    ov = OVERRIDES.get(state, (None, None, None, None))
    field = ov[2] or cfg.get("unit_id_field")
    if field:
        try:
            path = resolve_file(state, cfg)
            g, info = read_polys(path, field, cfg.get("filter_out_suffixes", []))
        except FileNotFoundError as e:
            g, info = None, str(e)
        yield g, info, ov[1] or cfg.get("default_unit_type") or "unit", ov[3]
    else:
        yield None, f"no unit_id_field (unit_system={cfg.get('unit_system')})", None, None
    for path, fld, utype, scope in SPECIES_SETS.get(state, []):
        g, info = read_polys(path, fld)
        yield g, info, utype, scope


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--states", nargs="+")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--assign", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    states = [s.upper() for s in a.states] if a.states else \
             sorted(os.path.basename(p)[:-5].upper() for p in glob.glob(os.path.join(CONFIG_DIR, "*.json")))

    conn = psycopg2.connect(db_url())
    conn.autocommit = False
    cur = conn.cursor()
    try:
        if not a.assign:
            total = 0
            for st in states:
                cfg = load_config(st)
                if not cfg:
                    print(f"{st}: no config"); continue
                for g, info, utype, scope in unit_sets(st, cfg):
                    tag = f"{st}{'/' + ','.join(scope) if scope else ''}"
                    if g is None:
                        print(f"{tag}: SKIP - {info}"); continue
                    print(f"{tag:10} {len(g):4} units  type={utype:10} from {info:32} e.g. {list(g['unit_code'])[:5]}")
                    if a.dry_run:
                        continue
                    rows = [(st, r.unit_code, utype, scope, r.geometry.wkb_hex) for r in g.itertuples(index=False)]
                    execute_values(cur, """
                        insert into units (state, unit_code, unit_type, species_scope, geom)
                        values %s
                        on conflict (state, unit_code, coalesce(species_scope, '{}'::text[]))
                        do update set unit_type = excluded.unit_type, geom = excluded.geom""",
                        rows, template="(%s, %s, %s, %s, ST_Multi(ST_GeomFromWKB(decode(%s,'hex'), 4326)))")
                    total += len(rows)
            if a.dry_run:
                conn.rollback(); print("\n--dry-run: nothing written."); return
            conn.commit()
            print(f"\nloaded/updated {total:,} unit polygons - committed.")
            cur.execute("""select state, count(*) filter (where species_scope is null) as dflt,
                                  count(*) filter (where species_scope is not null) as scoped
                           from units group by 1 order by 1""")
            print("units in database: " + ", ".join(f"{s}:{d}+{sc}" for s, d, sc in cur.fetchall()))
            return

        # ---------------- assignment (species-aware via unit_for)
        print("sightings vs units (spatial, species-aware):")
        cur.execute("""
            with hit as (
              select s.sighting_id, s.state, s.unit_code as old_code,
                     unit_for(s.state, sp.name, s.geom) as new_code
              from sightings s join species sp using (species_id)
              where s.state = any(%s))
            select state,
                   count(*) filter (where new_code is not null) as in_unit,
                   count(*) filter (where new_code is null) as no_unit,
                   count(*) filter (where new_code is not null and old_code is null) as blank,
                   count(*) filter (where new_code is not null and upper(trim(old_code)) = new_code) as match,
                   count(*) filter (where new_code is not null and old_code is not null and upper(trim(old_code)) <> new_code
                                    and upper(trim(old_code)) not in (select unit_code from units x where x.state = hit.state)) as invalid_code,
                   count(*) filter (where new_code is not null and old_code is not null and upper(trim(old_code)) <> new_code
                                    and upper(trim(old_code)) in (select unit_code from units x where x.state = hit.state)) as valid_but_elsewhere
            from hit group by state order by state""", (states,))
        print(f"  {'st':2} {'in_unit':>8} {'no_unit':>8} {'blank':>6} {'match':>7} {'invalid':>8} {'elsewhere':>10}")
        for r in cur.fetchall():
            print(f"  {r[0]:2} {r[1]:8,} {r[2]:8,} {r[3]:6,} {r[4]:7,} {r[5]:8,} {r[6]:10,}")

        cond = (f"(s.unit_code is null or upper(trim(s.unit_code)) not in (select unit_code from units x where x.state = s.state))"
                f" and coalesce(upper(trim(s.unit_code)),'') not in {SENTINEL}")
        if a.force:
            cond = f"coalesce(upper(trim(s.unit_code)),'') not in {SENTINEL}"
        if a.dry_run:
            conn.rollback(); print("\n--dry-run: nothing written."); return

        cur.execute(f"""
            with tgt as (
              select s.sighting_id, s.unit_code as old_code, unit_for(s.state, sp.name, s.geom) as new_code
              from sightings s join species sp using (species_id)
              where s.state = any(%s) and ({cond})),
            chg as (select * from tgt where new_code is not null and new_code is distinct from upper(trim(old_code))),
            logged as (
              insert into enrichment_log (sighting_id, field, old_value, new_value, source)
              select sighting_id, 'unit_code', old_code, new_code, 'spatial_assign_units_v3' from chg returning sighting_id)
            update sightings s set unit_code = c.new_code, unit_legacy = coalesce(s.unit_legacy, s.unit_code)
            from chg c where c.sighting_id = s.sighting_id
            returning s.state""", (states,))
        changed = [r[0] for r in cur.fetchall()]
        conn.commit()
        print(f"\nreassigned {len(changed):,} sightings - committed. " +
              ", ".join(f"{s}:{n}" for s, n in sorted(Counter(changed).items())))
    except Exception:
        conn.rollback(); print("\nROLLED BACK - nothing was written."); raise
    finally:
        conn.close()


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"({time.time()-t0:.0f}s)")

