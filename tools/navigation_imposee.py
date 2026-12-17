"""Navigation sur un itinéraire vendu d'avance : que vaut chaque niveau d'optimisation de la navigation ?

    python tools/navigation_imposee.py                    # plan "calme" exécuté pendant le mistral
    python tools/navigation_imposee.py --plan calme --meteo meltem

Les compagnies vendent les escales des mois à l'avance : quand la tempête arrive, on ne change
pas les ports, seulement la NAVIGATION (route, vitesse, heures de départ et d'arrivée à l'intérieur
des mêmes jours d'escale). On compare, pour les mêmes escales :
  1. sans adaptation : routes et vitesses prévues pour la météo du plan, rejouées dans la vraie météo ;
  2. navigation v1  : 3 routes figées, vitesse constante sur chaque trajet ;
  3. navigation v2  : + routage météo dépendant de l'heure de départ + profil de vitesse optimisé.
Sortie : results/navigation_imposee_<plan>_<meteo>.json
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import run  # noqa: E402
from fc.config import Config  # noqa: E402
from fc.data import load_csv  # noqa: E402
from fc.grid import SeaGrid  # noqa: E402
from fc.physics import ShipModel  # noqa: E402
from fc.extensions import evaluate_under  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default="calme", help="scénario dont on reprend les escales (results/<plan>/)")
    ap.add_argument("--meteo", default="mistral", help="météo réellement rencontrée (scénario ou fichier .nc/.npz)")
    ap.add_argument("--start", default=None)
    args = ap.parse_args()

    cfg = Config()
    data = load_csv(cfg.data_dir)
    grid = SeaGrid(cfg)
    ships = {s: ShipModel(data.ships.loc[s], data.fuels, cfg) for s in cfg.ship_ids}

    # le plan vendu : colonnes choisies du scénario de référence, reconstruites depuis son cache v2
    plan_weather = run.SCENARIOS.get(args.plan, (args.plan, 1.0))[0]
    _, routes_plan, legs_plan = run.prepare(cfg, data, grid, ships, plan_weather, "results", args.start)
    res_plan = json.load(open(os.path.join("results", args.plan, "resultats.json"), encoding="utf-8"))
    import pandas as pd
    sold = pd.read_csv(os.path.join("results", args.plan, "trajets.csv"))

    def index(legs):
        return {(o.ship, o.i, o.j, o.d0, o.h0, o.d1, o.h1): o for s in legs for v in legs[s].values() for o in v}

    planned = index(legs_plan)

    def trace(R, o, step=3):
        cells = R["cells"]
        idx = list(range(0, len(cells), step))
        if idx[-1] != len(cells) - 1:
            idx.append(len(cells) - 1)
        return dict(lat=[round(float(grid.cell_lat[cells[k]]), 3) for k in idx],
                    lon=[round(float(grid.cell_lon[cells[k]]), 3) for k in idx],
                    kind=R.get("kind", "la plus courte"), dist=round(float(R["length_nm"])),
                    v=round(float(o.v), 1),
                    vmin=round(float(o.vprof.min()) if getattr(o, "vprof", None) is not None else o.v, 1),
                    vmax=round(float(o.vprof.max()) if getattr(o, "vprof", None) is not None else o.v, 1))
    traces = {}
    rows = list(sold.itertuples())

    # 1. sans adaptation : on rejoue les trajets prévus dans la vraie météo
    class Col:
        def __init__(self, legs):
            self.legs, self.calls = legs, []
    waves_real = run.load_waves(args.meteo, args.start)
    by_ship = {}
    for r in rows:
        by_ship.setdefault(r.ship, []).append(planned[(r.ship, r.de, r.vers, r.jour_dep, r.h_dep, r.jour_arr, r.h_arr)])
    ev = {s: evaluate_under(Col(L), ships[s], routes_plan, waves_real, data, cfg) for s, L in by_ship.items()}
    for r in rows:
        k = (r.ship, r.de, r.vers, r.jour_dep, r.jour_arr)
        o = planned[(r.ship, r.de, r.vers, r.jour_dep, r.h_dep, r.jour_arr, r.h_arr)]
        one = evaluate_under(Col([o]), ships[r.ship], routes_plan, waves_real, data, cfg)
        traces[k] = dict(ship=r.ship, de=r.de, vers=r.vers, jour_dep=int(r.jour_dep), jour_arr=int(r.jour_arr),
                         sans_adaptation=dict(trace(routes_plan[(o.i, o.j)][o.route], o),
                                              cout=one["cost"], malades=one["sick"], hs_max=one.get("max_hs")))
    out = {"sans_adaptation": dict(cout=sum(v["cost"] for v in ev.values()), co2=sum(v["co2"] for v in ev.values()),
                                   malades=sum(v["sick"] for v in ev.values()),
                                   J=sum(v["J"] for v in ev.values()),
                                   trajets_dangereux=sum(v["unsafe_legs"] for v in ev.values()))}

    # 2 et 3 : meilleure navigation possible pour les mêmes jours d'escale
    for mode in ("v1", "v2"):
        cfg.routage_dynamique = cfg.vitesse_variable = (mode == "v2")
        _, routes, legs = run.prepare(cfg, data, grid, ships, args.meteo, "results", args.start)
        idx = {}
        for o in (o for s in legs for v in legs[s].values() for o in v):
            k = (o.ship, o.i, o.j, o.d0, o.d1)
            if k not in idx or o.J < idx[k].J:
                idx[k] = o
        t = dict(cout=0.0, co2=0.0, malades=0.0, J=0.0, trajets_impossibles=0, profil_variable=0, routage_meteo=0)
        for r in rows:
            o = idx.get((r.ship, r.de, r.vers, r.jour_dep, r.jour_arr))
            if o is None:
                t["trajets_impossibles"] += 1
                continue
            t["cout"] += o.cost; t["co2"] += o.co2; t["malades"] += o.sick; t["J"] += o.J
            t["profil_variable"] += int(getattr(o, "vprof", None) is not None)
            traces[(r.ship, r.de, r.vers, r.jour_dep, r.jour_arr)][f"navigation_{mode}"] = dict(
                trace(routes[(o.i, o.j)][o.route], o), cout=o.cost, malades=o.sick, hs_max=o.max_hs)
            t["routage_meteo"] += int(routes[(o.i, o.j)][o.route].get("kind") == "routage météo")
        out[f"navigation_{mode}"] = t
    cfg.routage_dynamique = cfg.vitesse_variable = True
    out["trajets"] = list(traces.values())
    out["parametres"] = dict(plan=args.plan, meteo=args.meteo, trajets=len(rows),
                             itineraires=res_plan.get("itineraires"))

    print(f"Escales du plan « {args.plan} » ({len(rows)} trajets), météo rencontrée : {args.meteo}")
    print(f"{'':22s}{'coût trajets (€)':>18s}{'CO2 (t)':>10s}{'malades':>10s}")
    for k, lab in [("sans_adaptation", "sans adaptation"), ("navigation_v1", "navigation v1"),
                   ("navigation_v2", "navigation v2")]:
        v = out[k]
        print(f"{lab:22s}{v['cout']:>18,.0f}{v['co2']:>10,.0f}{v['malades']:>10,.0f}")
    v2 = out["navigation_v2"]
    print(f"v2 : {v2['routage_meteo']} trajet(s) en routage météo, {v2['profil_variable']} avec vitesse variable")
    with open(os.path.join("results", f"navigation_imposee_{args.plan}_{os.path.splitext(os.path.basename(args.meteo))[0]}.json"),
              "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False, default=float)


if __name__ == "__main__":
    main()
