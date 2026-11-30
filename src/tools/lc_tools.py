"""Outils LangChain générés depuis src/tools/registry.py (source de vérité unique).

On ne réécrit PAS les outils : chaque StructuredTool reprend le nom, la description et le schéma JSON du registre,
et son exécution passe par registry.call. On garde ainsi, sans duplication :
  - les descriptions enrichies [BP-1..BP-6],
  - la conversion des arguments du LLM [PY-2] ("72" -> 72.0),
  - les erreurs renvoyées au LLM en {"error": …} et la troncature des sorties.
"""
from __future__ import annotations

import time

from langchain_core.tools import StructuredTool

from src.tools import registry


def _make(name: str) -> StructuredTool:
    schema = registry.TOOLS[name][0]["function"]

    def _run(**kwargs) -> tuple[str, dict]:
        t0 = time.time()
        out = registry.call(name, kwargs)  # [PY-2] conversion + validation centralisées
        return out, {"s": round(time.time() - t0, 2)}  # artefact : durée, pour la trace « preuves »

    return StructuredTool(
        name=name,                          # [BP-1] même nom que le registre
        description=schema["description"],  # [BP-2][BP-6] même description enrichie
        args_schema=schema["parameters"],    # [BP-3][BP-4][BP-5] schéma JSON tel quel (types, enum, descriptions)
        func=_run,
        response_format="content_and_artifact",
    )
    # [PY-5] Pas de décorateur @tool ici : le nom et la description viennent du registre, pas de __name__ / __doc__.
    # Si l'équipe écrit un jour ses outils avec @tool, et les entoure d'un décorateur maison, ce dernier DOIT
    # utiliser @functools.wraps — sinon LangChain lit le nom « wrapper » et la docstring de l'enveloppe.


def lc_tools(familles: set[str] | None = None) -> list[StructuredTool]:
    """Outils LangChain pour les familles routées (même filtrage que registry.schemas)."""
    return [_make(s["function"]["name"]) for s in registry.schemas(familles)]  # [PY-4]
