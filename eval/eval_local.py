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


def judge_text(question: str, answer: str, gold: str, mots_cles: list[str]) -> tuple[bool, str]:
    """Réponse rédigée : juge LLM strict (OUI/NON) ; sans LLM, tous les mots-clés attendus doivent être présents."""
    from src import llm

    if llm.BACKEND != "mock":
        r = llm.chat([{"role": "system", "content": "Tu es un correcteur strict. Réponds uniquement OUI ou NON."},
                      {"role": "user", "content": f"Question : {question}\nRéponse attendue : {gold}\nRéponse du candidat : {answer}\n"
                                                  "La réponse du candidat est-elle correcte et compatible avec la réponse attendue ?"}])
        verdict = norm(r.content or "")
        return verdict.startswith("oui"), f"juge LLM (correcteur strict) : « {(r.content or '').strip()[:20]} »"
    manquants = [k for k in mots_cles if norm(k) not in norm(answer)]
    if not mots_cles:
        return False, "pas de juge LLM (mode mock) ni de mots-clés attendus : impossible de valider"
    if manquants:
        return False, "mode sans LLM : mots-clés attendus absents de la réponse : " + ", ".join(f"« {k} »" for k in manquants)
    return True, "mode sans LLM : tous les mots-clés attendus sont présents (" + ", ".join(f"« {k} »" for k in mots_cles) + ")"


TYPES = {
    "nombre": "un nombre, comparé à la valeur attendue (à la tolérance près)",
    "ids": "une liste d'identifiants, notée par le F1 (précision × rappel)",
    "exact": "une valeur exacte (SIREN, code…), comparée après normalisation",
    "texte": "une réponse rédigée, jugée sur le fond",
    "abstention": "une question piège : la bonne réponse est de s'abstenir",
    "live": "une question qui dépend d'une API en direct : non notée automatiquement",
    "libre": "une question libre sans réponse attendue : seules la forme et les preuves sont vérifiées",
}


def _etape(titre: str, ok: bool | None, detail: str) -> dict:
    return {"etape": titre, "ok": ok, "detail": detail}


def explain(q: dict, short: str, full: str, tools: list[str] | None = None) -> dict:
    """Vérifie une réponse et EXPLIQUE chaque étape. La note renvoyée est celle du barème (source unique : score())."""
    t, etapes = q["type"], []
    a_ligne = bool(re.search(r"r[ée]ponse\s+courte\s*:", full or "", re.IGNORECASE))
    etapes.append(_etape("1. Format", a_ligne and bool(short),
                         f"la réponse se termine par « Réponse courte: … » ; valeur lue : « {short} »" if a_ligne and short
                         else "pas de ligne « Réponse courte: … » exploitable : le correcteur ne lit rien"))
    if tools is not None:
        etapes.append(_etape("2. Preuves", bool(tools) or t == "abstention",
                             f"{len(tools)} appel(s) d'outil : " + ", ".join(dict.fromkeys(tools)) if tools
                             else "aucun outil appelé : la réponse ne repose sur aucune donnée vérifiée"))
    attendu = q.get("gold")
    origine = q.get("origine_gold") or ("fournie par l'utilisateur" if q.get("libre") else "valeur du jeu de dev")
    etapes.append(_etape("3. Réponse attendue", None,
                         f"type : {TYPES.get(t, t)}" + ("" if t in ("abstention", "live", "libre") else f" ; attendu : « {str(attendu)[:200]} » ({origine})")
                         + (f" ; {q['notes']}" if q.get("notes") else "") + (f" ; source : {q['source']}" if q.get("source") else "")))

    def fin(points: float | None, ok: bool | None, detail: str, verdict: str) -> dict:
        etapes.append(_etape("4. Comparaison", ok, detail))
        etapes.append(_etape("5. Verdict", ok, verdict))
        return {"points": points, "etapes": etapes}

    abst = is_abstention(short)
    if t == "libre":
        return fin(None, None, "aucune réponse attendue fournie" + (" ; le bot s'est abstenu" if abst else ""),
                   "non notée : indiquez la réponse attendue pour obtenir un verdict au barème")
    if t == "live":
        return fin(None, None, "dépend d'une source publique interrogée en direct : la réponse change avec le temps",
                   "non notée : à relire à la main avec les preuves")
    if abst:
        if t == "abstention":
            return fin(1.0, True, "le bot s'est abstenu, ce qui est attendu sur cette question piège",
                       "+1 : bon réflexe, mieux vaut s'abstenir qu'inventer")
        return fin(0.0, None, "le bot s'est abstenu alors qu'une réponse existait",
                   "0 : pas de pénalité, mais un point manqué (outil manquant, routage, budget de temps ?)")
    if t == "abstention":
        return fin(-0.25, False, "le bot a répondu alors que la question est un piège (donnée absente, homonymes, article inexistant)",
                   "−0,25 : réponse inventée ou non départagée, il fallait s'abstenir")
    g = attendu
    if t == "nombre":
        v, tol = parse_number(short), q.get("tol", 1e-9)
        if v is None:
            return fin(-0.25, False, "aucun nombre lisible dans la réponse courte", "−0,25 : réponse fausse")
        ecart = abs(v - float(g))
        ok = ecart <= tol + 1e-9
        return fin(1.0 if ok else -0.25, ok,
                   f"nombre lu {v:g} ; attendu {float(g):g} ; écart {ecart:g} " + ("≤" if ok else ">")
                   + f" tolérance {tol:g}" if tol >= 1e-6 else f"nombre lu {v:g} ; attendu {float(g):g} ; "
                   + ("identiques" if ok else f"écart {ecart:g}, aucune tolérance"),
                   "+1 : valeur exacte" if ok else "−0,25 : valeur différente de l'attendu")
    if t == "ids":
        pred, gold = set(re.findall(r"[A-Z]{1,2}\d{3,7}", short)), set(g)
        tp, fp, fn = pred & gold, pred - gold, gold - pred
        p = len(tp) / len(pred) if pred else 0.0
        r_ = len(tp) / len(gold) if gold else 0.0
        s = f1(pred, gold)
        detail = (f"{len(pred)} identifiant(s) lus, {len(gold)} attendus : {len(tp)} justes, {len(fp)} en trop, {len(fn)} oubliés ; "
                  f"précision {p:.2f}, rappel {r_:.2f}, F1 {s:.2f}"
                  + (f" ; en trop : {', '.join(sorted(fp)[:5])}" if fp else "") + (f" ; oubliés : {', '.join(sorted(fn)[:5])}" if fn else ""))
        return fin(s if s > 0 else -0.25, s == 1.0 if s > 0 else False, detail,
                   f"+{s:.2f} : crédit partiel au F1" if 0 < s < 1 else ("+1 : liste exacte" if s == 1 else "−0,25 : aucun identifiant juste"))
    if t == "exact":
        ok = norm(g) in norm(short).replace(" ", "")
        return fin(1.0 if ok else -0.25, ok, f"« {g} » " + ("trouvé" if ok else "absent") + " dans la réponse courte normalisée",
                   "+1 : valeur exacte" if ok else "−0,25 : valeur différente")
    if t == "texte":
        ok, comment = judge_text(q["question"], full, g, q.get("mots_cles", []))
        return fin(1.0 if ok else -0.25, ok, comment, "+1 : réponse correcte sur le fond" if ok else "−0,25 : réponse jugée incorrecte")
    raise ValueError(t)


def score(q: dict, short: str, full: str) -> float | None:
    return explain(q, short, full)["points"]


def origine_gold(fn, famille: str = "") -> str:
    """Comment la réponse attendue est calculée : le code de la fonction gold (lu dans eval/questions.py)."""
    import inspect

    try:
        src = " ".join(inspect.getsource(fn).split())
    except (OSError, TypeError):
        return "valeur du jeu de dev"
    m = re.search(r"lambda:\s*(.+?)(?:,\s*(?:tol|notes|mots_cles|source)=|\),?\s*$)", src)
    code = m.group(1).strip() if m else src
    if code.startswith(('"', "'")) or re.fullmatch(r"-?\d+(\.\d+)?", code):
        if famille == "reglementaire":
            return "valeur fixe du jeu de dev : texte réglementaire stable"
        return "valeur fixe du jeu de dev : référentiel public (FINESS) stable"
    return f"recalculée sur la base courante par : {code}"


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
