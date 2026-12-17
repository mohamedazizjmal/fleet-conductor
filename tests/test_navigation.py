"""Tests de la navigation v2.

1. Profil de vitesse : la solution analytique (lagrangien + remplissage des bornes) tient l'horaire
   et atteint le même optimum que le solveur numérique SLSQP de scipy, sur des trajets tirés au hasard.
2. Routage météo dynamique : la route calculée relie bien les deux ports, et sous mistral elle
   rencontre moins de houle que la route la plus courte au départ du golfe du Lion.
"""
import os
import sys

import numpy as np
from scipy.optimize import minimize

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fc.legs import speed_profile  # noqa: E402


def test_speed_profile(n_draws=40, seed=1):
    rng = np.random.default_rng(seed)
    worst = 0.0
    for _ in range(n_draws):
        n = rng.integers(5, 25)
        d = rng.uniform(2, 10, n)
        a = rng.uniform(1.0, 3.0, n) * np.where(rng.random(n) < 0.3, 2.5, 1.0)
        vmin, vmax = 8.0, 22.0
        T = d.sum() / rng.uniform(10.0, 20.0)
        v = speed_profile(a, d, T, vmin, vmax)
        assert v is not None
        assert abs((d / v).sum() - T) < 1e-6 * T or (d / vmin).sum() < T
        assert v.min() >= vmin - 1e-9 and v.max() <= vmax + 1e-9
        f = lambda x: float((a * d * x ** 2).sum())  # noqa: E731
        cons = {"type": "eq", "fun": lambda x: (d / x).sum() - T}
        x0 = np.full(n, max(d.sum() / T, vmin))
        num = minimize(f, x0, constraints=[cons], bounds=[(vmin, vmax)] * n, method="SLSQP",
                       options=dict(ftol=1e-12, maxiter=500))
        assert f(v) <= f(x0) + 1e-9                       # jamais pire que la vitesse constante
        worst = max(worst, (f(v) - num.fun) / num.fun)
    assert worst < 1e-4, worst
    return worst


def test_dynamic_route():
    from fc.config import Config
    from fc.data import load_csv
    from fc.grid import SeaGrid
    from fc.weather import scenario
    cfg = Config()
    data = load_csv(cfg.data_dir)
    grid = SeaGrid(cfg)
    w = scenario("mistral")
    pc = {p: grid.snap(r["lat"], r["lon"]) for p, r in data.ports.iterrows()}
    t0 = 19  # départ jour 0 à 19 h, en plein coup de mistral
    dyn = grid.dynamic_routes(pc, [("MRS", "PMI")], w, [t0], 17.0, hs_block=5.0)
    path = dyn[("MRS", "PMI", t0)]
    assert path[0] == pc["MRS"] and path[-1] == pc["PMI"]
    short = grid.routes({"MRS": pc["MRS"], "PMI": pc["PMI"]})[("MRS", "PMI")][0]

    def exposure(p):
        R = grid.describe(p)
        tm = t0 + np.cumsum(R["dist"]) / 17.0
        return float((w.hs(R["lat"], R["lon"], tm) ** 2 * R["dist"]).sum()), R["length_nm"]
    e_dyn, l_dyn = exposure(path)
    e_short, l_short = exposure(short)
    assert e_dyn < e_short
    return e_short, e_dyn, l_short, l_dyn


if __name__ == "__main__":
    w = test_speed_profile()
    print(f"OK : 40 tirages, profil analytique = SLSQP (écart relatif max {w:.1e})")
    es, ed, ls, ld = test_dynamic_route()
    print(f"OK : Marseille -> Palma sous mistral, exposition à la houle {es:,.0f} -> {ed:,.0f} "
          f"(route {ls:.0f} -> {ld:.0f} nm)")
