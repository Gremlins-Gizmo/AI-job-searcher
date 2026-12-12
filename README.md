# AI-job-searcher

Pipeline automatisé en Python pour collecter, filtrer, analyser par IA et synthétiser des offres d'emploi pertinentes à partir de sources configurables.

## Fonctionnalités

- **Collecte multi-sources (`collector.py`)** : récupération automatique des offres d'emploi définies dans `config/sources.json`.
- **Stockage et déduplication (`storage.py`)** : sauvegarde locale des offres collectées afin d'éviter les doublons d'une exécution à l'autre.
- **Analyse et scoring IA (`analyzer.py`)** : évaluation de la pertinence des offres par rapport aux critères recherchés.
- **Génération de rapports (`reporter.py`)** : export d'une synthèse exploitable des meilleures opportunités détectées.

## Architecture du projet

```text
AI-job-searcher/
├── config/
│   └── sources.json       # Liste et paramètres des sources d'offres d'emploi
├── src/
│   ├── __init__.py
│   ├── main.py            # Point d'entrée principal du pipeline
│   ├── collector.py       # Extraction des offres depuis les sources
│   ├── storage.py         # Persistance et gestion de l'historique des offres
│   ├── analyzer.py        # Filtrage et analyse IA des annonces
│   └── reporter.py        # Mise en forme des résultats
├── .gitignore             # Exclusion des secrets (.env), données locales et environnement virtuel
├── requirements.txt       # Dépendances Python du projet
└── README.md

1. Cloner le dépôt

git clone git@github.com:Gremlins-Gizmo/AI-job-searcher.git
cd AI-job-searcher

2. Créer et activer un environnement virtuel
python -m venv .venv
# Sous Windows (PowerShell) :
.venv\Scripts\Activate.ps1
# Sous Linux / macOS :
source .venv/bin/activate

3. Installer les dépendances
pip install -r requirements.txt

4. Configurer les variables d'environnement
Créer un fichier .env à la racine du projet (non versionné) avec vos clés API et paramètres personnels :
API_KEY=votre_cle_api

Utilisation
Lancer le pipeline complet depuis la racine du projet :
python -m src.main