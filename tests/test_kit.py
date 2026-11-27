"""Tests rapides (sans LLM ni réseau) : python -m pytest -q"""
from __future__ import annotations

import os

os.environ.setdefault("LLM_BACKEND", "mock")

from src import db, llm  # noqa: E402
from src.agent import extract_short, finalize, route, run  # noqa: E402
from src.qdd import checks  # noqa: E402
from src.tools import finess, registry, reglementaire  # noqa: E402


def test_nir():
    assert checks.nir_valide("255081416802538", "F")[0] is True  # NIR fictif classique (clé 38)
    assert checks.nir_valide("255081416802539", "F") == (False, "cle")
    assert checks.nir_valide("255081416802538", "M") == (False, "sexe_incoherent")
    assert checks.nir_valide("25508141680253", "F") == (False, "longueur")


def test_sql_read_only():
    try:
        db.query("DELETE FROM assures")
        raise AssertionError("écriture non bloquée")
    except ValueError:
        pass


def test_all_checks_run():
    for name in ["nir_invalides", "contrats_resilies_preleves", "sinistres_sans_justificatif", "finess_inconnus",
                 "violations_hors_delai", "alertes_en_retard", "operations_especes", "soins_hors_garantie"]:
        r = checks.run_check(name)
        assert "count" in r and r["count"] >= 0, name


def test_finess_reel():
    r = finess.finess_lookup(["750150146", "000000000"])
    assert r["trouves"]["750150146"]["siren"] == "775672165"
    assert r["inconnus"] == ["000000000"]


def test_corpus():
    hits = reglementaire.search("notification violation autorité de contrôle 72 heures")["resultats"]
    assert hits and hits[0]["code"] == "RGPD" and hits[0]["num"] == "33"
    assert "participation forfaitaire" in reglementaire.get_article("Code de la sécurité sociale", "L871-1")["texte"]


def test_router():
    assert "reglementaire" in route("Quel délai pour notifier la CNIL ?")
    assert {"interne", "externe"} <= route("Combien de sinistres chez des prestataires FINESS en liquidation ?")


def test_registry_schemas_are_valid():
    for s in registry.schemas():
        assert s["function"]["name"] in registry.TOOLS


def test_agent_loop_with_scripted_llm(monkeypatch):
    """Simule un LLM qui appelle un outil puis conclut : vérifie la boucle et le format."""
    calls = iter([
        llm.LLMResponse(None, [{"id": "1", "name": "run_check", "arguments": {"name": "contrats_resilies_preleves"}}]),
        llm.LLMResponse("Méthode : run_check.\nRéponse courte: 11"),
    ])
    monkeypatch.setattr(llm, "chat", lambda messages, tools=None: next(calls))
    r = run("Combien de contrats résiliés sont encore prélevés ?")
    assert r.trace[0]["tool"] == "run_check" and extract_short(r.answer) == "11"


def test_agent_widens_tools_when_provider_rejects_unrouted_tool(monkeypatch):
    """Groq : 400 « attempted to call tool 'reg_search' which was not in request.tools » -> on réessaie avec tous les outils."""
    seen: list[int] = []

    def fake_chat(messages, tools=None):
        seen.append(len(tools or []))
        if len(seen) == 1:
            raise RuntimeError("Error code: 400 - attempted to call tool 'reg_search' which was not in request.tools")
        return llm.LLMResponse("Méthode : SQL.\nRéponse courte: 11")

    monkeypatch.setattr(llm, "chat", fake_chat)
    r = run("Combien de contrats résiliés sont encore prélevés ?")
    assert extract_short(r.answer) == "11"
    assert seen[0] < seen[1] == len(registry.schemas())


class _Fake429(Exception):
    status_code = 429


def test_agent_waits_on_rate_limit_then_answers(monkeypatch):
    from src import agent

    calls = iter([_Fake429("Rate limit reached"), llm.LLMResponse("Méthode : SQL.\nRéponse courte: 11")])

    def fake_chat(messages, tools=None):
        x = next(calls)
        if isinstance(x, Exception):
            raise x
        return x

    slept: list[float] = []
    monkeypatch.setattr(llm, "chat", fake_chat)
    monkeypatch.setattr(agent.time, "sleep", slept.append)
    assert extract_short(run("Combien de contrats résiliés sont encore prélevés ?").answer) == "11"
    assert slept == [2.0]


def test_agent_abstains_when_rate_limit_outlasts_budget(monkeypatch):
    from src import agent

    def always_429(messages, tools=None):
        raise _Fake429("Rate limit reached")

    monkeypatch.setattr(llm, "chat", always_429)
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)
    monkeypatch.setattr(agent, "TIME_BUDGET_S", 6)
    r = run("Combien de contrats résiliés sont encore prélevés ?")
    assert "Quota" in r.answer and r.short == "Je ne sais pas"


def test_team_bot_always_ends_with_short_answer():
    import team_bot

    assert "Réponse courte:" in team_bot.answer("test")


def test_short_answer_unicode_spaces_and_markdown():
    """gpt-oss produit des espaces insécables / du gras : la ligne doit être reconnue, unique et canonique."""
    for raw in ["Réponse\u00a0courte: 11 contrats, 1400.08 €",
                "R\u00e9ponse courte\u202f: 11 contrats, 1400.08 €",
                "Re\u0301ponse courte: 11 contrats, 1400.08 €",
                "**Réponse courte :** 11 contrats, 1400.08 €"]:
        out = finalize("Méthode : SQL.\n" + raw)
        assert out.splitlines()[-1] == "Réponse courte: 11 contrats, 1400.08 €", (raw, out)
        assert out.count("Réponse courte") == 1
    assert finalize("pas de ligne").splitlines()[-1] == "Réponse courte: Je ne sais pas"
    assert extract_short("Réponse courte: 3\nblabla\nRéponse courte: 42") == "42"
