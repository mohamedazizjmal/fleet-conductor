"""Vérifie l'assistant sur votre Neo4j : pose les questions d'exemple et affiche les réponses.

    python tools/assistant_check.py                      # moteur à règles
    python tools/assistant_check.py --llm                # avec le LLM configuré (GROQ_API_KEY ou LLM_BASE_URL)
    python tools/assistant_check.py "Ma question ?"      # une question précise
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fc.assistant import Assistant, Neo4jRunner, EXAMPLE_QUESTIONS  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("questions", nargs="*")
ap.add_argument("--neo4j", nargs=3, default=["bolt://localhost:7687", "neo4j", "fleetconductor"])
ap.add_argument("--llm", action="store_true")
a = ap.parse_args()
asst = Assistant(Neo4jRunner(*a.neo4j))
print(f"Neo4j connecté · LLM : {asst.llm.label if asst.llm.available else 'non configuré'}\n")
ok = 0
for q in a.questions or EXAMPLE_QUESTIONS:
    r = asst.ask(q, engine="llm" if a.llm else "rules")
    good = bool(r["rows"]) and not r["answer"].startswith("Erreur")
    ok += good
    print(f"{'OK ' if good else '?? '} {q}\n    [{r['engine']}] {r['answer']}\n" + (f"    note : {r['note']}\n" if r["note"] else ""))
print(f"{ok} question(s) sur {len(a.questions or EXAMPLE_QUESTIONS)} ont obtenu des résultats.")
