r"""
national_roads.py — one national roads layer with an access class per segment.
  MVUM (USFS)  : class from operational maintenance level 1-5 + surface; seasonal + ohv_allowed flags
  TIGER (2024) : primary/secondary roads for every state -> paved
Output: ~/dhg/layers/roads/roads_national.gpkg  (layer 'roads', EPSG:4326)
"""
import os, urllib.request, time
import geopandas as gpd
import pandas as pd

HOME = os.path.expanduser("~/dhg")
NAT  = f"{HOME}/raw_downloads/national"
OUT  = f"{HOME}/layers/roads/roads_national.gpkg"
FIPS = ["01","02","04","05","06","08","09","10","11","12","13","15","16","17","18","19","20","21","22","23","24","25",
        "26","27","28","29","30","31","32","33","34","35","36","37","38","39","40","41","42","44","45","46","47","48",
        "49","50","51","53","54","55","56"]
LEVEL_CLASS = {"1": "closed", "2": "high_clearance", "3": "improved", "4": "improved", "5": "improved"}
PAVED_SURF  = ("AC ", "BST", "P -", "PCC")

def classify(r):
    lvl  = str(r.get("OPERATIONA", "")).strip()[:1]
    surf = str(r.get("SURFACETYP", "")).upper()
    paved = surf.startswith(PAVED_SURF)
    if lvl in ("4", "5"):
        return "paved" if paved else "improved"
    if lvl in LEVEL_CLASS:
        return LEVEL_CLASS[lvl]
    return "paved" if paved else "improved"

t0 = time.time()
print("reading MVUM ...", flush=True)
m = gpd.read_file(f"{NAT}/mvum/S_USA.Road_MVUM.shp").to_crs(4269).to_crs(4326)
m["road_class"]  = m.apply(classify, axis=1)
m["seasonal"]    = m["MVUM_SYMBO"].astype(str).str.contains("Seasonal", case=False)
m["ohv_allowed"] = m["MVUM_SYMBO"].astype(str).str.contains("all Vehicles", case=False)
m["maint_level"] = m["OPERATIONA"].astype(str).str.strip().str[:1]
m["source"]      = "mvum"
m = m.rename(columns={"NAME": "name", "ID": "road_id", "PASSENGE_1": "open_dates"})
m = m[["road_id", "name", "road_class", "maint_level", "seasonal", "ohv_allowed", "open_dates", "source", "geometry"]]
print(f"  {len(m):,} segments  {m['road_class'].value_counts().to_dict()}  ({time.time()-t0:.0f}s)", flush=True)

print("TIGER primary/secondary roads, 51 states ...", flush=True)
tdir = f"{NAT}/tiger"; os.makedirs(tdir, exist_ok=True)
parts = []
for f in FIPS:
    z = f"{tdir}/tl_2024_{f}_prisecroads.zip"
    if not os.path.exists(z):
        try:
            urllib.request.urlretrieve(f"https://www2.census.gov/geo/tiger/TIGER2024/PRISECROADS/tl_2024_{f}_prisecroads.zip", z)
        except Exception as e:
            print(f"  {f}: download failed {e}"); continue
    try:
        g = gpd.read_file(f"zip://{z}").to_crs(4326)
    except Exception as e:
        print(f"  {f}: read failed {e}"); continue
    g = g.rename(columns={"LINEARID": "road_id", "FULLNAME": "name"})
    g["road_class"] = "paved"; g["maint_level"] = None; g["seasonal"] = False; g["ohv_allowed"] = False
    g["open_dates"] = None; g["source"] = "tiger_" + g["RTTYP"].astype(str)
    parts.append(g[["road_id", "name", "road_class", "maint_level", "seasonal", "ohv_allowed", "open_dates", "source", "geometry"]])
t = pd.concat(parts, ignore_index=True)
print(f"  TIGER total {len(t):,}  ({time.time()-t0:.0f}s)", flush=True)

roads = gpd.GeoDataFrame(pd.concat([m, t], ignore_index=True), crs=4326)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
if os.path.exists(OUT): os.remove(OUT)
roads.to_file(OUT, layer="roads", driver="GPKG")
print(f"wrote {len(roads):,} segments -> {OUT}  ({time.time()-t0:.0f}s)")
print(roads.groupby(["source", "road_class"]).size().to_string())
print("mvum seasonal:", int(m["seasonal"].sum()), " ohv_allowed:", int(m["ohv_allowed"].sum()))
