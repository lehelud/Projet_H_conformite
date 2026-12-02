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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from src import db, llm
from src.config import ABSTENTION, AGENT_BACKEND, MAX_AGENT_STEPS, TIME_BUDGET_S
from src.tools import registry

SYSTEM_PROMPT = """Tu es l'assistant conformité d'une mutuelle santé française. Tu réponds en français, preuves à l'appui.

RÈGLES ABSOLUES
1. Chaque chiffre vient d'un OUTIL (SQL, contrôle qualité, API publique). Jamais de mémoire, jamais estimé.
2. Chaque affirmation réglementaire cite sa source précise : texte + article (ex. « RGPD, art. 33 »). Si l'article vient
   d'une fiche repère ("officiel": false), dis-le. Ne cite QUE des articles renvoyés par un outil dans cette conversation
   (outils réglementaires s'ils te sont proposés, champ « source » de regles_metier) et ne leur prête AUCUN contenu que
   l'outil n'a pas renvoyé ; sinon, n'en cite pas.
3. Barème : bonne réponse +1, abstention 0, réponse fausse −0,25. Si les données ne permettent pas de répondre
   (question hors périmètre, donnée absente de la base, API en erreur, homonymes non départagés, référentiel
   ambigu), ABSTIENS-TOI : « Réponse courte: {abst} ».
4. Méfie-toi des pièges : homonymes d'entreprises (vérifie le SIREN), référentiels pas à jour (FINESS vs Sirene :
   un établissement peut être fermé), doublons, NULL, dates incohérentes, période demandée. Les entreprises clientes
   de la base interne ont des SIREN FICTIFS (commençant par 9) : ne jamais les chercher dans Sirene ou BODACC.
5. La « date du jour » pour la base interne est la date_reference de la table meta ({date_ref}).
6. Sois économe : outils par lot (verifier_prestataires, finess_lookup avec une liste), COUNT(*) plutôt que lister.
7. N'appelle QUE les outils qui te sont proposés dans cette requête.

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


def route_explain(question: str) -> dict[str, list[str]]:
    """Pour chaque famille reconnue, les mots-clés de la question qui l'ont déclenchée (vide = aucune famille)."""
    q = _norm(question)
    return {f: hits for f, kws in ROUTES.items() if (hits := [k for k in kws if k in q])}


def route(question: str) -> set[str]:
    fam = set(route_explain(question))
    if len(fam) >= 2:
        fam.add("mixte")
    return fam or {"interne", "externe", "reglementaire", "mixte"}


# --------------------------------------------------------------------------------------- événements de la boucle
# L'agent publie un événement à chaque étape pour que l'interface affiche la boucle en direct :
#   route  : familles retenues, mots-clés déclencheurs, outils proposés au LLM
#   llm    : décision du LLM à l'étape n (outils appelés avec leurs arguments, ou rédaction de la réponse)
#   tool   : résultat d'un outil (durée, sortie tronquée)
#   repli  : le fournisseur a refusé un outil hors routage -> tous les outils sont proposés
#   fin    : motif de fin (reponse, budget, etapes, quota)
OnEvent = Callable[[dict], None] | None


def emit(on_event: OnEvent, events: list[dict], **ev) -> None:
    """Enregistre l'événement et le transmet à l'interface ; une erreur d'affichage ne casse jamais l'agent."""
    events.append(ev)
    if on_event:
        try:
            on_event(ev)
        except Exception:  # noqa: BLE001
            pass


def motif_fin(final: str) -> str:
    """Pourquoi la boucle s'est arrêtée (affiché dans l'interface)."""
    for motif, marque in (("budget", "Budget de temps"), ("etapes", "Nombre maximal d'étapes"), ("quota", "Quota du fournisseur")):
        if marque in final:
            return motif
    return "reponse"


def route_event(question: str, fam: set[str]) -> dict:
    raisons = route_explain(question)
    return {"type": "route", "familles": sorted(fam), "raisons": raisons, "defaut": not raisons,
            "outils": [s["function"]["name"] for s in registry.schemas(fam)]}


@dataclass
class AgentResult:
    answer: str
    short: str
    familles: list[str]
    trace: list[dict] = field(default_factory=list)
    latency_s: float = 0.0
    tokens: int = 0
    llm_calls: int = 0
    events: list[dict] = field(default_factory=list)  # déroulé de la boucle, pour l'affichage


_UNI_SPACES = dict.fromkeys(map(ord, "       "), " ")
_UNI_DASHES = dict.fromkeys(map(ord, "‐‑"), "-")
# Tolère gras Markdown, espaces insécables (déjà normalisées), espace avant « : » à la française.
_SHORT_RE = re.compile(r"^[\s>*_#-]*R[ée]ponse\s+courte\s*[*_]*\s*:\s*[*_]*\s*(.+?)\s*[*_]*\s*$", re.IGNORECASE | re.MULTILINE)


def normalize_text(text: str) -> str:
    """NFC + espaces/tirets insécables -> ASCII : certains modèles (ex. gpt-oss) en produisent, ce qui casse le format."""
    return unicodedata.normalize("NFC", text or "").translate(_UNI_SPACES).translate(_UNI_DASHES)


def extract_short(text: str) -> str:
    m = _SHORT_RE.findall(normalize_text(text))
    return m[-1].strip() if m else ""


def finalize(text: str) -> str:
    """Garantit UNE seule ligne « Réponse courte: … », en dernière position, au format canonique."""
    text = normalize_text(text)
    short = extract_short(text) or ABSTENTION
    body = _SHORT_RE.sub("", text).rstrip()
    return f"{body}\nRéponse courte: {short}" if body else f"Réponse courte: {short}"


class QuotaLLMEpuise(RuntimeError):
    """Le fournisseur LLM limite le débit (429) et le budget de temps ne permet plus d'attendre."""


def _is_rate_limit(e: Exception) -> bool:
    s = str(e).lower()
    return getattr(e, "status_code", None) == 429 or "rate limit" in s or "rate_limit" in s or "error code: 429" in s


def _retry_after(e: Exception) -> float | None:
    try:
        return float(e.response.headers.get("retry-after"))  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return None


def _chat(messages: list[dict], tools: list[dict], t0: float) -> object:
    """llm.chat avec attente exponentielle sur 429, sans jamais dépasser TIME_BUDGET_S."""
    attempt = 0
    while True:
        try:
            return llm.chat(messages, tools)
        except Exception as e:  # noqa: BLE001
            if not _is_rate_limit(e):
                raise
            wait = min(_retry_after(e) or 2.0 * 2**attempt, 30.0)
            if time.time() - t0 + wait > TIME_BUDGET_S - 5:
                raise QuotaLLMEpuise(str(e)[:200]) from e
            time.sleep(wait)
            attempt += 1


def _run_tool(c: dict) -> tuple[str, float]:
    """Exécute un appel d'outil demandé par le LLM et mesure sa durée (utilisé en parallèle par run)."""
    ts = time.time()
    return registry.call(c["name"], c.get("arguments")), round(time.time() - ts, 2)  # [PY-1] .get


def run(question: str, history: list[dict] | None = None, on_event: OnEvent = None) -> AgentResult:
    if AGENT_BACKEND == "langchain":
        from src import agent_lc  # import tardif : agent_lc réutilise route(), SYSTEM_PROMPT et finalize() de ce module

        return agent_lc.run(question, history, on_event)
    t0 = time.time()
    llm.reset_usage()
    events: list[dict] = []
    fam = route(question)
    tools = registry.schemas(fam)
    emit(on_event, events, **route_event(question, fam))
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
        try:
            try:
                resp = _chat(messages, tools, t0)
            except QuotaLLMEpuise:
                raise
            except Exception as e:  # noqa: BLE001
                # Certains fournisseurs (ex. Groq) rejettent l'appel d'un outil hors routage : on élargit à tous les outils, une fois.
                if "not in request.tools" not in str(e) or len(tools) == len(registry.schemas()):
                    raise
                fam = {"interne", "externe", "reglementaire", "mixte"}
                tools = registry.schemas()
                emit(on_event, events, type="repli", outils=len(tools))
                resp = _chat(messages, tools, t0)
        except QuotaLLMEpuise:
            final = f"Quota du fournisseur LLM atteint (limite de débit) : pas de réponse fiable.\nRéponse courte: {ABSTENTION}"
            break
        emit(on_event, events, type="llm", step=step + 1, pensee=(resp.content or "").strip(),
             appels=[{"tool": c["name"], "args": c["arguments"]} for c in resp.tool_calls], conclut=not resp.tool_calls)
        if not resp.tool_calls:
            final = resp.content or ""
            break
        messages.append({"role": "assistant", "content": resp.content or "",
                         "tool_calls": [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}} for c in resp.tool_calls]})
        # [PERF] Les outils demandés dans un même tour sont indépendants : on les lance en parallèle.
        # ex.map rend les résultats dans l'ordre d'appel (comme asyncio.gather) ; durée du tour = l'outil le plus lent.
        with ThreadPoolExecutor(max_workers=min(4, len(resp.tool_calls))) as ex:
            results = list(ex.map(_run_tool, resp.tool_calls))
        for c, (out, duree) in zip(resp.tool_calls, results, strict=True):
            trace.append({"step": step, "tool": c["name"], "args": c["arguments"], "output": out[:4000], "s": duree})
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
            emit(on_event, events, type="tool", step=step + 1, tool=c["name"], args=c["arguments"], output=out[:4000], s=duree)
    if final is None:
        final = f"Nombre maximal d'étapes atteint sans conclusion fiable.\nRéponse courte: {ABSTENTION}"
    final = finalize(final)  # filet de sécurité : une seule ligne « Réponse courte », canonique, en dernier
    emit(on_event, events, type="fin", court=extract_short(final), motif=motif_fin(final))
    u = llm.usage()
    return AgentResult(final, extract_short(final), sorted(fam), trace, round(time.time() - t0, 2), u.total, u.calls, events)
