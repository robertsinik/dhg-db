r"""
load_ecoregions.py — EPA Level III ecoregions into Postgres + tag every sighting with its ecoregion.
v2: subdivided copy for fast point-in-polygon.
"""
import time, geopandas as gpd, psycopg2
from psycopg2.extras import execute_values
from load_master import db_url

t0 = time.time()
g = gpd.read_file(r"zip://C:\HuntingProject\NewModel\raw_downloads\us_eco_l3.zip").to_crs(4326)
g = g.dissolve(by="US_L3CODE", as_index=False)
g["geometry"] = g["geometry"].make_valid()
print(f"{len(g)} Level III ecoregions read ({time.time()-t0:.0f}s)", flush=True)

conn = psycopg2.connect(db_url()); conn.autocommit = False; cur = conn.cursor()
cur.execute("alter table ecoregions add column if not exists l2_name text, add column if not exists l1_name text")
execute_values(cur, """insert into ecoregions (level, code, name, l2_name, l1_name, geom) values %s
    on conflict (level, code) do update set name = excluded.name, geom = excluded.geom,
    l2_name = excluded.l2_name, l1_name = excluded.l1_name""",
    [(3, r.US_L3CODE, r.US_L3NAME, r.NA_L2NAME, r.NA_L1NAME, r.geometry.wkb_hex) for r in g.itertuples(index=False)],
    template="(%s, %s, %s, %s, %s, ST_Multi(ST_GeomFromWKB(decode(%s,'hex'), 4326)))", page_size=10)
conn.commit()
print(f"ecoregions committed ({time.time()-t0:.0f}s)", flush=True)

cur.execute("""
    drop table if exists ecoregions_sub;
    create table ecoregions_sub as
      select ecoregion_id, level, code, ST_Subdivide(geom, 256) as geom from ecoregions;
    create index ecoregions_sub_geom_idx on ecoregions_sub using gist (geom);
    analyze ecoregions_sub;""")
conn.commit()
cur.execute("select count(*) from ecoregions_sub")
print(f"subdivided into {cur.fetchone()[0]:,} tiles ({time.time()-t0:.0f}s)", flush=True)

cur.execute("alter table sightings add column if not exists ecoregion_code text")
cur.execute("""update sightings s set ecoregion_code = e.code
               from ecoregions_sub e where e.level = 3 and ST_Contains(e.geom, s.geom)
                 and s.ecoregion_code is distinct from e.code""")
n = cur.rowcount; conn.commit()
cur.execute("""select e.name, count(*) from sightings s join ecoregions e on e.code = s.ecoregion_code and e.level = 3
               group by 1 order by 2 desc limit 12""")
print(f"tagged {n:,} sightings ({time.time()-t0:.0f}s). top ecoregions:")
for name, c in cur.fetchall(): print(f"  {c:6,}  {name}")
cur.execute("select count(*) from sightings where ecoregion_code is null")
print(f"untagged (AK/HI or coastal): {cur.fetchone()[0]:,}")
conn.close()
