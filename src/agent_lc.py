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
from src.agent import SYSTEM_PROMPT, AgentResult, QuotaLLMEpuise, extract_short, finalize, route
from src.config import ABSTENTION, MAX_AGENT_STEPS, TIME_BUDGET_S
from src.lc_chat_model import ChatKitImpose
from src.tools.lc_tools import lc_tools

_POOL = ThreadPoolExecutor(max_workers=4)


def _abstention(motif: str) -> str:
    return f"{motif}\nRéponse courte: {ABSTENTION}"


def run(question: str, history: list[dict] | None = None) -> AgentResult:
    t0 = time.time()
    fam = route(question)  # routage conservé : moins d'outils proposés = moins de tokens
    try:
        date_ref = db.date_reference()
    except Exception:  # noqa: BLE001
        date_ref = "inconnue"
    inputs = {"messages": [*(history or []), {"role": "user", "content": question}]}
    # Garde-fou « nombre d'étapes » : chaque tour = 1 nœud modèle + 1 nœud outils.
    config = {"recursion_limit": 2 * MAX_AGENT_STEPS + 1}

    def invoke(familles: set[str] | None) -> dict:
        agent = create_agent(
            model=ChatKitImpose(t0=t0),  # passe par src/llm.chat (modèle imposé)
            tools=lc_tools(familles),
            system_prompt=SYSTEM_PROMPT.format(abst=ABSTENTION, date_ref=date_ref),
        )
        return agent.invoke(inputs, config)

    def invoke_avec_repli() -> dict:
        try:
            return invoke(fam)
        except Exception as e:  # noqa: BLE001
            # Certains fournisseurs (ex. Groq) rejettent l'appel d'un outil hors routage : on réessaie avec tous les outils, une fois.
            if "not in request.tools" not in str(e):
                raise
            fam.update({"interne", "externe", "reglementaire", "mixte"})
            return invoke(None)

    messages: list = []
    try:
        # Garde-fou « temps » : LangGraph n'a pas de budget global, on coupe nous-mêmes à TIME_BUDGET_S.
        state = _POOL.submit(invoke_avec_repli).result(timeout=TIME_BUDGET_S)
        messages = state.get("messages", [])  # [PY-1]
        final = next((m.content for m in reversed(messages) if isinstance(m, AIMessage) and not m.tool_calls), None)
        final = final or _abstention("Pas de conclusion du modèle.")
    except FTimeout:
        final = _abstention("Budget de temps dépassé avant d'avoir une réponse fiable.")
    except QuotaLLMEpuise:
        final = _abstention("Quota du fournisseur LLM atteint (limite de débit) : pas de réponse fiable.")
    except GraphRecursionError:
        final = _abstention("Nombre maximal d'étapes atteint sans conclusion fiable.")
    final = finalize(final if isinstance(final, str) else str(final))  # une seule « Réponse courte », en dernier

    # Trace « preuves » (même format que src/agent.py, pour l'app Streamlit et eval_local)
    calls = {c["id"]: c for m in messages if isinstance(m, AIMessage) for c in m.tool_calls}  # [PY-4]
    trace = [{"step": i, "tool": m.name, "args": calls.get(m.tool_call_id, {}).get("args"),  # [PY-1]
              "output": str(m.content)[:4000], "s": (m.artifact or {}).get("s")}
             for i, m in enumerate(x for x in messages if isinstance(x, ToolMessage))]
    ai = [m for m in messages if isinstance(m, AIMessage)]
    tokens = sum((m.usage_metadata or {}).get("total_tokens", 0) for m in ai)
    return AgentResult(final, extract_short(final), sorted(fam), trace, round(time.time() - t0, 2), tokens, len(ai))
