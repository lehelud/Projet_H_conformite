"""État des données : la base courante est-elle exploitable par le bot ?

Sans données, le bot ne peut que s'abstenir. Ce diagnostic dit, AVANT de poser des questions, ce qui manque :
tables et colonnes attendues (schema.sql), tables vides, date de référence, règles métier lues par les contrôles,
couverture FINESS des sinistres. Utilisé par l'onglet Données de l'application et par scripts/importer_donnees.py.
Lecture seule : rien n'est jamais écrit dans la base.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from src.config import DB_PATH, ROOT

SCHEMA_SQL = ROOT / "data" / "interne" / "schema.sql"
CHECKS_PY = ROOT / "src" / "qdd" / "checks.py"
# Tables sans lesquelles des familles entières de questions tombent (les autres : avertissement seulement).
TABLES_CLES = ("assures", "contrats", "sinistres", "regles_metier", "meta")


def schema_attendu() -> dict[str, list[str]]:
    """Tables et colonnes attendues, lues dans schema.sql."""
    tables: dict[str, list[str]] = {}
    courant = None
    for ligne in SCHEMA_SQL.read_text(encoding="utf-8").splitlines():
        code = ligne.split("--")[0]
        if m := re.match(r"\s*CREATE TABLE (\w+)\s*\((.*)$", code, re.IGNORECASE):
            courant = m.group(1)
            tables[courant] = []
            code = m.group(2)
        if courant:
            tables[courant] += [c for c, _ in re.findall(r"(\w+)\s+(TEXT|INTEGER|REAL)", code, re.IGNORECASE)]
    return tables


def regles_lues_par_les_controles() -> dict[str, str]:
    """Codes de regles_metier lus par les contrôles, avec la valeur de secours utilisée s'ils manquent."""
    src = CHECKS_PY.read_text(encoding="utf-8")
    return dict(re.findall(r'_seuil\([^,]+,\s*"([A-Z_]+)",\s*([^)]+)\)', src))


def _point(niveau: str, sujet: str, detail: str) -> dict:
    return {"niveau": niveau, "sujet": sujet, "detail": detail}


def diagnostic(db_path: str | Path | None = None) -> dict:
    """Renvoie {verdict, points: [{niveau: ok|attention|bloquant, sujet, detail}], lignes: {table: n}}."""
    chemin = Path(db_path or DB_PATH)
    points: list[dict] = []
    if not chemin.exists():
        return {"verdict": "insuffisant", "lignes": {},
                "points": [_point("bloquant", "Base", f"fichier introuvable : {chemin}")]}
    con = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
    try:
        presentes = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        attendu = schema_attendu()
        lignes: dict[str, int] = {}
        for table, colonnes in attendu.items():
            if table not in presentes:
                niveau = "bloquant" if table in TABLES_CLES else "attention"
                points.append(_point(niveau, f"Table {table}", "absente de la base"))
                continue
            reelles = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
            manquantes = [c for c in colonnes if c not in reelles]
            if manquantes:
                points.append(_point("bloquant", f"Table {table}", "colonnes manquantes : " + ", ".join(manquantes)))
            lignes[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if lignes[table] == 0:
                niveau = "bloquant" if table in TABLES_CLES else "attention"
                points.append(_point(niveau, f"Table {table}", "vide : les questions qui en dépendent finiront en abstention"))
        en_trop = sorted(presentes - set(attendu) - {"sqlite_sequence"})
        if en_trop:
            points.append(_point("attention", "Tables inconnues", "absentes du schéma, ignorées par les contrôles : " + ", ".join(en_trop)))

        if "meta" in presentes:
            ref = con.execute("SELECT valeur FROM meta WHERE cle='date_reference'").fetchone()
            if ref and ref[0]:
                points.append(_point("ok", "Date de référence", f"{ref[0]} (« aujourd'hui » pour les délais)"))
            else:
                points.append(_point("bloquant", "Date de référence", "meta.date_reference absente : délais et retards incalculables"))

        if "regles_metier" in presentes:
            codes = {r[0] for r in con.execute("SELECT code FROM regles_metier")}
            for code, secours in regles_lues_par_les_controles().items():
                if code not in codes:
                    points.append(_point("attention", f"Règle {code}",
                                         f"absente : le contrôle utilisera silencieusement la valeur de secours {secours.strip()}"))

        if {"sinistres"} <= presentes and lignes.get("sinistres"):
            from src.tools import finess

            ref_finess = finess.finess_index()
            nos = [r[0] for r in con.execute("SELECT DISTINCT nofinesset FROM sinistres WHERE nofinesset IS NOT NULL")]
            couverts = sum(n in ref_finess for n in nos)
            part = couverts / len(nos) if nos else 1.0
            niveau = "ok" if part >= 0.8 else "attention"
            points.append(_point(niveau, "Couverture FINESS",
                                 f"{couverts} / {len(nos)} établissements des sinistres trouvés dans le référentiel ({part:.0%})"))
    finally:
        con.close()

    if not any(p["niveau"] != "ok" for p in points):
        points.insert(0, _point("ok", "Schéma", "toutes les tables et colonnes attendues sont présentes et remplies"))
    bloquants = sum(p["niveau"] == "bloquant" for p in points)
    attentions = sum(p["niveau"] == "attention" for p in points)
    verdict = "insuffisant" if bloquants else ("utilisable avec réserves" if attentions else "prêt")
    return {"verdict": verdict, "points": points, "lignes": lignes}
