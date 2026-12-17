"""Test d'exactitude du sous-problème : la programmation dynamique avec dominance
doit trouver le même coût réduit minimal qu'une énumération exhaustive, pour des
duaux tirés au hasard (petite instance : 4 jours, 1 à 2 escales)."""
import math
import random
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fc.config import Config
from fc.data import load_csv
from fc.grid import SeaGrid
from fc.weather import scenario
from fc.physics import ShipModel
from fc.legs import build_routes, build_leg_options
from fc.columns import capacities, build_call_options, price


def brute_force(m, legs, calls, cfg, duals, sigma, delta):
    H, best = cfg.horizon_days, math.inf

    def call_rc(c):
        return c.J - delta * c.cb - sum(duals.get(k, 0.0) * v for k, v in c.res)

    def dfs(p, d, h, n, visited, acc):
        nonlocal best
        for l in legs.get((p, d, h), ()):
            a1 = acc + l.J - delta * l.cb
            if l.d1 == H:
                if l.j == m.end and n >= cfg.min_calls:
                    best = min(best, a1 - sigma)
                continue
            if l.j in (m.home, m.end) or l.j in visited or n >= cfg.max_calls:
                continue
            for c in calls.get((l.j, l.d1, l.h1), ()):
                dfs(l.j, l.d1, c.dep, n + 1, visited | {l.j}, a1 + call_rc(c))

    for h in cfg.dep_hours:
        dfs(m.home, 0, h, 0, frozenset(), 0.0)
    return best


def main():
    root = os.path.join(os.path.dirname(__file__), "..")
    cfg = Config(data_dir=os.path.join(root, "data"), horizon_days=4, min_calls=1, max_calls=2,
                 ship_ids=["S1", "S6"], end_port_override={})
    data = load_csv(cfg.data_dir)
    grid = SeaGrid(cfg)
    waves = scenario("mistral")
    ships = {s: ShipModel(data.ships.loc[s], data.fuels, cfg) for s in cfg.ship_ids}
    routes, _ = build_routes(grid, data, waves, cfg, 24 * cfg.horizon_days)
    legs, _ = build_leg_options(ships, data, routes, waves, cfg)
    cap = capacities(data.ports)
    port_bit = {p: 1 << i for i, p in enumerate(data.ports.index)}
    rng = random.Random(0)
    n_ok = 0
    for s, m in ships.items():
        calls = build_call_options(m, data, cfg, cap)
        keys = sorted({k for opts in calls.values() for c in opts for k, _ in c.res})
        for trial in range(15):
            duals = {k: -rng.uniform(0, 3000) for k in rng.sample(keys, min(40, len(keys)))}
            sigma, delta = rng.uniform(-1e5, 1e5), rng.uniform(0, 1e-3)
            r = price(m, legs[s], calls, cfg, port_bit, duals=duals, sigma=sigma, delta=delta, k=1)
            dp = r[0][0] if r else math.inf
            bf = brute_force(m, legs[s], calls, cfg, duals, sigma, delta)
            assert abs(dp - bf) < 1e-6 * max(1, abs(bf)), (s, trial, dp, bf)
            n_ok += 1
    print(f"OK : {n_ok} tirages, programmation dynamique = énumération exhaustive")


if __name__ == "__main__":
    main()
