"""Recherche dans le corpus réglementaire (RGPD, LCB-FT / Code monétaire et financier, Code de la mutualité,
Code de la sécurité sociale...). BM25 pur Python : zéro dépendance, rapide, déterministe.

Le corpus est construit par scripts/build_corpus.py -> data/enrichi/corpus_reglementaire.jsonl
Une ligne = un article : {"code", "num", "titre", "texte", "url", "en_vigueur_depuis", "source", "officiel"}
"officiel": false signale une fiche repère (paraphrase) : à citer avec prudence, jamais comme texte de loi.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from functools import lru_cache

from src.config import CORPUS_PATH

_STOP = set("le la les de des du un une et en au aux a à l d est sont par pour sur dans ou que qui ne pas ce cette ses son sa leur leurs il elle être été tout toute tous lors".split())


def _tok(s: str) -> list[str]:
    s = unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()
    return [t for t in re.findall(r"[a-z0-9]+(?:-[0-9]+)*", s) if t not in _STOP and len(t) > 1]


@lru_cache(maxsize=1)
def _index():
    docs = [json.loads(l) for l in CORPUS_PATH.read_text(encoding="utf-8").splitlines() if l.strip()] if CORPUS_PATH.exists() else []
    toks = [_tok(f"{d['code']} article {d['num']} {d.get('titre', '')} {d['texte']}") for d in docs]
    df = Counter(t for ts in toks for t in set(ts))
    avg = sum(map(len, toks)) / max(1, len(toks))
    return docs, [Counter(t) for t in toks], [len(t) for t in toks], df, avg


def search(query: str, k: int = 5, code: str | None = None) -> dict:
    docs, tfs, lens, df, avg = _index()
    if not docs:
        return {"error": f"Corpus absent ({CORPUS_PATH}). Lancer : python scripts/build_corpus.py"}
    q, n, k1, b = _tok(query), len(docs), 1.5, 0.75
    scores = []
    for i, tf in enumerate(tfs):
        if code and code.lower() not in docs[i]["code"].lower():
            continue
        s = sum(math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * lens[i] / avg)) for t in q if t in tf)
        if s > 0:
            scores.append((s, i))
    scores.sort(reverse=True)
    hits = []
    for s, i in scores[:k]:
        d = docs[i]
        hits.append({"score": round(s, 2), "code": d["code"], "num": d["num"], "officiel": d.get("officiel", True),
                     "en_vigueur_depuis": d.get("en_vigueur_depuis"), "url": d.get("url"), "extrait": d["texte"][:1200]})
    return {"query": query, "resultats": hits}


def get_article(code: str, num: str) -> dict:
    """Texte intégral d'un article (ex. code='Code de la mutualité', num='L221-10')."""
    docs = _index()[0]
    num_n = num.upper().replace(" ", "").replace(".", "").replace("ART", "")
    for d in docs:
        if code.lower()[:12] in d["code"].lower() and d["num"].upper().replace(".", "") == num_n:
            return d
    return {"error": f"Article {num} introuvable dans « {code} » (corpus local). Ne pas inventer son contenu."}


def list_codes() -> dict:
    return dict(Counter(d["code"] for d in _index()[0]))
