"""Configuration centrale (chemins, budgets). Tout est surchargeable par variables d'environnement."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

try:  # .env optionnel
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:  # pragma: no cover
    pass

# Base interne : le jury utilisera une AUTRE base de même schéma -> ne jamais coder de chiffres en dur.
DB_PATH = Path(os.getenv("MUTUELLE_DB", ROOT / "data" / "interne" / "mutuelle.db"))

# Référentiel FINESS : fichier national complet s'il a été téléchargé, sinon l'échantillon réel IDF embarqué.
FINESS_FULL = ROOT / "data" / "public" / "finess" / "finess_national.csv"
FINESS_SAMPLE = ROOT / "data" / "public" / "finess" / "finess_echantillon_idf.csv"
FINESS_PATH = Path(os.getenv("FINESS_PATH", FINESS_FULL if FINESS_FULL.exists() else FINESS_SAMPLE))

CORPUS_PATH = Path(os.getenv("CORPUS_PATH", ROOT / "data" / "enrichi" / "corpus_reglementaire.jsonl"))
CACHE_DIR = ROOT / "data" / "cache"

# Budgets (règle du jeu : 180 s max par question, on garde une marge)
TIME_BUDGET_S = float(os.getenv("TIME_BUDGET_S", "150"))
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "8"))
HTTP_TIMEOUT_S = float(os.getenv("HTTP_TIMEOUT_S", "10"))
MAX_IDS_RETURNED = int(os.getenv("MAX_IDS_RETURNED", "500"))

ABSTENTION = "Je ne sais pas"  # à aligner sur le README officiel du kit le jour J

# Moteur de l'agent : "langchain" (create_agent / LangGraph, choix d'équipe) ou "maison" (boucle historique, en secours).
AGENT_BACKEND = os.getenv("AGENT_BACKEND", "langchain")
