# Brancher les données réelles : guide pas à pas

Deux branchements, indépendants l'un de l'autre :

1. **La météo réelle** (vagues de Copernicus Marine ou d'Open-Meteo) à la place des scénarios synthétiques.
2. **Neo4j** comme source des navires, ports et règles, et comme destination des plans calculés.

Durée totale : environ 30 minutes la première fois.

---

## 1. Météo réelle

### Option A : Copernicus Marine (recommandée pour le rapport)

C'est la source de référence européenne, citable dans un travail académique.

1. Créer un compte gratuit sur https://data.marine.copernicus.eu/register
2. Installer les outils et se connecter (une seule fois) :
   ```bash
   pip install copernicusmarine xarray netCDF4
   copernicusmarine login
   ```
3. Choisir le **jour 0** de la croisière (une date passée, dans les deux dernières années environ),
   puis télécharger 8 jours :
   ```bash
   python tools/download_copernicus.py --start 2025-10-06 --days 8
   ```
   Le script lit à distance le jeu `cmems_mod_med_wav_anfc_4.2km_PT1H-i`
   (produit MEDSEA_ANALYSISFORECAST_WAV_006_017 : vagues horaires à 1/24°), garde la hauteur
   significative `VHM0` et la direction `VMDR`, ramène la grille à 1/8° et écrit
   `data/meteo/copernicus_2025-10-06.nc` (environ 70 Mo). Compter quelques minutes.

### Option B : Open-Meteo (sans compte)

```bash
python tools/download_openmeteo.py --start 2025-10-06 --days 8
```

Le script interroge environ 1 300 points de mer (grille de 0,5°) par lots de 100 et écrit
`data/meteo/openmeteo_2025-10-06.npz`. C'est plus grossier que Copernicus mais immédiat.
L'usage est gratuit pour le non commercial.

### Lancer l'optimisation sur cette météo

```bash
python run.py --weather-file data/meteo/copernicus_2025-10-06.nc --start 2025-10-06
python run.py --weather-file data/meteo/copernicus_2025-10-06.nc --start 2025-10-06 --season-scale 1.4   # haute saison
```

- `--start` fixe le jour 0 : t = 0 h correspond au 6 octobre 2025 à 0 h UTC.
- Les résultats vont dans `results/reel_copernicus_2025-10-06/`. Le tableau de bord les affiche
  automatiquement sous « Météo réelle : … », avec la vraie houle sur la carte.
- Pour un front de Pareto sur cette météo : ajouter le scénario dans `run_pareto.py`, ou
  me le demander.

**Choisir une semaine intéressante.** Une semaine avec un coup de mistral ou de meltem montre le
mieux l'intérêt du routage. Le visualiseur de Copernicus (MyOcean Viewer) permet de repérer une
période de forte houle avant de télécharger.

---

## 2. Neo4j

### Démarrer le serveur

Avec Docker (le plus simple) :

```bash
docker compose up -d        # Neo4j 5 sur http://localhost:7474, identifiants neo4j / fleetconductor
```

Le dossier `data/` est monté comme dossier d'import : `LOAD CSV 'file:///ships.csv'` le trouve directement.

Avec Neo4j Desktop : créer une base, copier les CSV de `data/` dans son dossier `import`
(menu « … > Open folder > Import »), puis utiliser son mot de passe dans les commandes ci-dessous
(`--password ...`).

### Charger le graphe

```bash
pip install neo4j
python tools/neo4j_tools.py load
```

On doit obtenir 6 `Company`, 8 `Ship`, 28 `Port`, 3 `Fuel`, 11 `WeatherZone`, 7 `RegulatoryZone`,
12 `Regulation`, et les relations `OPERATES`, `HOMEPORT`, `CAN_BURN`, `COMPATIBLE_WITH` (198),
`SUBJECT_TO`, `IN_WEATHER_ZONE`… Les requêtes d'exemple sont à la fin de `data/import.cypher`.

### Optimiser à partir du graphe

```bash
python run.py --neo4j bolt://localhost:7687 neo4j fleetconductor
python run.py --neo4j bolt://localhost:7687 neo4j fleetconductor --weather-file data/meteo/copernicus_2025-10-06.nc --start 2025-10-06
```

Les navires, les ports et les compatibilités viennent alors de Neo4j, et non plus des CSV.
Modifier un quota ou fermer un port dans le graphe change donc directement le plan.

### Réécrire les plans dans le graphe

```bash
python tools/neo4j_tools.py writeback
```

Crée les nœuds `Scenario`, `Itinerary` et `Slot` (avec `congestion_price`) et les relations
`CONTAINS`, `FOR_SHIP`, `CALLS_AT` et `AT`. Exemple de question dans Neo4j Browser :

```cypher
// quels navires sont touchés si Naples ferme le jour 3 ?
MATCH (sc:Scenario {id: 'calme'})-[:CONTAINS]->(it)-[c:CALLS_AT {day: 3}]->(p:Port {port_id: 'NAP'})
RETURN it.ship_id, c.arrival, c.departure;
```

### Tableau de bord sur Neo4j

```bash
python dashboard/app.py --neo4j bolt://localhost:7687 neo4j fleetconductor
```

---

## Ce qui a été vérifié, et ce qui reste à vérifier chez toi

| Élément | Vérifié ici | Comment |
| --- | --- | --- |
| Lecture d'un NetCDF au format Copernicus | oui | `tests/test_real_weather.py` : fichier au format exact, écart médian 0,000 m sur Hs |
| Lecture d'un NPZ Open-Meteo, analyse des réponses JSON de l'API | oui | même test, réponses simulées de l'API |
| Chaîne complète sur un fichier Copernicus | oui | même plan à 39 € près que le scénario synthétique équivalent |
| Lecture du graphe par `load_neo4j` | oui | `tests/test_neo4j_mapping.py` : pilote simulé, mêmes navires, ports et compatibilités qu'avec les CSV |
| Téléchargement réel Copernicus / Open-Meteo | **non** | le serveur de développement n'a pas accès à Internet |
| Exécution de `import.cypher` sur un vrai Neo4j | **non** | pas de serveur Neo4j disponible ici |

Si une étape échoue chez toi, envoie-moi le message d'erreur complet.
