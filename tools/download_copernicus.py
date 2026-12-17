"""Télécharge une semaine de vagues réelles en Méditerranée depuis Copernicus Marine.

Prérequis (une seule fois) :
    pip install copernicusmarine xarray netCDF4
    copernicusmarine login          # compte gratuit : https://data.marine.copernicus.eu/register

Exemple :
    python tools/download_copernicus.py --start 2025-10-06 --days 8 --out data/meteo/copernicus_2025-10-06.nc

Jeu de données : MEDSEA_ANALYSISFORECAST_WAV_006_017, dataset cmems_mod_med_wav_anfc_4.2km_PT1H-i
(horaire, 1/24 deg). Variables : VHM0 (hauteur significative), VMDR (direction d'où viennent les vagues).
La grille est ramenée à 1/8 deg (moyenne 3 x 3) et le pas de temps peut être espacé, pour garder un
fichier léger (~70 Mo pour 8 jours au pas horaire, ~25 Mo au pas de 3 h).
"""
import argparse
import os
import numpy as np

DATASET = "cmems_mod_med_wav_anfc_4.2km_PT1H-i"
BBOX = dict(minimum_longitude=-6.0, maximum_longitude=36.5, minimum_latitude=30.0, maximum_latitude=46.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True, help="date du jour 0 de la croisière (AAAA-MM-JJ)")
    ap.add_argument("--days", type=int, default=8, help="nombre de jours (8 = croisière de 7 nuits)")
    ap.add_argument("--coarsen", type=int, default=3, help="facteur de réduction spatiale (3 -> 1/8 deg)")
    ap.add_argument("--step-h", type=int, default=1, help="pas de temps gardé (heures)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    import copernicusmarine
    import xarray as xr  # noqa: F401  (requis par open_dataset)

    end = (np.datetime64(a.start) + np.timedelta64(a.days, "D") - np.timedelta64(1, "h")).astype(str)
    out = a.out or os.path.join("data", "meteo", f"copernicus_{a.start}.nc")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    print(f"Ouverture distante de {DATASET} du {a.start} au {end} ...")
    ds = copernicusmarine.open_dataset(dataset_id=DATASET, variables=["VHM0", "VMDR"],
                                       start_datetime=a.start, end_datetime=end, **BBOX)
    if a.step_h > 1:
        ds = ds.isel(time=slice(None, None, a.step_h))
    if a.coarsen > 1:
        # direction : moyenne vectorielle (on ne moyenne pas des angles directement)
        rad = np.deg2rad(ds["VMDR"])
        c = np.cos(rad).coarsen(latitude=a.coarsen, longitude=a.coarsen, boundary="trim").mean()
        s = np.sin(rad).coarsen(latitude=a.coarsen, longitude=a.coarsen, boundary="trim").mean()
        hs = ds["VHM0"].coarsen(latitude=a.coarsen, longitude=a.coarsen, boundary="trim").mean()
        vmdr = (np.rad2deg(np.arctan2(s, c)) + 360) % 360
        ds = hs.to_dataset(name="VHM0")
        ds["VMDR"] = vmdr
    print("Téléchargement et réduction (quelques minutes) ...")
    ds = ds.load()
    ds.attrs.update(source="Copernicus Marine Service, " + DATASET,
                    note=f"réduit {a.coarsen}x{a.coarsen}, pas {a.step_h} h, par Fleet Conductor")
    enc = {v: dict(zlib=True, complevel=4, dtype="float32") for v in ("VHM0", "VMDR")}
    ds.to_netcdf(out, encoding=enc)
    print(f"Écrit : {out}  ({os.path.getsize(out) / 1e6:.1f} Mo), Hs max {float(ds.VHM0.max()):.1f} m")
    print(f"Ensuite : python run.py --weather-file {out} --start {a.start}")


if __name__ == "__main__":
    main()
