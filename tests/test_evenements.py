"""Événements de la boucle (affichage pas à pas dans l'interface), pour les deux moteurs. Sans réseau ni LLM."""
import pytest

from src import agent, llm


def _llm_scripte(monkeypatch):
    """LLM simulé : appelle run_check à l'étape 1, puis conclut à l'étape 2."""
    reponses = iter([
        llm.LLMResponse("Je lance le contrôle des violations.", [{"id": "1", "name": "run_check",
                        "arguments": {"name": "violations_hors_delai", "params": {"heures": 72}}}]),
        llm.LLMResponse("Méthode : run_check.\nRéponse courte: 3"),
    ])
    monkeypatch.setattr(llm, "chat", lambda messages, tools=None: next(reponses))


@pytest.mark.parametrize("moteur", ["maison", "langchain"])
def test_sequence_des_evenements(monkeypatch, moteur):
    monkeypatch.setattr(agent, "AGENT_BACKEND", moteur)
    _llm_scripte(monkeypatch)
    recus: list[dict] = []
    r = agent.run("Combien de violations ont été notifiées hors délai ?", on_event=recus.append)

    assert [e["type"] for e in recus] == ["route", "llm", "tool", "llm", "fin"]
    assert recus == r.events  # l'interface reçoit exactement ce qui est enregistré

    route, decision, outil, redaction, fin = recus
    assert "interne" in route["familles"] and "combien" in route["raisons"]["interne"]
    assert "run_check" in route["outils"]
    assert decision["step"] == 1 and decision["appels"][0]["tool"] == "run_check" and not decision["conclut"]
    assert decision["pensee"] == "Je lance le contrôle des violations."
    assert outil["tool"] == "run_check" and outil["args"]["name"] == "violations_hors_delai" and '"error"' not in outil["output"]
    assert redaction["step"] == 2 and redaction["conclut"]
    assert fin["motif"] == "reponse" and fin["court"] == "3"


def test_routage_explique_et_repli_par_defaut():
    assert agent.route_explain("Quel est le SIREN de ce prestataire ?") == {"externe": ["siren"]}
    ev = agent.route_event("Bonjour", agent.route("Bonjour"))
    assert ev["defaut"] and ev["familles"] == ["externe", "interne", "mixte", "reglementaire"]


def test_motif_de_fin():
    assert agent.motif_fin("Budget de temps dépassé…\nRéponse courte: Je ne sais pas") == "budget"
    assert agent.motif_fin("Réponse courte: 3") == "reponse"


def test_un_affichage_qui_plante_ne_casse_pas_l_agent(monkeypatch):
    _llm_scripte(monkeypatch)

    def affichage_casse(ev):
        raise RuntimeError("bug d'interface")

    r = agent.run("Combien de violations ont été notifiées hors délai ?", on_event=affichage_casse)
    assert r.short == "3"
