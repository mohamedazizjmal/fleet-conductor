"""Compare les plans optimisés aux itinéraires réellement programmés la semaine du 6 octobre 2025.

    python tools/compare_reality.py                                   # scénario météo réelle s'il existe, sinon calme
    python tools/compare_reality.py reel_copernicus_2025-10-06

Les itinéraires réels (horaires d'origine publiés par les compagnies, relevés sur gangwaze.com,
icruise.com et cruisecheap.com) sont dans data/itineraires_reels_2025-10-06.csv, source par ligne.
Les jours ne peuvent pas coïncider exactement : dans la réalité, chaque navire est déjà en milieu de boucle
le lundi 6 octobre, alors que le modèle part du port d'attache le jour 0. On compare donc surtout les PORTS.
Résultats : results/comparaison_reel.csv et .json (lus par le tableau de bord).
"""
import glob
import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    res = os.path.join(ROOT, "results")
    if len(sys.argv) > 1:
        sc = sys.argv[1]
    else:
        reel = sorted(os.path.basename(p) for p in glob.glob(os.path.join(res, "reel_*_2025-10-06")))
        sc = reel[0] if reel else "calme"
    real = pd.read_csv(os.path.join(ROOT, "data", "itineraires_reels_2025-10-06.csv"), dtype={"port_id": str})
    plan = pd.read_csv(os.path.join(res, sc, "itineraires.csv"))
    ships = pd.read_csv(os.path.join(ROOT, "data", "ships.csv")).set_index("ship_id")
    ports = pd.read_csv(os.path.join(ROOT, "data", "ports.csv")).set_index("port_id")
    pn = ports["name"].to_dict()
    base_ids = set(ports.index[ports.get("jeu", pd.Series("base", index=ports.index)).fillna("base") == "base"])
    reel_mode = sc.startswith("semaine_reelle")
    if reel_mode:
        sys.path.insert(0, ROOT)
        from run import SEMAINE_REELLE
        start, end = SEMAINE_REELLE["depart"], SEMAINE_REELLE["arrivee"]
        model_ids = set(ports.index)
    else:
        start = end = ships["homeport_id"].to_dict()
        model_ids = base_ids

    rows = []
    for s in ships.index:
        r = real[real.ship_id == s]
        p = plan[plan.ship == s].sort_values("jour")
        in_med = not (r.statut == "hors Méditerranée").all()
        calls_r = r[r.statut.str.startswith("escale")]
        if reel_mode:   # l'escale du jour 0 est imposée au modèle (port de départ) : on ne la compte pas
            calls_r = calls_r[calls_r.jour.astype(int) > 0]
        real_known = calls_r[calls_r.port_id.isin(model_ids)]
        real_ids = set(real_known.port_id)
        hors = list(calls_r[~calls_r.port_id.isin(model_ids)].escale)
        calls_r = calls_r.copy()
        if s not in start or (len(p) == 0 and reel_mode):
            in_med = False
        plan_ids = set(p.port)          # escales choisies par le modèle (départ et arrivée imposés exclus)
        plan_days = {(x.port, int(x.jour)) for x in p.itertuples()}
        same_day = sum((x.port_id, int(x.jour)) in plan_days for x in real_known.itertuples())
        common = real_ids & plan_ids
        union = real_ids | plan_ids
        rows.append(dict(
            navire=ships.loc[s, "name"], ship_id=s, en_mediterranee=in_med,
            escales_reelles=" → ".join(f"J{int(x.jour)} {x.escale}" for x in r.itertuples()),
            plan_modele=(f"J0 {pn.get(start.get(s), '?')} → " + " → ".join(f"J{int(x.jour)} {pn[x.port]}" for x in p.itertuples())
                         + f" → J7 {pn.get(end.get(s), '?')}"),
            meme_jour=same_day,
            escales_reelles_n=len(calls_r), escales_dans_modele=len(real_ids),
            escales_hors_modele=", ".join(hors),
            ports_communs=", ".join(pn[c] for c in sorted(common)),
            jaccard=round(len(common) / len(union), 2) if in_med and union else None,
            rappel=round(len(common) / len(real_ids), 2) if in_med and real_ids else None))
    df = pd.DataFrame(rows)
    med = df[df.en_mediterranee]
    tot_r = int(med.escales_reelles_n.sum())
    in_model = int(med.escales_dans_modele.sum())
    summary = dict(
        scenario=sc, navires_en_med=int(len(med)), navires_hors_med=list(df[~df.en_mediterranee].navire),
        escales_reelles=tot_r, escales_couvertes_par_le_modele=in_model,
        couverture=round(in_model / tot_r, 2) if tot_r else None,
        jaccard_moyen=round(float(med.jaccard.mean()), 2), rappel_moyen=round(float(med.rappel.mean()), 2),
        escales_au_bon_jour=int(med.meme_jour.sum()), nb_ports_modele=len(model_ids))
    df.to_csv(os.path.join(res, f"comparaison_reel_{sc}.csv"), index=False, encoding="utf-8")
    json.dump(dict(resume=summary, navires=rows), open(os.path.join(res, f"comparaison_reel_{sc}.json"), "w", encoding="utf-8"),
              indent=2, ensure_ascii=False, default=lambda x: None if x != x else x)

    print(f"Plan comparé : {sc}\n")
    for x in rows:
        print(f"{x['navire']}")
        print(f"  réel   : {x['escales_reelles']}")
        if x["en_mediterranee"]:
            print(f"  modèle : {x['plan_modele']}")
            print(f"  ports communs : {x['ports_communs'] or 'aucun'}  (Jaccard {x['jaccard']}, rappel {x['rappel']})")
        else:
            print("  -> pas en Méditerranée cette semaine-là")
    print(f"\n{summary['navires_en_med']} navires sur 8 étaient en Méditerranée ; hors Méditerranée : "
          f"{', '.join(summary['navires_hors_med'])}.")
    print(f"Escales réelles couvertes par nos {len(model_ids)} ports : {in_model}/{tot_r} ({100 * summary['couverture']:.0f} %).")
    print(f"Ports en commun avec le plan (navires en Méditerranée) : Jaccard moyen {summary['jaccard_moyen']}, "
          f"rappel moyen {summary['rappel_moyen']}.")
    print(f"Escales réelles retrouvées au bon jour : {summary['escales_au_bon_jour']} sur {in_model}.")


if __name__ == "__main__":
    main()
