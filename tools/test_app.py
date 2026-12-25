"""Test automatique de l'application (sans navigateur).

    python tools/test_app.py            # tout tester (~1 min)
    python tools/test_app.py --rapide   # sans le comparateur de trajet ni Neo4j

Vérifie, pour chaque scénario présent dans results/ :
  1. les fichiers de résultats ;
  2. la construction de l'application Dash ;
  3. chaque onglet du tableau de bord et ses vues (carte, comparaison, escales imposées,
     comparateur de trajet...), comme si on cliquait dessus ;
  4. la connexion à Neo4j et l'assistant (si Neo4j tourne).
Affiche OK / ÉCHEC pour chaque point et un résumé à la fin.
"""
import argparse
import os
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "dashboard"))
os.chdir(ROOT)

RES = {"ok": 0, "ko": 0, "skip": 0}
FAILS = []


def check(name, fn):
    t = time.time()
    try:
        out = fn()
        RES["ok"] += 1
        extra = f" ({out})" if isinstance(out, str) and out else ""
        print(f"  OK     {name}{extra}  [{time.time() - t:.1f} s]")
        return True
    except Exception as e:  # noqa: BLE001
        RES["ko"] += 1
        FAILS.append((name, traceback.format_exc()))
        print(f"  ÉCHEC  {name} : {type(e).__name__}: {e}")
        return False


def skip(name, why):
    RES["skip"] += 1
    print(f"  --     {name} : {why}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rapide", action="store_true")
    args = ap.parse_args()

    print("1. Fichiers de résultats")
    if not os.path.isdir("results"):
        print("  ÉCHEC  dossier results/ absent : lancez d'abord « python run.py »")
        sys.exit(1)
    import store as store_mod
    import app as app_mod

    holder = {}
    check("chargement des résultats", lambda: (holder.__setitem__("s", store_mod.Store("results")),
                                               f"{len(holder['s'].names)} scénarios : "
                                               + ", ".join(holder["s"].names))[1])
    store = holder.get("s")
    if store is None:
        sys.exit(1)
    for sc in store.names:
        for f in ("resultats.json", "itineraires.csv", "trajets.csv", "geometrie.json"):
            if not os.path.exists(os.path.join("results", sc, f)):
                RES["ko"] += 1
                print(f"  ÉCHEC  {sc}/{f} manquant")

    print("2. Application Dash")
    check("construction de l'application", lambda: app_mod.build_app(store) and "")

    print("3. Onglets (pour chaque scénario)")
    simple = [("Vue d'ensemble", lambda sc: app_mod.overview(store, sc)),
              ("Carte", lambda sc: app_mod.map_tab(store, sc)),
              ("Carte : figure", lambda sc: app_mod.map_figure(store, sc, 42)),
              ("Prix de congestion", lambda sc: app_mod.congestion_tab(store, sc)),
              ("Alertes", lambda sc: app_mod.alerts_tab(store, sc))]
    for sc in store.names:
        for name, fn in simple:
            check(f"{name} · {sc}", lambda fn=fn, sc=sc: fn(sc) and "")
    others = [n for n in store.names if n != store.names[0]]
    if others:
        a, b = store.names[0], others[0]
        check(f"Carte comparée « {b} » contre « {a} »",
              lambda: f"{int((app_mod.compare_plans(store, b, a)[0]['Changement'] != 'identique').sum())} navire(s) changent"
              if app_mod.map_figure(store, b, 42, a) else "")
    check("Scénarios (comparaison)", lambda: app_mod.compare_tab(store) and "")
    check("Front de Pareto", lambda: app_mod.pareto_tab(store) and "")
    check("Sensibilité", lambda: app_mod.sens_tab(store) and "")
    check("Simulateur", lambda: app_mod.sim_tab(store, app_mod.Job() if hasattr(app_mod, "Job") else None) and ""
          if hasattr(app_mod, "Job") else "")
    if store.nav_imposee:
        key = next(iter(store.nav_imposee))
        check("Escales imposées (vue)", lambda: app_mod.imposed_section(store) and "")
        check("Escales imposées (trajet 0)", lambda: app_mod.imposed_figure(store, f"{key}|0") and "")
    else:
        skip("Escales imposées", "lancez « python tools/navigation_imposee.py »")

    print("4. Comparateur de trajet")
    if args.rapide:
        skip("Comparateur", "option --rapide")
    else:
        from fc.comparateur import Comparateur, meteos_disponibles
        met = meteos_disponibles("results")
        if not met:
            skip("Comparateur", "aucune météo calculée par run.py")
        else:
            cmp_ = {}
            check("chargement du comparateur", lambda: cmp_.__setitem__("c", Comparateur("results")) or "")
            m = "mistral" if "mistral" in met else next(iter(met))
            if "c" in cmp_:
                check(f"onglet Comparateur ({m})", lambda: app_mod.trajet_tab(store, cmp_["c"]) and "")
                check(f"S1 Barcelone → Marseille, jour 0, {m}",
                      lambda: app_mod.trajet_body(store, cmp_["c"], "S1", "BCN", "MRS", 0, m,
                                                  dict(conso=1, duree=0.5, confort=1)) and
                      f"{len(cmp_['c'].variantes('S1', 'BCN', 'MRS', 0, m)[0])} variantes")

    print("4 bis. Onglet Graphe Neo4j (sans serveur Neo4j)")
    from dashboard.graphe_tab import graphe_tab, vue
    from fc import graphe as G
    sc0 = store.names[0]
    check("onglet Graphe", lambda: graphe_tab(store, sc0, app_mod.hero, app_mod.section) and "")
    for kind in ("schema", "navire", "plan", "port", "congestion", "complet"):
        check(f"vue {kind} ({sc0})", lambda k=kind: f"{len(vue(G.graphe_scenario(store.dir, sc0), k, scenario=sc0)[0])} éléments")

    print("5. Neo4j et assistant")
    if args.rapide:
        skip("Neo4j", "option --rapide")
    else:
        try:
            from fc.assistant import Assistant, Neo4jRunner  # noqa: F401
            uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
            user = os.environ.get("NEO4J_USER", "neo4j")
            pwd = os.environ.get("NEO4J_PASSWORD", "fleetconductor")
            from neo4j import GraphDatabase
            drv = GraphDatabase.driver(uri, auth=(user, pwd))
            drv.verify_connectivity()
            check("connexion Neo4j", lambda: str(drv.execute_query("MATCH (n) RETURN count(n) AS n").records[0]["n"])
                  + " nœuds")
            drv.close()
            asst = {}
            check("assistant (création)", lambda: asst.__setitem__("a", app_mod.default_assistant_factory()()) or "")

            def ask(q):
                r = asst["a"].ask(q, engine="rules")
                txt = r.get("answer") if isinstance(r, dict) else getattr(r, "answer", str(r))
                if not txt or str(txt).startswith(("Erreur", "Je n'ai pas reconnu")):
                    raise RuntimeError(f"réponse incorrecte : {txt}")
                return str(txt).replace("\n", " ")[:70] + "…"
            if asst.get("a"):
                for q in ("Quels navires peuvent aller à Venise ?", "Quelles sont les règles du port de Barcelone ?"):
                    check(f"question : « {q} »", lambda q=q: ask(q))
        except Exception as e:  # noqa: BLE001
            skip("Neo4j", f"non joignable ({type(e).__name__}) : lancez « docker compose up -d »")

    print(f"\nRésumé : {RES['ok']} OK, {RES['ko']} échec(s), {RES['skip']} non testé(s)")
    for name, tb in FAILS:
        print(f"\n--- {name} ---\n{tb}")
    if RES["ko"] == 0:
        print("Tout fonctionne. Lancez « python dashboard/app.py » puis ouvrez http://127.0.0.1:8050")
    sys.exit(1 if RES["ko"] else 0)


if __name__ == "__main__":
    main()
