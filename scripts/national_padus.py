r"""
national_padus.py — PAD-US 4.1 combined layer -> national GeoPackage with access_class + huntable.
Streams the parquet in row groups. Output: ~/dhg/layers/padus/padus_national.gpkg (layer 'padus', EPSG:4326)
"""
import os, json, time
import pyarrow.parquet as pq
import geopandas as gpd
import pandas as pd
from shapely import from_wkb
from pyproj import CRS

HOME = os.path.expanduser("~/dhg")
SRC  = f"{HOME}/raw_downloads/national/padus_4_1_combined.parquet"
OUT  = f"{HOME}/layers/padus/padus_national.gpkg"
KEEP = ["FeatClass","Category","Own_Type","Own_Name","Mang_Type","Mang_Name","Des_Tp","Unit_Nm",
        "State_Nm","GIS_Acres","Pub_Access","GAP_Sts","Date_Est"]
ACCESS = {"OA": "open", "RA": "restricted", "XA": "closed", "UK": "unknown"}

f = pq.ParquetFile(SRC)
geo = json.loads(f.schema_arrow.metadata[b"geo"])
crs_meta = geo["columns"]["SHAPE"].get("crs")
src_crs = CRS.from_user_input(crs_meta) if crs_meta else CRS.from_epsg(4326)
print(f"{f.metadata.num_rows:,} rows, {f.metadata.num_row_groups} row groups, crs={src_crs.to_string()}", flush=True)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
if os.path.exists(OUT): os.remove(OUT)
t0 = time.time(); n = 0; stats = {}
for i in range(f.metadata.num_row_groups):
    tbl = f.read_row_group(i, columns=KEEP + ["SHAPE"]).to_pandas()
    g = gpd.GeoDataFrame(tbl[KEEP], geometry=from_wkb(tbl["SHAPE"]), crs=src_crs)
    if src_crs.to_epsg() != 4326:
        g = g.to_crs(4326)
    g = g[g.geometry.notna() & ~g.geometry.is_empty]
    g["access_class"] = g["Pub_Access"].map(ACCESS).fillna("unknown")
    g["huntable"] = (g["access_class"].isin(["open", "restricted"])
                     & (g["Mang_Name"] != "NPS") & (g["FeatClass"] != "Marine"))
    g.to_file(OUT, layer="padus", driver="GPKG", mode="a" if i else "w")
    n += len(g)
    for k, v in g.groupby(["access_class", "huntable"]).size().items():
        stats[k] = stats.get(k, 0) + int(v)
    if i % 20 == 0:
        print(f"  row group {i}/{f.metadata.num_row_groups}  {n:,} polygons  ({time.time()-t0:.0f}s)", flush=True)
print(f"wrote {n:,} polygons -> {OUT}  ({time.time()-t0:.0f}s)")
print(pd.Series(stats).to_string())
