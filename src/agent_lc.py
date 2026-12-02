"""Agent de conformité, version LangChain (create_agent / LangGraph).

Même contrat que src/agent.run : renvoie un AgentResult dont la réponse se termine par une seule « Réponse courte ».
Ce qui est réutilisé tel quel depuis src/agent.py : route(), SYSTEM_PROMPT, finalize(), extract_short().
Ce que LangChain apporte : la boucle d'appel d'outils et l'exécution PARALLÈLE des outils d'un même tour [PERF].
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FTimeout

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from src import db
from src.agent import SYSTEM_PROMPT, AgentResult, OnEvent, QuotaLLMEpuise, emit, extract_short, finalize, motif_fin, route, route_event
from src.config import ABSTENTION, MAX_AGENT_STEPS, TIME_BUDGET_S
from src.lc_chat_model import ChatKitImpose
from src.tools.lc_tools import lc_tools

_POOL = ThreadPoolExecutor(max_workers=4)


def _abstention(motif: str) -> str:
    return f"{motif}\nRéponse courte: {ABSTENTION}"


def _texte(content) -> str:
    """Contenu d'un message LangChain (chaîne ou liste de blocs) -> texte."""
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content or [])  # [PY-1][PY-4]


def run(question: str, history: list[dict] | None = None, on_event: OnEvent = None) -> AgentResult:
    t0 = time.time()
    events: list[dict] = []
    fam = route(question)  # routage conservé : moins d'outils proposés = moins de tokens
    emit(on_event, events, **route_event(question, fam))
    try:
        date_ref = db.date_reference()
    except Exception:  # noqa: BLE001
        date_ref = "inconnue"
    inputs = {"messages": [*(history or []), {"role": "user", "content": question}]}
    # Garde-fou « nombre d'étapes » : chaque tour = 1 nœud modèle + 1 nœud outils.
    config = {"recursion_limit": 2 * MAX_AGENT_STEPS + 1}

    messages: list = []  # rempli au fil du flux : la trace reste disponible même si on coupe sur le temps
    etape = [0]

    def publier(msg) -> None:
        """Chaque message produit par le graphe devient un événement « llm » ou « tool » pour l'interface."""
        messages.append(msg)
        if isinstance(msg, AIMessage):
            etape[0] += 1
            emit(on_event, events, type="llm", step=etape[0], pensee=_texte(msg.content).strip(),
                 appels=[{"tool": c["name"], "args": c["args"]} for c in msg.tool_calls], conclut=not msg.tool_calls)
        elif isinstance(msg, ToolMessage):
            appel = next((c for m in messages if isinstance(m, AIMessage) for c in m.tool_calls
                          if c["id"] == msg.tool_call_id), {})
            emit(on_event, events, type="tool", step=etape[0], tool=msg.name, args=appel.get("args"),  # [PY-1]
                 output=_texte(msg.content)[:4000], s=(msg.artifact or {}).get("s"))

    def derouler(familles: set[str] | None) -> None:
        agent = create_agent(
            model=ChatKitImpose(t0=t0),  # passe par src/llm.chat (modèle imposé)
            tools=lc_tools(familles),
            system_prompt=SYSTEM_PROMPT.format(abst=ABSTENTION, date_ref=date_ref),
        )
        # stream_mode="updates" : un paquet par nœud exécuté (modèle, outils) -> affichage pas à pas
        for paquet in agent.stream(inputs, config, stream_mode="updates"):
            for maj in paquet.values():
                for msg in (maj.get("messages", []) if isinstance(maj, dict) else []):
                    publier(msg)

    def derouler_avec_repli() -> None:
        try:
            derouler(fam)
        except Exception as e:  # noqa: BLE001
            # Certains fournisseurs (ex. Groq) rejettent l'appel d'un outil hors routage : on recommence avec tous les outils, une fois.
            if "not in request.tools" not in str(e):
                raise
            fam.update({"interne", "externe", "reglementaire", "mixte"})
            messages.clear()
            etape[0] = 0
            emit(on_event, events, type="repli", outils=len(lc_tools(None)))
            derouler(None)

    try:
        # Garde-fou « temps » : LangGraph n'a pas de budget global, on coupe nous-mêmes à TIME_BUDGET_S.
        _POOL.submit(derouler_avec_repli).result(timeout=TIME_BUDGET_S)
        final = next((_texte(m.content) for m in reversed(messages) if isinstance(m, AIMessage) and not m.tool_calls), None)
        final = final or _abstention("Pas de conclusion du modèle.")
    except FTimeout:
        final = _abstention("Budget de temps dépassé avant d'avoir une réponse fiable.")
    except QuotaLLMEpuise:
        final = _abstention("Quota du fournisseur LLM atteint (limite de débit) : pas de réponse fiable.")
    except GraphRecursionError:
        final = _abstention("Nombre maximal d'étapes atteint sans conclusion fiable.")
    final = finalize(final)  # une seule « Réponse courte », en dernier
    emit(on_event, events, type="fin", court=extract_short(final), motif=motif_fin(final))

    # Trace « preuves » (même format que src/agent.py, pour l'app Streamlit et eval_local)
    snapshot = list(messages)
    trace = [{"step": e["step"], "tool": e["tool"], "args": e["args"], "output": e["output"], "s": e["s"]}
             for e in events if e["type"] == "tool"]  # [PY-4]
    ai = [m for m in snapshot if isinstance(m, AIMessage)]
    tokens = sum((m.usage_metadata or {}).get("total_tokens", 0) for m in ai)
    return AgentResult(final, extract_short(final), sorted(fam), trace, round(time.time() - t0, 2), tokens, len(ai), events)
