"""Évaluation locale : reproduit le barème du jeu (+1 / 0 / −¼) sur le jeu de dev.

    python -m eval.eval_local                       # tout le jeu de dev
    python -m eval.eval_local --ids int_01 reg_02   # quelques questions
    python -m eval.eval_local --famille interne
    python -m eval.eval_local --db /tmp/variante/mutuelle.db   # robustesse : autre base (anti-codage en dur)
    python -m eval.eval_local --export data/dev_set.jsonl      # régénère le dev_set avec les gold de la base courante

Hypothèses de notation (à recaler sur le README officiel le jour J) : ids notés par F1 ; une question piège
répondue par une abstention vaut +1 ; questions "live" non notées (affichées pour relecture).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FTimeout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUESTION_TIMEOUT_S = 180


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s).lower()).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9.,\- ]", " ", s).split())


def is_abstention(short: str) -> bool:
    n = norm(short)
    return any(k in n for k in ("je ne sais pas", "abstention", "impossible de repondre", "non determinable", "information non disponible"))


def parse_number(short: str) -> float | None:
    m = re.search(r"-?\d[\d\s ]*(?:[.,]\d+)?", short or "")
    return float(m.group().replace(" ", "").replace(" ", "").replace(",", ".")) if m else None


def f1(pred: set[str], gold: set[str]) -> float:
    if not pred and not gold:
        return 1.0
    tp = len(pred & gold)
    return 0.0 if tp == 0 else 2 * tp / (len(pred) + len(gold))


def judge_text(question: str, answer: str, gold: str, mots_cles: list[str]) -> bool:
    from src import llm

    if llm.BACKEND != "mock":
        r = llm.chat([{"role": "system", "content": "Tu es un correcteur strict. Réponds uniquement OUI ou NON."},
                      {"role": "user", "content": f"Question : {question}\nRéponse attendue : {gold}\nRéponse du candidat : {answer}\n"
                                                  "La réponse du candidat est-elle correcte et compatible avec la réponse attendue ?"}])
        return norm(r.content or "").startswith("oui")
    return all(norm(k) in norm(answer) for k in mots_cles)


def score(q: dict, short: str, full: str) -> float | None:
    t = q["type"]
    if t == "live":
        return None
    if is_abstention(short):
        return 1.0 if t == "abstention" else 0.0
    if t == "abstention":
        return -0.25
    g = q["gold"]
    if t == "nombre":
        v = parse_number(short)
        ok = v is not None and abs(v - float(g)) <= q.get("tol", 1e-9) + 1e-9
        return 1.0 if ok else -0.25
    if t == "ids":
        pred = set(re.findall(r"[A-Z]{1,2}\d{3,7}", short))
        s = f1(pred, set(g))
        return s if s > 0 else -0.25
    if t == "exact":
        return 1.0 if norm(g) in norm(short).replace(" ", "") else -0.25
    if t == "texte":
        return 1.0 if judge_text(q["question"], full, g, q.get("mots_cles", [])) else -0.25
    raise ValueError(t)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--famille")
    ap.add_argument("--db")
    ap.add_argument("--export")
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args()
    if args.db:
        os.environ["MUTUELLE_DB"] = str(Path(args.db).resolve())
    sys.path.insert(0, str(ROOT))
    from eval.questions import questions  # import après MUTUELLE_DB
    from src.agent import run

    qs = questions()
    for q in qs:
        q["gold"] = q["gold"]() if callable(q["gold"]) else q["gold"]
    if args.export:
        Path(args.export).write_text("\n".join(json.dumps(q, ensure_ascii=False, default=str) for q in qs) + "\n", encoding="utf-8")
        print(f"{len(qs)} questions exportées -> {args.export}")
        return
    if args.ids:
        qs = [q for q in qs if q["id"] in args.ids]
    if args.famille:
        qs = [q for q in qs if q["famille"] == args.famille]

    def one(q):
        with ThreadPoolExecutor(1) as ex:
            fut = ex.submit(run, q["question"])
            try:
                r = fut.result(timeout=QUESTION_TIMEOUT_S)
                return q, r.answer, r.short, r.latency_s, r.tokens, [t["tool"] for t in r.trace]
            except FTimeout:
                return q, "TIMEOUT", "", QUESTION_TIMEOUT_S, 0, []

    rows, t0 = [], time.time()
    with ThreadPoolExecutor(args.workers) as ex:
        for q, full, short, lat, tok, tools in ex.map(one, qs):
            s = 0.0 if full == "TIMEOUT" else score(q, short, full)
            rows.append({"id": q["id"], "famille": q["famille"], "type": q["type"], "score": s, "short": short, "gold": q["gold"],
                         "latency_s": lat, "tokens": tok, "tools": tools, "answer": full})
            print(f"{q['id']:7} {q['type']:10} score={s if s is not None else '  -  ':>5}  {lat:6.1f}s {tok:6d} tok | {short[:60]!r} (gold={str(q['gold'])[:40]})")
    noted = [r for r in rows if r["score"] is not None]
    total = sum(r["score"] for r in noted)
    print("\n== Score", round(total, 2), "/", len(noted), f"({100 * total / max(1, len(noted)):.1f} %)")
    for fam in sorted({r["famille"] for r in noted}):
        sub = [r["score"] for r in noted if r["famille"] == fam]
        print(f"   {fam:13} {sum(sub):6.2f} / {len(sub)}")
    print(f"   latence médiane {statistics.median([r['latency_s'] for r in rows]):.1f} s | tokens totaux {sum(r['tokens'] for r in rows)} | durée {time.time() - t0:.0f} s")
    out = ROOT / "eval" / "reports" / f"eval_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"total": total, "n": len(noted), "rows": rows}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("Rapport :", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
