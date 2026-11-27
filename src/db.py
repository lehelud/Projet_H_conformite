"""Accès LECTURE SEULE à la base interne SQLite."""
from __future__ import annotations

import re
import sqlite3
from functools import lru_cache

from src.config import DB_PATH, MAX_IDS_RETURNED

_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|vacuum)\b", re.I)


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def query(sql: str, params: tuple | dict = ()) -> list[dict]:
    """Exécute un SELECT et renvoie une liste de dicts. Refuse toute écriture."""
    if _FORBIDDEN.search(sql) or not sql.lstrip().lower().startswith(("select", "with")):
        raise ValueError("Seules les requêtes SELECT/WITH sont autorisées.")
    with connect() as con:
        return [dict(r) for r in con.execute(sql, params).fetchall()]


def scalar(sql: str, params: tuple | dict = ()):
    rows = query(sql, params)
    return next(iter(rows[0].values())) if rows else None


def safe_sql_tool(sql: str, max_rows: int = 200) -> dict:
    """Version exposée au LLM : tronque les résultats et renvoie toujours le nombre total de lignes."""
    rows = query(sql)
    return {"sql": sql, "n_rows": len(rows), "rows": rows[:max_rows], "truncated": len(rows) > max_rows}


@lru_cache(maxsize=1)
def schema_text() -> str:
    with connect() as con:
        out = []
        for (name, sql) in con.execute("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name"):
            n = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            out.append(f"-- {name} ({n} lignes)\n{sql};")
        meta = dict(con.execute("SELECT cle, valeur FROM meta").fetchall())
    return f"-- date_reference de la base : {meta.get('date_reference')}\n" + "\n\n".join(out)


def date_reference() -> str:
    return scalar("SELECT valeur FROM meta WHERE cle='date_reference'")


def ids_payload(ids: list[str]) -> dict:
    ids = sorted(set(ids))
    return {"count": len(ids), "ids": ids[:MAX_IDS_RETURNED], "ids_truncated": len(ids) > MAX_IDS_RETURNED}
