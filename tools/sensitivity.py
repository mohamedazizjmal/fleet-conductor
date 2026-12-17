"""Analyse de sensibilité : chaque paramètre incertain varie de -20 % et +20 % (un à la fois).

Pour chaque variante on mesure :
  - le nouveau plan optimal (coût, CO2, malades, escales) ;
  - la stabilité : part des escales (navire, port, jour) identiques au plan de référence ;
  - le regret : surcoût du plan de référence, gardé tel quel, par rapport au nouvel optimum
    (calculé avec les paramètres de la variante). Un regret faible = plan robuste.

Exemples :
    python tools/sensitivity.py                      # semaine calme, ±20 %
    python tools/sensitivity.py --delta 0.3          # ±30 %
    python tools/sensitivity.py --weather data/meteo/copernicus_2025-10-06.nc --start 2025-10-06
Résultats : results/sensibilite_<scénario>/sensibilite.csv et .json (lus par le tableau de bord).
"""
import argparse
import copy
import json
import os
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from fc.config import Config                                     # noqa: E402
from fc.data import load_csv                                     # noqa: E402
from fc.grid import SeaGrid                                      # noqa: E402
from fc.physics import ShipModel                                 # noqa: E402
from fc.legs import build_leg_options                            # noqa: E402
from fc.columns import capacities, build_call_options, make_column  # noqa: E402
from fc.cg import column_generation                              # noqa: E402
from fc.extensions import kpis                                   # noqa: E402
from run import prepare, list_bits                               # noqa: E402

# (clé, libellé, ce que la variante modifie, source de l'incertitude)
PARAMS = [
    ("fuel", "Prix des carburants", "data", "prix de marché, volatils"),
    ("ets", "Prix du CO₂ (EU ETS)", "cfg", "marché du carbone"),
    ("hotel", "Charge hôtelière des navires", "data", "estimée (non publiée)"),
    ("sfoc", "Consommation spécifique (SFOC)", "data", "estimée (non publiée)"),
    ("beta", "Effet des vagues sur la puissance (β)", "cfg", "calibré sur la littérature"),
    ("h0", "Seuil de houle sans inconfort (h₀)", "cfg", "hypothèse de modélisation"),
    ("w_sat", "Valeur d'un point de satisfaction", "cfg", "choix du décideur"),
    ("w_sick", "Coût d'un passager malade", "cfg", "choix du décideur"),
    ("occup", "Occupation des ports (autres compagnies)", "cap", "trafic de fond synthétique"),
]


def apply(key, f, cfg, data):
    """Retourne (cfg, data, facteur d'occupation) modifiés par le facteur f."""
    cfg, data = copy.deepcopy(cfg), copy.copy(data)
    scale = 1.0
    if key == "fuel":
        data.fuels = data.fuels.copy()
        data.fuels["price_usd_per_t"] = data.fuels["price_usd_per_t"] * f
    elif key == "ets":
        cfg.ets_price *= f
    elif key == "hotel":
        data.ships = data.ships.copy()
        for c in ("hotel_load_sea_mw", "hotel_load_port_mw"):
            data.ships[c] = data.ships[c] * f
    elif key == "sfoc":
        data.ships = data.ships.copy()
        data.ships["sfoc_g_kwh"] = data.ships["sfoc_g_kwh"] * f
    elif key == "beta":
        cfg.beta_ref *= f
    elif key == "h0":
        cfg.h0_ref *= f
    elif key == "w_sat":
        cfg.w_sat *= f
    elif key == "w_sick":
        cfg.w_sick *= f
    elif key == "occup":
        scale = f
    return cfg, data, scale


def build(cfg, data, routes, waves, scale, background):
    ships = {s: ShipModel(data.ships.loc[s], data.fuels, cfg) for s in cfg.ship_ids}
    legs, _ = build_leg_options(ships, data, routes, waves, cfg)
    cap = capacities(data.ports, background=background, scale=scale)
    calls = {s: build_call_options(m, data, cfg, cap) for s, m in ships.items()}
    return ships, legs, calls, cap


def reprice(plan, ships, legs, calls, cfg, cap):
    """Le plan de référence, gardé tel quel, réévalué avec les paramètres de la variante."""
    cols = []
    for s, col in plan.items():
        new_legs = []
        for l in col.legs:
            opts = legs[s].get((l.i, l.d0, l.h0), [])
            m = [o for o in opts if (o.j, o.d1, o.h1) == (l.j, l.d1, l.h1)]
            if not m:
                return None, "trajet devenu impossible"
            new_legs.append(m[0])
        new_calls = []
        for c in col.calls:
            opts = [o for v in calls[s].values() for o in v
                    if (o.port, o.day, o.arr, o.dep, o.mode, o.ops) == (c.port, c.day, c.arr, c.dep, c.mode, c.ops)]
            if not opts:
                return None, "escale devenue impossible"
            new_calls.append(opts[0])
        cols.append(make_column(ships[s], new_legs, new_calls, cfg))
    use = {}
    for c in cols:
        for k, v in c.res.items():
            use[k] = use.get(k, 0.0) + v
    over = {k[1] if isinstance(k, tuple) and len(k) > 1 else k for k, v in use.items() if v > cap(k) + 1e-9}
    if over:
        return None, "capacités dépassées à " + ", ".join(sorted(map(str, over))[:6])
    return kpis(cols, cfg), ""


def call_set(plan):
    return {(s, c.port, c.day) for s, col in plan.items() for c in col.calls}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="calme", help="météo synthétique : calme, mistral, meltem")
    ap.add_argument("--weather", default=None, help="fichier météo réelle (.nc ou .npz), à la place de --scenario")
    ap.add_argument("--start", default=None)
    ap.add_argument("--delta", type=float, default=0.2, help="variation relative (0.2 = ±20 %)")
    ap.add_argument("--only", nargs="*", default=None, help="limiter à certains paramètres (clés : "
                    + ", ".join(p[0] for p in PARAMS) + ")")
    ap.add_argument("--no-background", action="store_true")
    ap.add_argument("--out-suffix", default="")
    args = ap.parse_args()

    cfg0 = Config()
    data0 = load_csv(cfg0.data_dir)
    grid = SeaGrid(cfg0)
    ships0 = {s: ShipModel(data0.ships.loc[s], data0.fuels, cfg0) for s in cfg0.ship_ids}
    weather = args.weather or args.scenario
    tag = os.path.splitext(os.path.basename(weather))[0]
    out_dir = os.path.join("results", f"sensibilite_{tag}" + (f"_{args.out_suffix}" if args.out_suffix else ""))
    os.makedirs(out_dir, exist_ok=True)
    print(f"Préparation des routes ({weather})…", flush=True)
    waves, routes, _ = prepare(cfg0, data0, grid, ships0, weather, "results", args.start)
    bg = not args.no_background
    quiet = lambda *a, **k: None  # noqa: E731
    bits = list_bits(data0)

    t0 = time.time()
    ships, legs, calls, cap = build(cfg0, data0, routes, waves, 1.0, bg)
    base = column_generation(ships, legs, calls, cfg0, cap, bits, log=quiet)
    kb = kpis(list(base.chosen.values()), cfg0)
    ref_calls = call_set(base.chosen)
    print(f"Référence : F = {kb['F']:,.0f} €, coût {kb['cost']:,.0f} €, CO2 {kb['co2']:,.0f} t, "
          f"malades {kb['sick']:.0f} ({time.time() - t0:.0f} s)\n", flush=True)

    rows = []
    params = [p for p in PARAMS if not args.only or p[0] in args.only]
    for key, label, _, source in params:
        for f in (1 - args.delta, 1 + args.delta):
            t1 = time.time()
            cfg, data, scale = apply(key, f, cfg0, data0)
            ships, legs, calls, cap = build(cfg, data, routes, waves, scale, bg)
            res = column_generation(ships, legs, calls, cfg, cap, bits, log=quiet)
            k = kpis(list(res.chosen.values()), cfg)
            kref, why = reprice(base.chosen, ships, legs, calls, cfg, cap)
            same = len(ref_calls & call_set(res.chosen)) / max(len(ref_calls), 1)
            changed = sum(1 for s in res.chosen
                          if {(c.port, c.day) for c in res.chosen[s].calls}
                          != {(c.port, c.day) for c in base.chosen[s].calls})
            regret = (kref["F"] - k["F"]) if kref else None
            rows.append(dict(
                parametre=key, libelle=label, source=source, variation=f"{(f - 1) * 100:+.0f} %",
                F=round(k["F"]), cout=round(k["cost"]), co2=round(k["co2"], 1), malades=round(k["sick"], 1),
                escales=k["calls"], ecart_cout_pct=round(100 * (k["cost"] - kb["cost"]) / kb["cost"], 2),
                ecart_co2_pct=round(100 * (k["co2"] - kb["co2"]) / kb["co2"], 2),
                escales_identiques_pct=round(100 * same, 1), navires_modifies=changed,
                regret_eur=None if regret is None else round(max(regret, 0.0)),
                regret_pct=None if regret is None else round(100 * max(regret, 0.0) / k["cost"], 3),
                plan_ref_infaisable=why, ecart_borne=res.gap, secondes=round(time.time() - t1, 1)))
            r = rows[-1]
            reg = f"regret {r['regret_eur']:,} €" if regret is not None else f"plan de référence infaisable ({why})"
            print(f"  {label:42s} {r['variation']:>6s} : coût {r['ecart_cout_pct']:+6.2f} %, "
                  f"CO2 {r['ecart_co2_pct']:+6.2f} %, escales identiques {r['escales_identiques_pct']:5.1f} %, "
                  f"{changed} navire(s) modifié(s), {reg}  ({r['secondes']:.0f} s)", flush=True)

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(out_dir, "sensibilite.csv"), index=False, encoding="utf-8")
    with open(os.path.join(out_dir, "sensibilite.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(meteo=weather, delta=args.delta,
                       reference=dict(F=kb["F"], cost=kb["cost"], co2=kb["co2"], sick=kb["sick"], calls=kb["calls"]),
                       variantes=rows), fh, indent=2, ensure_ascii=False, default=float)

    ok = df.dropna(subset=["regret_eur"])
    print(f"\nRésultats écrits dans {out_dir}")
    if len(ok):
        worst = ok.loc[ok.regret_eur.idxmax()]
        print(f"Plus grand regret : {worst.libelle} {worst.variation} -> {worst.regret_eur:,.0f} € "
              f"({worst.regret_pct:.2f} % du coût de la flotte)")
    print(f"Escales identiques en moyenne : {df.escales_identiques_pct.mean():.1f} %")


if __name__ == "__main__":
    main()
