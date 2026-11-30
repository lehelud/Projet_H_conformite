"""Adaptateur LangChain -> passerelle LLM imposée (src/llm.py).

⚠️ Règle du jeu : TOUS les appels LLM passent par src/llm.chat. On n'utilise donc PAS ChatOpenAI / ChatAnthropic :
ce modèle de chat LangChain se contente de traduire les messages et d'appeler llm.chat.
Le jour J, seul src/llm.py change (fichier officiel) ; cet adaptateur reste identique.
"""
from __future__ import annotations

import time
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, convert_to_openai_messages
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

from src import llm


class ChatKitImpose(BaseChatModel):
    """Modèle de chat LangChain qui délègue chaque appel à src/llm.chat (modèle fixé par l'organisation)."""

    # [PY-3] Pydantic : default_factory, jamais une liste partagée entre instances
    tools: list[dict] = Field(default_factory=list)
    t0: float = Field(default_factory=time.time)  # début de la question : sert au budget de temps des attentes 429

    @property
    def _llm_type(self) -> str:
        return "kit-impose"

    def bind_tools(self, tools: Any, **kwargs: Any) -> ChatKitImpose:  # tool_choice etc. ignorés : llm.chat ne les gère pas
        return self.model_copy(update={"tools": [convert_to_openai_tool(t) for t in tools]})

    def _generate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                  run_manager: Any = None, **kwargs: Any) -> ChatResult:
        before = llm.usage().prompt_tokens, llm.usage().completion_tokens
        from src.agent import _chat  # import tardif : src.agent importe ce module à la demande
        # _chat = llm.chat + attente exponentielle sur erreur 429, sans dépasser TIME_BUDGET_S (repris de la boucle maison)
        r = _chat(convert_to_openai_messages(messages), self.tools or None, self.t0)  # format OpenAI = format de llm.py
        # Le compteur de src/llm.py est propre au thread ; LangGraph peut exécuter le modèle dans un autre thread.
        # On recopie donc la consommation de CET appel dans le message, puis agent_lc l'additionne.
        p_tok = llm.usage().prompt_tokens - before[0]
        c_tok = llm.usage().completion_tokens - before[1]
        msg = AIMessage(
            content=r.content or "",
            tool_calls=[{"id": c["id"], "name": c["name"], "args": c.get("arguments") or {}}  # [PY-1]
                        for c in r.tool_calls],  # [PY-4]
            usage_metadata={"input_tokens": p_tok, "output_tokens": c_tok, "total_tokens": p_tok + c_tok},
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])
