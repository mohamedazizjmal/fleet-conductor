# Fleet Conductor : prototype d'optimisation et tableau de bord (v0.6)

Prototype de bout en bout de la formulation « Fleet Conductor » (génération de colonnes) :
grille de mer, météo, modèle physique, sous-problèmes par navire, problème maître,
price-and-branch, extensions (vue navire, premier arrivé, replanification).

## Données réelles

Météo Copernicus Marine ou Open-Meteo, et Neo4j : voir **GUIDE_DONNEES_REELLES.md**.

## Lancer

```bash
pip install -r requirements.txt
python tests/test_pricing.py      # exactitude du sous-problème (~10 s)
python tests/test_real_weather.py # lecture des fichiers Copernicus / Open-Meteo (~5 s)
python tests/test_neo4j_mapping.py # lecture du graphe Neo4j (pilote simulé)
python run.py                     # calme + mistral + haute saison + fermeture d'un port (~3 min la 1re fois)
python run.py --scenarios meltem  # autre météo
python run.py --no-background     # sans trafic des autres compagnies
python run_pareto.py --scenario calme --n-co2 4 --n-sat 6   # front de Pareto (~9 min)
```

## Tableau de bord

```bash
python run.py                    # produit results/ (à faire une fois)
python dashboard/app.py          # puis ouvrir http://127.0.0.1:8050
python dashboard/app.py --neo4j bolt://localhost:7687 neo4j motdepasse   # fiches navires/ports lues dans Neo4j
```

| Onglet | Contenu |
| --- | --- |
| Vue d'ensemble | indicateurs (coût, CO₂, ETS, malades, escales, bilan FuelEU), comparaison avec « premier arrivé » et la référence naïve, itinéraires |
| Carte | routes de la flotte, position des navires heure par heure (lecture animée), houle en fond ; fond de carte calculé localement, sans Internet |
| Fiche navire | caractéristiques, coût de la coordination (plan seul contre plan de flotte), vitesse et carburant par trajet, escales |
| Quais | diagramme de Gantt des escales d'un port, carte de chaleur de l'occupation de tous les ports |
| Prix de congestion | valeur duale des ressources disputées (heures de quai, quotas), ressources prises par les autres compagnies |
| Alertes | trajets au-delà des seuils de houle ou à mal de mer, points réglementaires (ETS/FuelEU 50 %, quotas, chaloupes, SECA) |
| Scénarios | mistral non replanifié contre recalculé, prix de l'anarchie, gain sur le CO₂, tableau comparatif |
| Front de Pareto | compromis coût / satisfaction / CO₂, coût marginal d'un point de satisfaction, variantes bas carbone, plan de chaque point (clic) |

Captures d'écran : `docs/captures/`.

La première exécution calcule les trajets (~30 s par météo) et les met en cache dans `results/cache_*.pkl`.

## Structure

| Fichier | Rôle | Section du doc |
| --- | --- | --- |
| `fc/config.py` | tous les paramètres (prix, poids, calendrier, modèle physique) | — |
| `fc/data.py` | lecture des CSV, ou de Neo4j (`load_neo4j`, non testé faute de serveur) | 8.1 |
| `fc/grid.py` | grille 0,1° (25 583 cellules), détroits forcés, routes candidates | 3.1 |
| `fc/weather.py` | scénarios de vagues synthétiques | 2, 7.4 |
| `fc/real_weather.py` | lecteur de météo réelle (NetCDF Copernicus, NPZ Open-Meteo) | 2, 7.4 |
| `tools/` | téléchargeurs Copernicus et Open-Meteo, chargement et réécriture Neo4j | 8 |
| `fc/physics.py` | puissance, carburant, CO₂, ETS, FuelEU, inconfort ISO 2631 | 2 |
| `fc/legs.py` | options de trajet port à port par navire | 3.1 |
| `fc/columns.py` | escales, ressources partagées, sous-problème (programmation dynamique) | 3.2–3.5 |
| `fc/master.py` | maître LP (GLOP, duaux) et entier (SCIP) | 4 |
| `fc/cg.py` | boucle de génération de colonnes, borne inférieure | 5 |
| `fc/pareto.py`, `run_pareto.py` | front de Pareto par ε-contrainte augmentée (AUGMECON), démarrage à chaud | 6 |
| `fc/extensions.py` | premier arrivé, référence naïve, rejeu météo, replanification | 7, 9.3 |
| `fc/export.py` | CSV, JSON, géométrie des routes, capacités, carte PNG, script Cypher pour Neo4j | 8.2 |
| `dashboard/` | tableau de bord Dash (`app.py`) et chargement des résultats (`store.py`) | 9.2 |

## Sorties (`results/<scénario>/`)

`itineraires.csv`, `trajets.csv`, `prix_congestion.csv` (duaux = valeur d'une ressource),
`convergence.csv`, `resultats.json`, `carte.png`, `writeback.cypher` (à exécuter dans Neo4j
après `data/import.cypher`). Synthèse de tous les scénarios : `results/synthese.json`.

## Résultats de référence (8 navires, 28 ports, 7 jours)

| Scénario | Objectif F (€) | Coût (€) | CO₂ (t) | Malades attendus | Temps |
| --- | --- | --- | --- | --- | --- |
| Calme, plan optimisé | 910 178 | 4 211 156 | 8 835 | 13 | 14 s |
| Calme, référence naïve (route courte, vitesse de service) | — | 4 899 837 | 11 813 | 6 | — |
| Mistral, plan optimisé | 914 237 | 4 214 223 | 8 847 | 18 | 14 s |
| Mistral, plan « calme » exécuté sans replanifier | — | 4 214 601 | 8 847 | 268 | — |
| Haute saison, coordination centrale | 957 739 | 4 236 072 | 9 092 | 12 | 14 s |
| Haute saison, premier arrivé | 972 541 | 4 318 548 | — | — | — |

Fermeture de Naples le jour 3 : 2 navires replanifiés (S1 supprime l'escale, S3 passe par Cagliari) en 0,3 s.

Navigation v2 (routage météo + vitesse variable, défaut) contre v1 (`--modele-v1`) : les plans de flotte
sont presque identiques (−5 à −21 € par semaine), car le plan optimal évite déjà la houle en choisissant
d'autres ports. Le gain apparaît quand les escales sont imposées (voir « Navigation optimisée » plus bas).

## Hypothèses et limites (à citer dans le rapport)

- **Météo** : scénarios synthétiques par défaut ; météo réelle avec `--weather-file` (voir le guide).
- **Trafic des autres compagnies synthétique** (`Capacities.occupancy`) : une part de la
  capacité des ports croissante avec leur attractivité. À remplacer par les plannings réels.
- **Calendrier de croisière** : arrivées 7 h/9 h, départs 17 h/19 h, 1 ou 2 nuits de mer ;
  la vitesse moyenne découle de l'horaire ; le modèle choisit la route, le profil de vitesse, l'ordre et les horaires.
- **Inconfort** calculé trajet par trajet (MSDV par nuit de navigation), avec un seuil de houle
  sans effet h0 croissant avec la longueur du navire.
- **FuelEU** : l'électricité à quai compte pour 0 dans le bilan (hypothèse prudente).
  **ETS** : CO₂ seulement (le CH₄ et le N₂O, couverts depuis 2026, sont ignorés).
- **Routes** en escalier sur la grille (+5 à 10 % de distance) ; un lissage est une amélioration simple.
- **Multi-objectif** : le plan par défaut utilise une somme pondérée (poids dans `config.py`) ; le front
  ε-contrainte (`run_pareto.py`) minimise le coût sous des seuils de CO₂ et de satisfaction, l'inconfort restant
  pondéré. Le plan par défaut tombe exactement sur un point du front (P04).

## Front de Pareto (semaine calme, grille 4 × 6, 9 min)

| Point | Coût (€) | CO₂ (t) | Satisfaction (k pts) |
| --- | --- | --- | --- |
| Coût min | 3 696 334 | 8 575 | 817 |
| CO₂ min | 3 851 289 | 8 067 | 889 |
| P03 | 3 969 559 | 8 533 | 1 006 |
| P04 = plan par défaut | 4 211 161 | 8 835 | 1 101 |
| P05 | 4 544 303 | 9 198 | 1 195 |
| Satisfaction max | 5 557 186 | 12 025 | 1 289 |

Le coût marginal d'un point de satisfaction passe de 0,9 € à 10,8 € le long de la courbe ; le plan par défaut
(w_sat = 3 €/point) s'arrête précisément entre 2,5 € et 3,6 €.
- Données navires et ports : voir `data/sources.csv` (valeurs vérifiées ou estimées).

## Assistant IA (onglet « Assistant IA »)

L'assistant répond à des questions en français sur le graphe Neo4j : il traduit la question en Cypher,
l'exécute en lecture seule et rédige la réponse. La requête exécutée est affichée sous chaque réponse.

1. Neo4j doit tourner et contenir les données et les plans :
   `docker compose up -d`, `python tools/neo4j_tools.py load`, `python tools/neo4j_tools.py writeback`.
2. Sans rien d'autre, le **moteur à règles** répond aux questions fréquentes (escales, compatibilités,
   règles, itinéraires, scénarios, congestion…). Il fonctionne hors ligne.
3. Pour poser **n'importe quelle question**, configurez un LLM avant de lancer le tableau de bord :
   - Groq (gratuit, en ligne) : `set GROQ_API_KEY=gsk_...` (Windows) ;
   - Ollama (local) : `set LLM_BASE_URL=http://localhost:11434/v1` et `set LLM_MODEL=qwen2.5:7b`.
4. Vérification : `python tools/assistant_check.py` (règles) ou `python tools/assistant_check.py --llm`.

### L'assistant en ligne (Vercel + Neo4j Aura Free)

1. Créez une instance gratuite sur console.neo4j.io (AuraDB Free) et téléchargez le fichier d'identifiants
   `Neo4j-xxxx-Created-....txt` (à garder hors du dépôt : il est dans le .gitignore).
2. Chargez le graphe et les plans dans Aura :
   `python tools/neo4j_tools.py load --aura Neo4j-xxxx.txt` puis `python tools/neo4j_tools.py writeback --aura Neo4j-xxxx.txt`.
   Les CSV sont envoyés par le programme : pas de LOAD CSV, donc rien à copier côté Neo4j.
3. Vercel → Settings → Environment Variables : `NEO4J_URI`, `NEO4J_USER` (neo4j), `NEO4J_PASSWORD`,
   et `GROQ_API_KEY` (facultatif), puis redéployez.
4. GitHub (dépôt du site) → Settings → Secrets and variables → Actions : mêmes `NEO4J_URI`, `NEO4J_USER`,
   `NEO4J_PASSWORD`. Chaque nuit, la tâche « Plan du jour » réécrit alors les plans dans Aura : l'assistant connaît
   le plan du jour, et l'instance gratuite ne se met pas en pause (pause automatique après 3 jours d'inactivité).

## Simulateur « Et si… ? » (onglet « Simulateur »)

Choisissez la météo, la saison, le prix des carburants et du CO₂, la valeur de la satisfaction et des ports
à fermer, puis « Lancer l'optimisation » : le plan optimal de la flotte est recalculé (15 à 60 s) et comparé
au plan de référence de la même météo, navire par navire. En ligne de commande :
`python -m fc.simulate --meteo mistral --fermer NAP:3 --carburant 1.3 --ets 100`.
La première simulation d'une météo sans cache (meltem) calcule d'abord ses routes (quelques minutes).

## Semaine réelle du 6 octobre 2025 et comparaison avec la réalité

- `data/itineraires_reels_2025-10-06.csv` : escales réellement programmées (source par ligne).
- `ports.csv` : 6 ports ajoutés (jeu `etendu`) et fréquentation annuelle de chaque port (`passagers_croisiere_an`,
  source par port) ; l'attractivité calibrée vaut 3 + 7·(ln p − ln p_min)/(ln p_max − ln p_min).
- `python run.py --semaine-reelle [--weather-file data/meteo/copernicus_2025-10-06.nc --start 2025-10-06]` :
  5 navires présents, ports de départ réels, 34 ports, attractivité calibrée (`--attractivite experte` pour comparer).
- `python tools/compare_reality.py <scénario>` : ports communs, rappel, escales au bon jour.
Les scénarios habituels (calme, mistral, haute saison) restent sur les 28 ports d'origine, résultats inchangés.

## Navigation optimisée (v2) et météo incertaine

Trois améliorations de la navigation, actives par défaut (`--modele-v1` pour revenir à l'ancien modèle) :

1. **Routage météo libre** (`fc/grid.py`, `dynamic_routes`) : pour chaque port et chaque heure de départ,
   Dijkstra sur les 25 583 cases avec un coût = distance × (1 + a·Hs² + b·max(Hs − 2, 0)²), Hs étant lu
   à l'heure de passage dans la case (point fixe en 2 passes). La route n'est plus prise dans une liste figée.
2. **Vitesse variable tronçon par tronçon** (`fc/legs.py`, `speed_profile`) : à horaire imposé T,
   min Σ aₖ dₖ vₖ² s.c. Σ dₖ/vₖ = T, vmin ≤ vₖ ≤ vmax. Le lagrangien donne vₖ = c·aₖ^(−1/3) (on ralentit
   dans la houle, on rattrape en mer calme) ; bornes par remplissage. Vérifié contre SLSQP (écart 1e-10).
3. **Météo incertaine** (`fc/uncertainty.py`, `--stochastique`) : ensemble de K = 8 prévisions perturbées
   (erreur sur Hs qui croît avec l'échéance, décalage du calendrier des tempêtes) ; chaque trajet est jugé
   sur son coût espéré, avec la contrainte probabiliste P(Hs > seuil de sécurité) ≤ 10 %.

```
python tests/test_navigation.py                      # profil de vitesse = SLSQP ; route dynamique
python tools/navigation_imposee.py                   # escales du plan calme, météo mistral
python tools/valeur_stochastique.py mistral          # VSS sur 30 météos hors échantillon (~7 min)
python tools/valeur_stochastique.py mistral --sigma-jour 0.08 --decalage 4   # incertitude doublée
```

**Escales imposées** (plan calme vendu d'avance, mistral rencontré, 43 trajets) :

| Navigation | Coût des trajets (€) | CO₂ (t) | Malades |
| --- | --- | --- | --- |
| Sans adaptation (trajets prévus rejoués) | 1 795 262 | 7 490 | 268 |
| v1 : 3 routes figées, vitesse constante | 1 782 283 | 7 436 | 220 |
| v2 : routage météo + vitesse variable | 1 788 431 | 7 457 | **181 (−18 %)** |

Sur l'ensemble des 69 600 options de trajet sous mistral, le gain v2 est nul en mer calme et atteint
en moyenne −4,3 % du coût agrégé (jusqu'à −37 %) sur les trajets où Hs ≥ 3,5 m ; 145 trajets
auparavant interdits (seuil de sécurité) deviennent possibles.

**Valeur de la solution stochastique** (mistral, 30 météos hors échantillon) :

| Incertitude | VSS (€/semaine) | Malades P90 dét. → sto. | Trajets dangereux |
| --- | --- | --- | --- |
| Normale (σ = 8 % + 4 %/jour, décalage 2 h/jour) | −361 ± 317 (non significatif) | 98 → 101 | 0 et 0 |
| Doublée (8 %/jour, 4 h/jour) | −5 971 | 292 → 260 | 0 et 0 |

Le plan déterministe est déjà robuste : il ne dépasse jamais le seuil de sécurité, et le plan
stochastique paie une « assurance » (+2 % de coût d'exploitation) qui ne réduit que la queue de
distribution du mal de mer. Recommandation : plan déterministe + replanification (simulateur),
le mode stochastique restant disponible pour un armateur très prudent.

## Graphe Neo4j (onglet « Graphe Neo4j »)

Le graphe de connaissances est affiché de façon interactive dans le tableau de bord, **sans serveur Neo4j**
(il fonctionne donc aussi sur le site en ligne). `fc/graphe.py` le reconstruit avec les mêmes fichiers et les
mêmes règles que la base : `data/import.cypher` (nœuds, relations, relations dérivées) puis le `writeback.cypher`
du scénario choisi (plan optimal réécrit). Six vues : schéma du graphe, un navire et ses contraintes, plan optimal
d'un navire, un port, créneaux saturés (prix de congestion), graphe complet. Un clic sur un nœud ou une relation
affiche ses propriétés, et chaque vue donne la requête Cypher équivalente à coller dans Neo4j Browser.

    python -m fc.graphe --tous     # compte nœuds et relations (à comparer avec  python tools/neo4j_tools.py check)

## Comparateur de trajet (onglet « Comparateur de trajet »)

Pour un navire, un port de départ, un port d'arrivée, un jour et une météo, `fc/comparateur.py`
énumère toutes les variantes du trajet : routes (la plus courte, évite la houle, variante, routage
météo), horaires (départ 17 h / 19 h, arrivée 7 h / 9 h, 1 ou 2 nuits) et profils de vitesse
(constante, optimisée, lissée). Chaque variante est notée sur quatre critères :

| Critère | Mesure |
| --- | --- |
| Consommation | carburant, CO₂, coût carburant + EU ETS |
| Durée | heures de navigation |
| Sécurité | houle max ; au-delà du seuil du navire, la variante est interdite |
| Confort | passagers malades (ISO 2631-1) |

Les variantes sûres non dominées forment le front de Pareto du trajet ; la recommandation minimise
un score pondéré (poids réglables par curseurs), chaque critère étant ramené entre 0 et 1.

```
python -m fc.comparateur S8 BCN MRS --jour 1 --meteo mistral
# 21 variantes, 3 sûres : seul le routage météo reste sous le seuil de 4,5 m du Lapérouse
```
Les météos proposées sont celles dont les routes ont déjà été calculées par `run.py`.

## Références

**Méthodes de recherche opérationnelle**
1. Dantzig, G. B., & Wolfe, P. (1960). Decomposition principle for linear programs. *Operations Research*, 8(1), 101–111.
2. Barnhart, C., Johnson, E. L., Nemhauser, G. L., Savelsbergh, M. W. P., & Vance, P. H. (1998). Branch-and-price: Column generation for solving huge integer programs. *Operations Research*, 46(3), 316–329.
3. Lübbecke, M. E., & Desrosiers, J. (2005). Selected topics in column generation. *Operations Research*, 53(6), 1007–1023.
4. Desaulniers, G., Desrosiers, J., & Solomon, M. M. (Eds.). (2005). *Column Generation*. Springer.
5. Bellman, R. (1957). *Dynamic Programming*. Princeton University Press.
6. Dijkstra, E. W. (1959). A note on two problems in connexion with graphs. *Numerische Mathematik*, 1, 269–271.
7. Mavrotas, G. (2009). Effective implementation of the ε-constraint method in multi-objective mathematical programming problems. *Applied Mathematics and Computation*, 213(2), 455–465.
8. Charnes, A., & Cooper, W. W. (1959). Chance-constrained programming. *Management Science*, 6(1), 73–79.
9. Birge, J. R., & Louveaux, F. (2011). *Introduction to Stochastic Programming* (2nd ed.). Springer.

**Transport maritime, vitesse, routage météo, confort**
10. Christiansen, M., Fagerholt, K., Nygreen, B., & Ronen, D. (2013). Ship routing and scheduling in the new millennium. *European Journal of Operational Research*, 228(3), 467–483.
11. Fagerholt, K., Laporte, G., & Norstad, I. (2010). Reducing fuel emissions by optimizing speed on shipping routes. *Journal of the Operational Research Society*, 61(3), 523–529.
12. Psaraftis, H. N., & Kontovas, C. A. (2013). Speed models for energy-efficient maritime transportation: A taxonomy and survey. *Transportation Research Part C*, 26, 331–351.
13. Zis, T. P. V., Psaraftis, H. N., & Ding, L. (2020). Ship weather routing: A taxonomy and survey. *Ocean Engineering*, 213, 107697.
14. ISO 2631-1:1997. Mechanical vibration and shock — Evaluation of human exposure to whole-body vibration — Part 1.
15. O'Hanlon, J. F., & McCauley, M. E. (1974). Motion sickness incidence as a function of the frequency and acceleration of vertical sinusoidal motion. *Aerospace Medicine*, 45(4), 366–369.
16. Hogan, A., et al. (2021). Knowledge graphs. *ACM Computing Surveys*, 54(4), 1–37.

**Réglementation**
17. Directive (UE) 2023/959 modifiant la directive 2003/87/CE (EU ETS étendu au transport maritime).
18. Règlement (UE) 2023/1805 (FuelEU Maritime).
19. Règlement (UE) 2015/757 (MRV, surveillance des émissions de CO₂ du transport maritime).
20. OMI, Convention MARPOL, Annexe VI (zones de contrôle des émissions, SECA).

**Outils et données**
21. Google OR-Tools — https://developers.google.com/optimization
22. SCIP Optimization Suite — https://www.scipopt.org
23. Neo4j et Cypher — https://neo4j.com
24. Plotly Dash — https://dash.plotly.com
25. Copernicus Marine Service, MEDSEA_ANALYSISFORECAST_WAV_006_017 — https://marine.copernicus.eu
26. Open-Meteo Marine Weather API — https://open-meteo.com/en/docs/marine-weather-api
27. Groq (API compatible OpenAI, modèle openai/gpt-oss-120b) — https://console.groq.com

Les sources de chaque donnée (navires, ports, quotas, fréquentation, itinéraires réels) sont dans `data/sources.csv`.

## Scénario du jour (prévision réelle, mis à jour chaque jour)

Lancé avec `--auto-jour` (c'est le cas de `lancer_demo.bat`), le tableau de bord calcule tout seul,
chaque jour, le plan de la semaine qui commence aujourd'hui avec la prévision de vagues Open-Meteo :
le 13/12 il affiche « Aujourd'hui · semaine du 13/12/2026 », le 14/12 la semaine du 14/12, etc.
Le calcul (~8 min) se fait en arrière-plan ; il suffit de recharger la page quand il est prêt.
Les 7 derniers jours restent consultables ; les gros fichiers des jours passés sont supprimés.

```
python dashboard/app.py --auto-jour
```

### Lancer le calcul à la main

```
python tools/scenario_du_jour.py            # semaine qui commence aujourd'hui
python tools/scenario_du_jour.py --date 2026-12-14
```
Télécharge la prévision de vagues des 8 prochains jours (Open-Meteo Marine, gratuit, sans compte),
calcule le plan optimal et l'ajoute au tableau de bord (« Prévision : semaine du … ») et au
comparateur de trajet. La prévision change chaque jour : relancer la commande donne un nouveau plan.

## Mise en ligne sur Vercel

```
python run.py                      # une fois : calcule les scénarios et les caches de routes
python tools/prepare_vercel.py     # fabrique le dossier deploy_vercel/ (≈ 40 Mo)
cd deploy_vercel
vercel deploy --prod               # CLI Vercel : npm install -g vercel, puis vercel login
```
Le dossier contient un point d'entrée `app.py` (variable Flask `app`), des dépendances allégées
(le paquet Python de Vercel est limité à 500 Mo ; ici ≈ 445 Mo) et les caches de routes compressés.
En ligne, le simulateur calcule dans la requête (pas de calcul en arrière-plan) ; l'assistant IA
demande une base Neo4j accessible en ligne (variables NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD et
GROQ_API_KEY dans les réglages du projet Vercel).

### Plan du jour automatique en ligne (GitHub Actions + Vercel)

`deploy_vercel/` contient une tâche planifiée `.github/workflows/plan-du-jour.yml`. Une fois le dossier
envoyé sur un dépôt GitHub relié au projet Vercel, chaque nuit à 01:30 (heure de Tunis) GitHub :
télécharge la prévision de vagues, calcule le plan de la semaine qui commence
(`tools/scenario_du_jour.py`), enregistre le résultat dans `results/` ; Vercel redéploie alors le site,
qui affiche « Aujourd'hui · semaine du … ». Bouton « Run workflow » (onglet Actions) pour le lancer à la main.
`prepare_vercel.py` garde le dossier `.git` : on peut le relancer puis `git push` pour publier une mise à jour.
