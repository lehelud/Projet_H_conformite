"""Agent de conformité : routage -> boucle d'outils -> réponse sourcée terminée par « Réponse courte: … ».

Leviers de score (à régler par le DS agent & évaluation, mesurés avec eval/eval_local.py) :
  1. ROUTAGE      : ne proposer que les outils utiles -> moins de tokens, moins d'erreurs.
  2. PROMPT       : règles d'abstention (−¼ si faux, 0 si abstention), format de réponse courte.
  3. BUDGET       : 180 s max par question ; on coupe à TIME_BUDGET_S et on s'abstient proprement.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import dataclass, field

from src import db, llm
from src.config import ABSTENTION, MAX_AGENT_STEPS, TIME_BUDGET_S
from src.tools import registry

SYSTEM_PROMPT = """Tu es l'assistant conformité d'une mutuelle santé française. Tu réponds en français, preuves à l'appui.

RÈGLES ABSOLUES
1. Chaque chiffre vient d'un OUTIL (SQL, contrôle qualité, API publique). Jamais de mémoire, jamais estimé.
2. Chaque affirmation réglementaire cite sa source précise : texte + article (ex. « RGPD, art. 33 »). Si l'article vient
   d'une fiche repère ("officiel": false), dis-le.
3. Barème : bonne réponse +1, abstention 0, réponse fausse −0,25. Si les données ne permettent pas de répondre
   (question hors périmètre, donnée absente de la base, API en erreur, homonymes non départagés, référentiel
   ambigu), ABSTIENS-TOI : « Réponse courte: {abst} ».
4. Méfie-toi des pièges : homonymes d'entreprises (vérifie le SIREN), référentiels pas à jour (FINESS vs Sirene :
   un établissement peut être fermé), doublons, NULL, dates incohérentes, période demandée.
5. La « date du jour » pour la base interne est la date_reference de la table meta ({date_ref}).
6. Sois économe : outils par lot (verifier_prestataires, finess_lookup avec une liste), COUNT(*) plutôt que lister.

MÉTHODE
- Interne : describe_schema si besoin -> run_check (16 contrôles prêts) ou sql_query. Lis les seuils dans regles_metier
  sauf si la question en donne un.
- Externe : finess_lookup / sirene_search / bodacc_procedures / gels_avoirs_check.
- Réglementaire : reg_search puis reg_article pour le texte exact.
- Mixte : chiffre interne + vérification en ligne + règle applicable, dans cet ordre.

FORMAT DE SORTIE (obligatoire)
Quelques lignes : la réponse, la méthode (outil / requête), les sources (articles, URL d'API, date d'interrogation).
Dernière ligne, exactement : « Réponse courte: <valeur> »
- nombre : le nombre seul (ex. « Réponse courte: 42 », décimales avec un point, sans unité sauf si demandée)
- liste d'identifiants : séparés par des virgules (ex. « Réponse courte: ID_1, ID_2 »)
- texte : une phrase courte
- abstention : « Réponse courte: {abst} »
"""

ROUTES = {
    "reglementaire": ["rgpd", "cnil", "article", "code de la mutualite", "lcb", "blanchiment", "tracfin", "delai legal",
                      "conservation", "loi", "texte", "obligation", "resiliation infra", "droit d'acces", "dpo", "amende",
                      "contrat responsable", "code monetaire", "securite sociale", "prescription", "que dit"],
    "externe": ["siren", "siret", "finess", "sirene", "bodacc", "liquidation", "redressement", "sauvegarde", "gel",
                "registre", "entreprise", "etablissement", "ferme", "procedure collective", "annuaire"],
    "interne": ["combien", "nombre", "liste", "contrat", "assure", "sinistre", "justificatif", "nir", "preleve",
                "alerte", "montant", "base", "doublon", "violation", "operation", "especes", "taux", "total"],
}


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()


def route(question: str) -> set[str]:
    q = _norm(question)
    fam = {f for f, kws in ROUTES.items() if any(k in q for k in kws)}
    if len(fam) >= 2:
        fam.add("mixte")
    return fam or {"interne", "externe", "reglementaire", "mixte"}


@dataclass
class AgentResult:
    answer: str
    short: str
    familles: list[str]
    trace: list[dict] = field(default_factory=list)
    latency_s: float = 0.0
    tokens: int = 0
    llm_calls: int = 0


def extract_short(text: str) -> str:
    m = re.findall(r"R[ée]ponse courte\s*:\s*(.+)", text or "")
    return m[-1].strip() if m else ""


def run(question: str, history: list[dict] | None = None) -> AgentResult:
    t0 = time.time()
    llm.reset_usage()
    fam = route(question)
    tools = registry.schemas(fam)
    try:
        date_ref = db.date_reference()
    except Exception:  # noqa: BLE001
        date_ref = "inconnue"
    messages = [{"role": "system", "content": SYSTEM_PROMPT.format(abst=ABSTENTION, date_ref=date_ref)},
                *(history or []), {"role": "user", "content": question}]
    trace: list[dict] = []
    final = None
    for step in range(MAX_AGENT_STEPS):
        if time.time() - t0 > TIME_BUDGET_S:
            final = f"Budget de temps dépassé avant d'avoir une réponse fiable.\nRéponse courte: {ABSTENTION}"
            break
        resp = llm.chat(messages, tools)
        if not resp.tool_calls:
            final = resp.content or ""
            break
        messages.append({"role": "assistant", "content": resp.content or "",
                         "tool_calls": [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}} for c in resp.tool_calls]})
        for c in resp.tool_calls:
            ts = time.time()
            out = registry.call(c["name"], c["arguments"])
            trace.append({"step": step, "tool": c["name"], "args": c["arguments"], "output": out[:4000], "s": round(time.time() - ts, 2)})
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
    if final is None:
        final = f"Nombre maximal d'étapes atteint sans conclusion fiable.\nRéponse courte: {ABSTENTION}"
    if not extract_short(final):  # filet de sécurité : le format est obligatoire
        final = final.rstrip() + f"\nRéponse courte: {ABSTENTION}"
    u = llm.usage()
    return AgentResult(final, extract_short(final), sorted(fam), trace, round(time.time() - t0, 2), u.total, u.calls)
