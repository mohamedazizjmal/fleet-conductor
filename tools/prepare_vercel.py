"""Prépare un dossier deploy_vercel/ prêt à mettre en ligne sur Vercel.

    python tools/prepare_vercel.py
    cd deploy_vercel
    vercel deploy --prod

Le dossier contient :
  - le code (fc/, dashboard/, run.py) et les données (data/*.csv, sans la météo brute) ;
  - les résultats de results/ (scénarios, Pareto, sensibilité...) sans les gros caches ;
  - les caches de routes compressés (.pkl.gz) des météos synthétiques (calme, mistral), pour le
    comparateur de trajet et le simulateur ;
  - app.py : point d'entrée que Vercel détecte (variable Flask « app ») ;
  - requirements.txt allégé (le paquet Python de Vercel est limité à 500 Mo) ;
  - vercel.json : durée maximale d'une requête (300 s, pour le simulateur).
Vérifie la taille finale et signale tout fichier .env ou clé API trouvé.
"""
import glob
import gzip
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "deploy_vercel")

REQUIREMENTS = """numpy
scipy
pandas
ortools
plotly
dash
dash-cytoscape
global-land-mask
neo4j
requests
"""

APP = '''"""Point d'entrée Vercel : Vercel charge la variable Flask « app » de ce fichier."""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)                       # les chemins du projet (data/, results/) sont relatifs à la racine
sys.path.insert(0, ROOT)
os.environ.setdefault("VERCEL", "1")

from dashboard.store import Store    # noqa: E402
from dashboard.app import build_app  # noqa: E402

store = Store(os.path.join(ROOT, "results"))
dash_app = build_app(store)
app = dash_app.server


@app.after_request
def cache_cdn(resp):
    """Les fichiers JavaScript/CSS de Dash (adresses avec empreinte de version) sont gardés par le CDN de Vercel :
    après le premier visiteur, ils ne réveillent plus la fonction Python et arrivent beaucoup plus vite."""
    from flask import request
    if resp.status_code == 200 and request.method == "GET":
        if request.path.startswith("/_dash-component-suites/"):
            resp.headers["Vercel-CDN-Cache-Control"] = "public, max-age=31536000, immutable"
        elif request.path.startswith("/assets/"):
            resp.headers["Vercel-CDN-Cache-Control"] = "public, max-age=3600"
    return resp
'''

VERCEL_JSON = """{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "regions": ["cdg1"],
  "functions": {
    "app.py": {
      "maxDuration": 300,
      "excludeFiles": "{docs/**,tests/**,tools/**,.github/**,data/meteo/**,**/__pycache__/**}"
    }
  }
}
"""


GITIGNORE = """__pycache__/
*.pyc
.env
*.env
*.pkl
data/meteo/
results/journal*.txt
.vercel/
.env.local
Neo4j-*.txt
"""

# Tâche planifiée GitHub : chaque nuit, plan de la semaine qui commence, puis enregistrement dans le
# dépôt ; Vercel, relié au dépôt, redéploie automatiquement le site avec ce nouveau plan.
WORKFLOW = """name: Plan du jour

on:
  schedule:
    - cron: "30 0 * * *"        # 00:30 UTC = 01:30 en Tunisie, chaque jour
  workflow_dispatch: {}          # bouton « Run workflow » pour le lancer à la main

permissions:
  contents: write

concurrency: plan-du-jour

jobs:
  plan:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    env:
      # base Neo4j Aura de l'assistant IA (secrets du dépôt : Settings > Secrets and variables > Actions)
      NEO4J_URI: ${{ secrets.NEO4J_URI }}
      NEO4J_USER: ${{ secrets.NEO4J_USER }}
      NEO4J_PASSWORD: ${{ secrets.NEO4J_PASSWORD }}
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
      - name: Bibliothèques
        run: pip install -r requirements.txt
      - name: Prévision de vagues et plan optimal de la semaine
        run: python tools/scenario_du_jour.py --date "$(TZ=Africa/Tunis date +%F)"
      - name: Enregistrer le plan (Vercel redéploie le site)
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add -A results
          if git diff --cached --quiet; then
            echo "Rien de nouveau."
          else
            git commit -m "Plan du jour $(TZ=Africa/Tunis date +%F)"
            git push
          fi
      # réécrit les plans (dont celui du jour) dans Neo4j Aura : l'assistant IA les connaît, et l'activité
      # quotidienne évite la mise en pause automatique de l'instance gratuite (3 jours sans activité)
      - name: Plans dans Neo4j Aura (assistant IA)
        if: ${{ env.NEO4J_URI != '' }}
        continue-on-error: true
        run: python tools/neo4j_tools.py writeback
"""


def du(path):
    return sum(os.path.getsize(os.path.join(r, f)) for r, ds, fs in os.walk(path)
               if "/.git" not in r.replace("\\", "/") for f in fs)


def main():
    # on vide le dossier mais on garde .git : le dossier reste relié à son dépôt GitHub
    os.makedirs(OUT, exist_ok=True)
    for name in os.listdir(OUT):
        if name == ".git":
            continue
        p = os.path.join(OUT, name)
        shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    ign = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pkl", "*.gz", "*.log")
    for d in ("fc", "dashboard"):
        shutil.copytree(os.path.join(ROOT, d), os.path.join(OUT, d), ignore=ign)
    shutil.copy(os.path.join(ROOT, "run.py"), OUT)
    os.makedirs(os.path.join(OUT, "tools"))
    for t in ("scenario_du_jour.py", "download_openmeteo.py", "neo4j_tools.py"):
        shutil.copy(os.path.join(ROOT, "tools", t), os.path.join(OUT, "tools"))
    os.makedirs(os.path.join(OUT, "data"))
    for f in glob.glob(os.path.join(ROOT, "data", "*")):
        if os.path.isfile(f):
            shutil.copy(f, os.path.join(OUT, "data"))
    shutil.copytree(os.path.join(ROOT, "results"), os.path.join(OUT, "results"),
                    ignore=shutil.ignore_patterns("*.pkl", "*.gz", "journal*.txt", "*.tmp"))

    caches = []
    for meteo in ("calme", "mistral"):
        src = os.path.join(ROOT, "results", f"cache_{meteo}_v2.pkl")
        if not os.path.exists(src):
            print(f"  ATTENTION : {src} absent. Lancez d'abord « python run.py » : sans lui, le comparateur "
                  f"et le simulateur ne marcheront pas en ligne pour la météo « {meteo} ».")
            continue
        dst = os.path.join(OUT, "results", f"cache_{meteo}_v2.pkl.gz")
        # mtime=0 et sans nom de fichier : le même cache donne exactement le même .gz, donc Git ne le
        # voit pas comme modifié à chaque régénération (sinon +38 Mo dans le dépôt à chaque fois)
        with open(src, "rb") as a, open(dst, "wb") as raw, \
                gzip.GzipFile(filename="", mode="wb", compresslevel=6, fileobj=raw, mtime=0) as b:
            shutil.copyfileobj(a, b)
        caches.append(dst)

    open(os.path.join(OUT, "requirements.txt"), "w").write(REQUIREMENTS)
    open(os.path.join(OUT, "app.py"), "w", encoding="utf-8").write(APP)
    open(os.path.join(OUT, "vercel.json"), "w").write(VERCEL_JSON)
    open(os.path.join(OUT, ".python-version"), "w").write("3.12\n")
    open(os.path.join(OUT, ".vercelignore"), "w").write("__pycache__/\n*.pyc\n.env\n*.env\n.env.local\nNeo4j-*.txt\n*.pkl\ndata/meteo/\n")
    open(os.path.join(OUT, ".gitignore"), "w").write(GITIGNORE)
    os.makedirs(os.path.join(OUT, ".github", "workflows"))
    open(os.path.join(OUT, ".github", "workflows", "plan-du-jour.yml"), "w", encoding="utf-8").write(WORKFLOW)

    # contrôles : secrets et taille
    leaks = []
    for r, dirs, fs in os.walk(OUT):
        dirs[:] = [d for d in dirs if d != ".git"]
        for f in fs:
            p = os.path.join(r, f)
            if f.endswith(".env") or f == ".env":
                leaks.append(p)
            elif f.endswith((".py", ".json", ".csv", ".txt", ".md")):
                if re.search(r"gsk_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}", open(p, encoding="utf-8", errors="ignore").read()):
                    leaks.append(p)
    size = du(OUT) / 1e6
    print(f"Dossier prêt : {OUT}")
    print(f"  taille du projet : {size:.0f} Mo (+ environ 420 Mo de bibliothèques installées par Vercel ; limite 500 Mo)")
    print(f"  caches compressés : {', '.join(os.path.basename(c) for c in caches) or 'aucun'}")
    if leaks:
        print("  ATTENTION, secrets possibles, à retirer avant de déployer :", *leaks, sep="\n    ")
        sys.exit(1)
    if size + 420 > 495:
        print("  ATTENTION : vous approchez de la limite de 500 Mo.")
    print("\nÉtape suivante : envoyer le dossier sur GitHub (git add . / git commit / git push) ;"
          "\nVercel, relié au dépôt, redéploie tout seul. Sans GitHub : cd deploy_vercel puis vercel deploy --prod")


if __name__ == "__main__":
    main()
