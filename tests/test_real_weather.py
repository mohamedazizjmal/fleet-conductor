"""Test du lecteur de météo réelle, sans réseau.

On fabrique des fichiers au FORMAT EXACT des deux sources à partir d'un champ connu (le scénario
synthétique "mistral") :
  - NetCDF Copernicus : dimensions time/latitude/longitude, variables VHM0 et VMDR, NaN à terre ;
  - NPZ Open-Meteo : construit par parse_response() à partir de réponses JSON simulées de l'API
    (liste d'objets {"hourly": {"time": [...], "wave_height": [...], "wave_direction": [...]}}).
Puis on vérifie que load_waves() restitue Hs et la direction aux points de mer.

    python tests/test_real_weather.py [--keep]   # --keep garde le .nc pour un essai de run.py
"""
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from fc.weather import scenario  # noqa: E402
from fc.real_weather import load_waves  # noqa: E402
from global_land_mask import globe  # noqa: E402

START = "2025-10-06"


def make_copernicus(path, days=8, res=0.125):
    import xarray as xr
    ref = scenario("mistral")
    lats = np.arange(30.0, 46.0, res)
    lons = np.arange(-6.0, 36.5, res)
    times = np.datetime64(START + "T00") + np.arange(24 * days) * np.timedelta64(1, "h")
    LON, LAT = np.meshgrid(lons, lats)
    land = globe.is_land(LAT, LON)
    th = np.arange(24 * days, dtype=float)
    hs = np.stack([np.where(land, np.nan, ref.hs(LAT, LON, t)) for t in th]).astype("float32")
    wd = np.stack([np.where(land, np.nan, ref.direction(LAT, LON, t)) for t in th]).astype("float32")
    ds = xr.Dataset({"VHM0": (("time", "latitude", "longitude"), hs),
                     "VMDR": (("time", "latitude", "longitude"), wd)},
                    coords=dict(time=times, latitude=lats, longitude=lons))
    ds.VHM0.attrs.update(standard_name="sea_surface_wave_significant_height", units="m")
    ds.VMDR.attrs.update(standard_name="sea_surface_wave_from_direction", units="degree")
    ds.to_netcdf(path)
    return ref


def make_openmeteo(path, days=8, res=0.5):
    from download_openmeteo import sea_points, parse_response
    ref = scenario("meltem")
    lats, lons, pts = sea_points(res)
    times = np.datetime64(START + "T00") + np.arange(24 * days) * np.timedelta64(1, "h")
    tstr = [str(t)[:16] for t in times.astype("datetime64[m]")]
    tindex = {t: k for k, t in enumerate(tstr)}
    hs = np.full((len(times), len(lats), len(lons)), np.nan, dtype="float32")
    wd = np.full_like(hs, np.nan)
    th = np.arange(len(times), dtype=float)
    for b in range(0, len(pts), 100):
        batch = pts[b:b + 100]
        payload = [{"latitude": la, "longitude": lo,
                    "hourly": {"time": tstr,
                               "wave_height": [round(float(v), 2) for v in ref.hs(la, lo, th)],
                               "wave_direction": [int(v) for v in ref.direction(la, lo, th)]}}
                   for la, lo, _, _ in batch]
        parse_response(payload, batch, hs, wd, tindex)
    np.savez_compressed(path, time=times.astype("datetime64[h]").astype(str), lat=lats, lon=lons, hs=hs, dir=wd)
    return ref


def check(ref, w, label, tol_hs, tol_dir):
    rng = np.random.default_rng(1)
    la = rng.uniform(32, 44, 4000)
    lo = rng.uniform(-4, 35, 4000)
    sea = ~globe.is_land(la, lo)
    la, lo = la[sea], lo[sea]
    t = rng.uniform(0, 180, len(la))
    e_hs = np.abs(w.hs(la, lo, t) - ref.hs(la, lo, t))
    d = np.abs(((w.direction(la, lo, t) - ref.direction(la, lo, t)) + 180) % 360 - 180)
    print(f"{label} : {w.describe()}")
    print(f"   écart Hs médian {np.median(e_hs):.3f} m, 95e centile {np.percentile(e_hs, 95):.3f} m ; "
          f"écart direction médian {np.median(d):.1f} deg")
    assert np.median(e_hs) < tol_hs and np.median(d) < tol_dir, label
    assert abs(w.t[0]) < 1e-9, "t = 0 doit être le jour 0 à 0 h"


def main():
    os.makedirs(os.path.join(ROOT, "data", "meteo"), exist_ok=True)
    nc = os.path.join(ROOT, "data", "meteo", "TEST_format_copernicus.nc")
    npz = os.path.join(ROOT, "data", "meteo", "TEST_format_openmeteo.npz")
    check(make_copernicus(nc), load_waves(nc, START), "Copernicus (.nc)", 0.05, 3.0)
    check(make_openmeteo(npz), load_waves(npz, START), "Open-Meteo (.npz)", 0.15, 8.0)
    if "--keep" not in sys.argv:
        os.remove(nc)
        os.remove(npz)
    print("OK : les deux formats sont lus correctement")


if __name__ == "__main__":
    main()
