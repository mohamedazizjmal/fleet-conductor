"""Front de Pareto coût / CO2 / satisfaction pour un scénario.

    python run_pareto.py --scenario calme --n-co2 4 --n-sat 6   # ~10 min
Sorties : results/pareto_<scénario>/front.csv et front.json (plans de chaque point).
"""
import argparse
import json
import os

import pandas as pd

from fc.config import Config
from fc.data import load_csv
from fc.grid import SeaGrid
from fc.physics import ShipModel
from fc.columns import capacities, build_call_options
from fc.pareto import front
from run import prepare, SCENARIOS, list_bits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="calme")
    ap.add_argument("--n-co2", type=int, default=4, help="nombre de seuils sur le CO2")
    ap.add_argument("--n-sat", type=int, default=6, help="nombre de seuils sur la satisfaction")
    ap.add_argument("--out", default="results")
    a = ap.parse_args()
    cfg = Config()
    cfg.max_cg_iter = 60
    data = load_csv(cfg.data_dir)
    grid = SeaGrid(cfg)
    ships = {s: ShipModel(data.ships.loc[s], data.fuels, cfg) for s in cfg.ship_ids}
    weather, scale = SCENARIOS[a.scenario]
    cap = capacities(data.ports, scale=scale)
    calls = {s: build_call_options(m, data, cfg, cap) for s, m in ships.items()}
    _, _, legs = prepare(cfg, data, grid, ships, weather, a.out)
    print(f"Front de Pareto - scénario {a.scenario} (grille {a.n_co2} x {a.n_sat})")
    pts, info = front(ships, legs, calls, cfg, cap, list_bits(data), n_co2=a.n_co2, n_sat=a.n_sat)
    out = os.path.join(a.out, f"pareto_{a.scenario}")
    os.makedirs(out, exist_ok=True)
    cols = ["id", "origine", "pareto", "cost", "co2", "sat", "sick", "calls", "fuel_t", "ets", "eps_co2", "eps_sat"]
    pd.DataFrame(pts).reindex(columns=cols).to_csv(os.path.join(out, "front.csv"), index=False)
    with open(os.path.join(out, "front.json"), "w", encoding="utf-8") as f:
        json.dump(dict(scenario=a.scenario, info=info, points=pts), f, indent=2, ensure_ascii=False, default=float)
    n_par = sum(p["pareto"] for p in pts)
    print(f"{len(pts)} points distincts, dont {n_par} non dominés ; {info['seconds']:.0f} s, {info['columns']} colonnes")


if __name__ == "__main__":
    main()
