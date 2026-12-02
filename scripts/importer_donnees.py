"""Construit une NOUVELLE base SQLite conforme à schema.sql à partir de fichiers de données (CSV, JSON, JSONL,
Parquet, Excel), par exemple récupérés via le MCP de données le jour J. La base d'origine n'est jamais modifiée.

    python scripts/importer_donnees.py data/import/ --out data/interne_import/mutuelle.db
    python scripts/importer_donnees.py data/import/sinistres.csv --base data/interne/mutuelle.db --out /tmp/enrichie.db
    python scripts/importer_donnees.py data/import/ --out /tmp/x.db --mode remplacer   # vide les tables importées d'abord

Règles :
  - un fichier = une table, d'après son nom (sinistres.csv -> table sinistres ; sinon --table) ;
  - seules les colonnes du schéma sont importées ; les colonnes en trop et manquantes sont signalées ;
  - --base : part d'une COPIE d'une base existante (enrichissement) ; sinon base vide créée depuis schema.sql ;
  - à la fin, le diagnostic de src/donnees.py dit si la base est exploitable par le bot.
Puis : MUTUELLE_DB=<out> streamlit run app_streamlit.py   ou   python -m eval.eval_local --db <out>
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.donnees import SCHEMA_SQL, diagnostic, schema_attendu  # noqa: E402

FORMATS = {".csv", ".json", ".jsonl", ".parquet", ".xlsx", ".xls"}


def lire(fichier: Path) -> list[dict]:
    """Lit un fichier tabulaire en liste de dicts ; toutes les valeurs restent du texte (SQLite convertit selon la colonne)."""
    ext = fichier.suffix.lower()
    if ext == ".csv":
        import pandas as pd

        df = pd.read_csv(fichier, dtype=str, keep_default_na=False, sep=None, engine="python")  # séparateur détecté
        return df.to_dict("records")
    if ext == ".jsonl":
        return [json.loads(ligne) for ligne in fichier.read_text(encoding="utf-8").splitlines() if ligne.strip()]
    if ext == ".json":
        d = json.loads(fichier.read_text(encoding="utf-8"))
        if isinstance(d, dict):  # {"rows": [...]} ou {"data": [...]} : on prend la première liste trouvée
            d = next((v for v in d.values() if isinstance(v, list)), [d])
        return list(d)
    if ext == ".parquet":
        import polars as pl

        return pl.read_parquet(fichier).to_dicts()
    if ext in (".xlsx", ".xls"):
        import pandas as pd

        try:
            return pd.read_excel(fichier, dtype=str).fillna("").to_dict("records")
        except ImportError as e:
            raise SystemExit(f"Lecture Excel impossible ({e}) : uv add openpyxl, ou exporter en CSV.") from e
    raise SystemExit(f"Format non pris en charge : {fichier.name} (attendus : {', '.join(sorted(FORMATS))})")


def _valeur(v):
    if v is None or (isinstance(v, float) and v != v):  # None ou NaN
        return None
    if isinstance(v, str) and v.strip() == "":
        return None
    return v


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sources", nargs="+", help="fichiers ou dossiers à importer")
    ap.add_argument("--out", required=True, help="chemin de la NOUVELLE base SQLite")
    ap.add_argument("--base", help="base existante à copier puis enrichir (sinon base vide depuis schema.sql)")
    ap.add_argument("--table", help="table cible si un seul fichier dont le nom n'est pas celui d'une table")
    ap.add_argument("--mode", choices=["ajouter", "remplacer"], default="ajouter")
    args = ap.parse_args()

    out = Path(args.out).resolve()
    if out == (ROOT / "data" / "interne" / "mutuelle.db").resolve():
        raise SystemExit("Refus : la base de référence du dépôt n'est jamais modifiée. Choisissez un autre --out.")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    if args.base:
        shutil.copyfile(args.base, out)
    con = sqlite3.connect(out)
    if not args.base:
        con.executescript(SCHEMA_SQL.read_text(encoding="utf-8"))

    fichiers = [f for s in map(Path, args.sources) for f in (sorted(s.iterdir()) if s.is_dir() else [s])
                if f.suffix.lower() in FORMATS]
    if not fichiers:
        raise SystemExit("Aucun fichier à importer (formats : " + ", ".join(sorted(FORMATS)) + ").")
    attendu = schema_attendu()
    for f in fichiers:
        table = args.table if args.table and len(fichiers) == 1 else f.stem.lower()
        if table not in attendu:
            print(f"[IGNORÉ] {f.name} : aucune table « {table} » dans le schéma ({', '.join(attendu)})")
            continue
        lignes = lire(f)
        cols_fichier = list(lignes[0]) if lignes else []
        cols = [c for c in attendu[table] if c in cols_fichier]
        en_trop = [c for c in cols_fichier if c not in attendu[table]]
        manquantes = [c for c in attendu[table] if c not in cols_fichier]
        if args.mode == "remplacer":
            con.execute(f"DELETE FROM {table}")
        if cols:
            sql = f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
            con.executemany(sql, [[_valeur(r.get(c)) for c in cols] for r in lignes])
        print(f"[OK] {f.name} -> {table} : {len(lignes)} ligne(s)"
              + (f" ; colonnes ignorées : {', '.join(en_trop)}" if en_trop else "")
              + (f" ; colonnes absentes (NULL) : {', '.join(manquantes)}" if manquantes else ""))
    con.commit()
    con.close()

    d = diagnostic(out)
    print(f"\nBase écrite : {out}\nDiagnostic : {d['verdict'].upper()}")
    for p in d["points"]:
        print(f"  [{p['niveau']}] {p['sujet']} : {p['detail']}")
    print(f"\nEnsuite : MUTUELLE_DB={out} streamlit run app_streamlit.py  |  python -m eval.eval_local --db {out}")


if __name__ == "__main__":
    main()
