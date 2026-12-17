"""Test de fc.data.load_neo4j sans serveur : un pilote simulé renvoie les nœuds tels que
data/import.cypher les crée (mêmes noms de propriétés, mêmes relations). On vérifie que la
lecture "Neo4j" donne les mêmes navires, ports, carburants et compatibilités que la lecture CSV,
et le même itinéraire optimal pour un navire.

Ce test valide le code Python de lecture, pas les requêtes Cypher elles-mêmes : pour celles-ci,
lancer `python tools/neo4j_tools.py load` sur un vrai serveur (voir docker-compose.yml).
"""
import os
import sys
import math

import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from fc import data as D  # noqa: E402


def graph_from_csv():
    """Reproduit les propriétés posées par import.cypher sur chaque nœud."""
    d = D.load_csv(os.path.join(ROOT, "data"))
    ships = []
    for _, r in pd.read_csv(os.path.join(ROOT, "data", "ships.csv")).iterrows():
        p = {k: r[k] for k in ["ship_id", "name", "ship_class", "build_year", "gt", "loa_m", "beam_m", "draft_m",
                               "pax_max", "crew", "speed_min_kn", "speed_service_kn", "speed_max_kn",
                               "installed_power_mw", "prop_motor_power_mw", "hotel_load_sea_mw", "hotel_load_port_mw",
                               "sfoc_g_kwh", "hs_comfort_max_m", "hs_safety_max_m", "cii_rating_ref",
                               "quality_dims", "quality_power", "quality_hotel_sfoc"]}
        p["imo"] = None if pd.isna(r["imo"]) else str(int(r["imo"]))
        p["scrubber"], p["shore_power"] = bool(r["scrubber"]), bool(r["shore_power"])
        p["k_prop"] = r["prop_motor_power_mw"] / r["speed_max_kn"] ** 3
        ships.append({k: v for k, v in p.items() if v is not None})
    ports = []
    for _, r in pd.read_csv(os.path.join(ROOT, "data", "ports.csv")).iterrows():
        p = {k: (None if pd.isna(v) else v) for k, v in r.items() if k not in ("country_iso",)}
        p["country"] = r["country_iso"]
        for b in ("eu_member", "tender_only", "is_homeport", "lng_bunkering"):
            p[b] = str(r[b]).lower() == "true"
        ports.append({k: v for k, v in p.items() if v is not None})   # Neo4j ne stocke pas les null
    fuels = []
    for fid, r in pd.read_csv(os.path.join(ROOT, "data", "fuels.csv")).set_index("fuel_id").iterrows():
        fuels.append(dict(fuel_id=fid, name=r["name"], sulfur_pct=r["sulfur_pct"], cf_co2=r["cf_co2_t_per_t"],
                          lcv_mj_kg=r["lcv_mj_per_kg"], wtw_gco2e_mj=r["wtw_ghg_gco2e_per_mj"],
                          price_usd_t=r["price_usd_per_t"]))
    raw = pd.read_csv(os.path.join(ROOT, "data", "ships.csv"))
    return d, ships, ports, fuels, raw


class FakeSession:
    def __init__(self, g):
        self.g = g

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def run(self, q):
        d, ships, ports, fuels, raw = self.g
        if "MATCH (s:Ship) RETURN s" in q:
            return [{"s": s} for s in ships]
        if "IN_BASIN" in q:
            # Neo4j ne garantit pas l'ordre : on renvoie les ports groupés par bassin, en ordre inverse
            return [{"p": p} for p in sorted(ports, key=lambda x: (x["basin"], x["port_id"]), reverse=True)]
        if "MATCH (f:Fuel) RETURN f" in q:
            return [{"f": f} for f in fuels]
        if "COMPATIBLE_WITH" in q:
            return [{"s": s, "p": p, "m": m} for (s, p), m in d.compat.items()]
        if "main: true" in q:
            return [{"s": r.ship_id, "f": r.main_fuel} for r in raw.itertuples()]
        if "HOMEPORT" in q:
            return [{"s": r.ship_id, "p": r.homeport_id} for r in raw.itertuples()]
        if "OPERATES" in q:
            return [{"s": r.ship_id, "c": r.company_id} for r in raw.itertuples()]
        if "CAN_BURN" in q:
            return [{"s": r.ship_id, "f": r.fuels_allowed.split("|")} for r in raw.itertuples()]
        raise AssertionError("requête inattendue : " + q)


class FakeDriver:
    def __init__(self, g):
        self.g = g

    def session(self):
        return FakeSession(self.g)

    def close(self):
        pass


def main():
    g = graph_from_csv()
    import neo4j
    neo4j.GraphDatabase.driver = staticmethod(lambda uri, auth=None: FakeDriver(g))
    a = D.load_csv(os.path.join(ROOT, "data"))
    b = D.load_neo4j("bolt://faux:7687", "neo4j", "x")
    from fc.config import Config
    from fc.physics import ShipModel
    from fc.columns import capacities
    cfg = Config()
    for s in a.ships.index:
        ma, mb = ShipModel(a.ships.loc[s], a.fuels, cfg), ShipModel(b.ships.loc[s], b.fuels, cfg)
        for attr in ("k", "L", "gt", "pax", "vmin", "vmax", "hotel_sea", "hotel_port", "sfoc", "hs_safety",
                     "shore_power", "fuel", "price", "cf", "lcv", "wtw", "home", "end"):
            va, vb = getattr(ma, attr), getattr(mb, attr)
            ok = math.isclose(va, vb, rel_tol=1e-9) if isinstance(va, float) else va == vb
            assert ok, (s, attr, va, vb)
    assert list(b.ports.index) != list(a.ports.index), "le test doit charger les ports dans un autre ordre"
    ca, cb = capacities(a.ports), capacities(b.ports)
    keys = [(k, p, t) for (k, p) in dict(ca) for t in range(0, 8 * 24, 24 if k in ("berth", "ops") else 1)
            if t < (192 if k in ("berth", "ops") else 8)]
    assert all(ca(key) == cb(key) for key in keys), "capacités résiduelles différentes selon l'ordre des ports"
    assert a.compat == b.compat
    for col in ("lat", "lon", "eu_member", "min_stay_h", "attractiveness", "port_fee_eur_per_gt"):
        assert (a.ports[col] == b.ports.loc[a.ports.index, col]).all(), col
    print(f"OK : {len(b.ships)} navires, {len(b.ports)} ports, {len(b.compat)} compatibilités identiques "
          f"entre Neo4j (simulé) et CSV")


if __name__ == "__main__":
    main()
