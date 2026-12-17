"""Compare deux scénarios déjà calculés (indicateurs + itinéraires navire par navire).

Exemple :
    python tools/compare_scenarios.py reel_openmeteo_2025-10-06 reel_copernicus_2025-10-06
Sans argument : compare tous les dossiers results/reel_* avec results/calme.
"""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")


def load(name):
    with open(os.path.join(RES, name, "resultats.json"), encoding="utf-8") as f:
        return json.load(f)


def main():
    names = sys.argv[1:]
    if not names:
        names = ["calme"] + sorted(os.path.basename(p) for p in glob.glob(os.path.join(RES, "reel_*")))
    runs = [(n, load(n)) for n in names]

    rows = [("F (objectif, €)", lambda r: f"{r['kpi']['F']:,.0f}"),
            ("Coût (€)", lambda r: f"{r['kpi']['cost']:,.0f}"),
            ("CO2 (t)", lambda r: f"{r['kpi']['co2']:,.0f}"),
            ("Coût EU ETS (€)", lambda r: f"{r['kpi']['ets']:,.0f}"),
            ("Malades attendus", lambda r: f"{r['kpi']['sick']:.0f}"),
            ("Escales", lambda r: f"{r['kpi']['calls']}"),
            ("Gain vs naïf (€)", lambda r: f"{r['reference_naive']['cost'] - r['kpi']['cost']:,.0f}"),
            ("Gain vs naïf (t CO2)", lambda r: f"{r['reference_naive']['co2'] - r['kpi']['co2']:,.0f}")]
    w = max(max(len(n) for n, _ in runs), 12) + 2
    print("Indicateur".ljust(24) + "".join(n.rjust(w) for n, _ in runs))
    for label, fn in rows:
        print(label.ljust(24) + "".join(fn(r).rjust(w) for _, r in runs))

    ref_name, ref = runs[0]
    for name, r in runs[1:]:
        diff = [s for s in ref["itineraires"] if ref["itineraires"][s] != r["itineraires"].get(s)]
        print(f"\nItinéraires différents entre {ref_name} et {name} : {len(diff)} sur {len(ref['itineraires'])}")
        for s in diff:
            print(f"  {s}\n    {ref_name:>28} : {ref['itineraires'][s]}\n    {name:>28} : {r['itineraires'].get(s)}")


if __name__ == "__main__":
    main()
