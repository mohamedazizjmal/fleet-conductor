"""Valeur de la solution stochastique (VSS) : planifier avec une météo incertaine vaut-il la peine ?

    python tools/valeur_stochastique.py                 # scénario mistral, 30 météos hors échantillon
    python tools/valeur_stochastique.py calme --m 50
    python tools/valeur_stochastique.py --weather-file data/meteo/copernicus_2025-10-06.nc --start 2025-10-06

Deux plans sont optimisés par génération de colonnes :
  - DÉTERMINISTE : la prévision est prise pour vraie (modèle habituel) ;
  - STOCHASTIQUE : chaque trajet est évalué sur un ensemble de K prévisions (coût espéré),
    avec la contrainte P(Hs > seuil de sécurité) <= alpha (fc/uncertainty.py).
Puis les deux plans sont rejoués SANS replanification sur M autres météos possibles
(tirées avec une autre graine : hors échantillon). On compare coût agrégé moyen, P90,
malades et trajets au-delà du seuil de sécurité.

VSS = E[J du plan déterministe] - E[J du plan stochastique]  (>= 0 : le stochastique paie).
Sorties : results/valeur_stochastique_<scénario>.{json,csv}
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import run  # noqa: E402
from fc.config import Config  # noqa: E402
from fc.data import load_csv  # noqa: E402
from fc.grid import SeaGrid  # noqa: E402
from fc.physics import ShipModel  # noqa: E402
from fc.columns import capacities, build_call_options  # noqa: E402
from fc.cg import column_generation  # noqa: E402
from fc.extensions import evaluate_under  # noqa: E402
from fc.uncertainty import ForecastEnsemble  # noqa: E402


def evaluate(plan, ships, routes, members, data, cfg):
    rows = []
    for k, w in enumerate(members):
        ev = {s: evaluate_under(c, ships[s], routes, w, data, cfg) for s, c in plan.items()}
        rows.append(dict(membre=k, J=sum(v["J"] for v in ev.values()), cout=sum(v["cost"] for v in ev.values()),
                         co2=sum(v["co2"] for v in ev.values()), malades=sum(v["sick"] for v in ev.values()),
                         trajets_dangereux=sum(v["unsafe_legs"] for v in ev.values())))
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", nargs="?", default="mistral", help="calme | mistral | meltem")
    ap.add_argument("--weather-file", default=None)
    ap.add_argument("--start", default=None)
    ap.add_argument("--m", type=int, default=30, help="météos hors échantillon pour l'évaluation")
    ap.add_argument("--k", type=int, default=None, help="membres de l'ensemble pour l'optimisation")
    ap.add_argument("--sigma-jour", type=float, default=None, help="erreur relative sur Hs ajoutée par jour d'échéance")
    ap.add_argument("--decalage", type=float, default=None, help="erreur de calendrier des tempêtes (h par jour)")
    ap.add_argument("--alpha", type=float, default=None, help="probabilité maximale de dépasser le seuil de sécurité")
    args = ap.parse_args()

    weather = args.weather_file or args.scenario
    tag = os.path.splitext(os.path.basename(weather))[0]
    cfg = Config()
    if args.k:
        cfg.n_membres = args.k
    if args.sigma_jour is not None:
        cfg.sigma_jour = args.sigma_jour
    if args.decalage is not None:
        cfg.decalage_h_jour = args.decalage
    if args.alpha is not None:
        cfg.alpha_securite = args.alpha
    suffix = "" if (args.sigma_jour, args.decalage, args.alpha) == (None, None, None) else \
        f"_s{cfg.sigma_jour:g}_d{cfg.decalage_h_jour:g}_a{cfg.alpha_securite:g}"
    data = load_csv(cfg.data_dir)
    grid = SeaGrid(cfg)
    ships = {s: ShipModel(data.ships.loc[s], data.fuels, cfg) for s in cfg.ship_ids}
    cap = capacities(data.ports, background=True, scale=1.0)
    calls = {s: build_call_options(m, data, cfg, cap) for s, m in ships.items()}
    bits = run.list_bits(data)
    quiet = lambda *_: None  # noqa: E731

    plans = {}
    for mode in ("deterministe", "stochastique"):
        cfg.incertitude = mode == "stochastique"
        t0 = time.time()
        waves, routes, legs = run.prepare(cfg, data, grid, ships, weather, "results", args.start)
        res = column_generation(ships, legs, calls, cfg, cap, bits, log=quiet)
        plans[mode] = res.chosen
        print(f"{mode:13s} : plan optimisé en {time.time() - t0:.0f} s, écart {res.gap:.1e}")
    cfg.incertitude = False

    # les index de route renvoient aux mêmes routes dans les deux caches (mêmes routes, même météo)
    members = ForecastEnsemble.from_cfg(waves, cfg, k=args.m, seed=1000).members
    out, tables = {}, []
    for mode, plan in plans.items():
        df = evaluate(plan, ships, routes, members, data, cfg)
        df.insert(0, "plan", mode)
        tables.append(df)
        out[mode] = dict(J_moyen=df.J.mean(), J_p90=df.J.quantile(0.9), cout_moyen=df.cout.mean(),
                         co2_moyen=df.co2.mean(), malades_moyen=df.malades.mean(), malades_p90=df.malades.quantile(0.9),
                         trajets_dangereux_moyen=df.trajets_dangereux.mean(),
                         p_au_moins_un_trajet_dangereux=float((df.trajets_dangereux > 0).mean()),
                         itineraires={s: c.describe() for s, c in plan.items()})
    d, s = out["deterministe"], out["stochastique"]
    out["VSS_eur"] = d["J_moyen"] - s["J_moyen"]
    out["parametres"] = dict(meteo=weather, K=cfg.n_membres, M=args.m, alpha=cfg.alpha_securite,
                             sigma0=cfg.sigma0, sigma_jour=cfg.sigma_jour, decalage_h_jour=cfg.decalage_h_jour)
    changed = [x for x in plans["deterministe"]
               if plans["deterministe"][x].describe() != plans["stochastique"][x].describe()]
    out["navires_differents"] = changed

    print(f"\nÉvaluation sur {args.m} météos hors échantillon ({weather}) :")
    print(f"{'':28s}{'déterministe':>16s}{'stochastique':>16s}")
    for lab, key, f in [("coût agrégé moyen (€)", "J_moyen", "{:,.0f}"), ("coût agrégé P90 (€)", "J_p90", "{:,.0f}"),
                        ("coût d'exploitation (€)", "cout_moyen", "{:,.0f}"), ("CO2 (t)", "co2_moyen", "{:,.0f}"),
                        ("malades (moyenne)", "malades_moyen", "{:,.1f}"), ("malades (P90)", "malades_p90", "{:,.1f}"),
                        ("trajets dangereux (moy.)", "trajets_dangereux_moyen", "{:.2f}"),
                        ("P(≥ 1 trajet dangereux)", "p_au_moins_un_trajet_dangereux", "{:.0%}")]:
        print(f"{lab:28s}{f.format(d[key]):>16s}{f.format(s[key]):>16s}")
    print(f"VSS = {out['VSS_eur']:,.0f} € par semaine ; navires au plan différent : {', '.join(changed) or 'aucun'}")

    os.makedirs("results", exist_ok=True)
    pd.concat(tables).to_csv(os.path.join("results", f"valeur_stochastique_{tag}{suffix}.csv"), index=False)
    with open(os.path.join("results", f"valeur_stochastique_{tag}{suffix}.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False, default=float)


if __name__ == "__main__":
    main()
