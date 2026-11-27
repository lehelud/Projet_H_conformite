"""Référentiel FINESS local (vrais établissements). Recherche unitaire ou par lot."""
from __future__ import annotations

import csv
from functools import lru_cache

from src.config import FINESS_PATH

COLS = ["nofinesset", "nofinessej", "raison_sociale", "categorie_code", "categorie_libelle", "siret",
        "adresse", "code_postal_ville", "departement", "date_ouverture", "date_maj_structure"]


@lru_cache(maxsize=1)
def finess_index() -> dict[str, dict]:
    """Charge le référentiel. Accepte l'échantillon embarqué (en-tête) ou le fichier national normalisé
    produit par scripts/fetch_public_data.py (mêmes colonnes)."""
    with open(FINESS_PATH, encoding="utf-8") as f:
        return {r["nofinesset"]: r for r in csv.DictReader(f, delimiter=";")}


def finess_lookup(numeros: list[str]) -> dict:
    """Retourne les fiches FINESS pour une liste de numéros (9 caractères). Les inconnus sont listés à part."""
    idx = finess_index()
    numeros = [str(n).strip() for n in numeros]
    found = {n: dict(idx[n]) for n in numeros if n in idx}
    for v in found.values():
        v["siren"] = (v.get("siret") or "")[:9] or None
    return {"source": f"FINESS ({FINESS_PATH.name})", "trouves": found, "inconnus": [n for n in numeros if n not in idx]}


def finess_search(texte: str, limit: int = 10) -> dict:
    """Recherche plein texte naïve sur la raison sociale / ville (pour retrouver un n° FINESS)."""
    t = texte.upper()
    hits = [r for r in finess_index().values() if t in r["raison_sociale"].upper() or t in r["code_postal_ville"].upper()]
    return {"source": f"FINESS ({FINESS_PATH.name})", "n": len(hits), "resultats": hits[:limit]}
