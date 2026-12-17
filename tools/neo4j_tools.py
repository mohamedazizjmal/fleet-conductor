"""Outils Neo4j pour Fleet Conductor.

    python tools/neo4j_tools.py load       # exécute data/import.cypher (crée le graphe)
    python tools/neo4j_tools.py writeback  # efface les anciens plans puis réécrit ceux de results/*/writeback.cypher
    python tools/neo4j_tools.py check      # compte les nœuds et relations

Connexion par défaut : bolt://localhost:7687, neo4j / fleetconductor (voir docker-compose.yml).
Avec Neo4j Desktop au lieu de Docker, copiez d'abord les CSV de data/ dans le dossier "import" de la base.
"""
import argparse
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def statements(path):
    """Découpe un script Cypher en requêtes : retire les commentaires //, coupe sur les ';' de fin de ligne."""
    text = open(path, encoding="utf-8").read()
    lines = [l for l in text.splitlines() if not l.strip().startswith("//")]
    parts = re.split(r";\s*\n", "\n".join(lines) + "\n")
    return [p.strip().rstrip(";") for p in parts if p.strip()]


def run(drv, stmts, label):
    with drv.session() as s:
        for k, q in enumerate(stmts, 1):
            s.run(q).consume()
    print(f"{label} : {len(stmts)} requêtes exécutées")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["load", "writeback", "check"])
    ap.add_argument("--uri", default="bolt://localhost:7687")
    ap.add_argument("--user", default="neo4j")
    ap.add_argument("--password", default="fleetconductor")
    ap.add_argument("--results", default=os.path.join(ROOT, "results"))
    a = ap.parse_args()
    from neo4j import GraphDatabase
    drv = GraphDatabase.driver(a.uri, auth=(a.user, a.password))
    drv.verify_connectivity()
    if a.action == "load":
        run(drv, statements(os.path.join(ROOT, "data", "import.cypher")), "import.cypher")
    elif a.action == "writeback":
        # on efface les plans d'une réécriture précédente, pour ne pas mélanger les escales de deux calculs
        with drv.session() as s:
            n = s.run("MATCH (n) WHERE n:Scenario OR n:Itinerary OR n:Slot OR n:Leg DETACH DELETE n "
                      "RETURN count(n) AS n").single()["n"]
        print(f"anciens résultats effacés : {n} nœuds")
        for f in sorted(glob.glob(os.path.join(a.results, "*", "writeback.cypher"))):
            run(drv, statements(f), os.path.relpath(f, ROOT))
    with drv.session() as s:
        nodes = s.run("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c ORDER BY l").data()
        rels = s.run("MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS c ORDER BY t").data()
    print("Nœuds :", ", ".join(f"{r['l']} {r['c']}" for r in nodes))
    print("Relations :", ", ".join(f"{r['t']} {r['c']}" for r in rels))
    drv.close()


if __name__ == "__main__":
    main()
