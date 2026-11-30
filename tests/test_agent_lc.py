"""Tests de la version LangChain de l'agent (sans réseau ni LLM : llm.chat est simulé)."""
import pytest

pytest.importorskip("langchain")

from src import agent_lc, llm  # noqa: E402
from src.agent import extract_short  # noqa: E402
from src.tools import lc_tools, registry  # noqa: E402


def test_outils_langchain_identiques_au_registre():
    """Une seule source de vérité : mêmes noms, mêmes descriptions, mêmes schémas."""
    tools = lc_tools.lc_tools()
    assert [t.name for t in tools] == [s["function"]["name"] for s in registry.schemas()]
    rc = next(t for t in tools if t.name == "run_check")
    assert "enum" in rc.args_schema["properties"]["name"]


def test_boucle_langchain_passe_par_llm_chat(monkeypatch):
    """Le LLM simulé appelle run_check avec heures en TEXTE, puis conclut : boucle, conversion et format vérifiés."""
    seen_tools: list[int] = []
    calls = iter([
        llm.LLMResponse(None, [{"id": "1", "name": "run_check",
                                "arguments": {"name": "violations_hors_delai", "params": {"heures": "72"}}}]),
        llm.LLMResponse("Méthode : run_check.\nRéponse courte: 3"),
    ])

    def fake_chat(messages, tools=None):
        seen_tools.append(len(tools or []))
        assert messages[0]["role"] == "system"
        return next(calls)

    monkeypatch.setattr(llm, "chat", fake_chat)
    r = agent_lc.run("Combien de violations ont été notifiées à la CNIL hors délai ?")
    assert r.trace[0]["tool"] == "run_check" and '"error"' not in r.trace[0]["output"]
    assert extract_short(r.answer) == "3" and r.llm_calls == 2 and seen_tools[0] > 0


def test_pas_de_conclusion_donne_une_abstention(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda messages, tools=None: llm.LLMResponse("Je ne trouve pas."))
    r = agent_lc.run("Question sans réponse ?")
    assert r.answer.strip().splitlines()[-1].startswith("Réponse courte:")
