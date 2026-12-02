"""Le modèle sémantique affiché dans l'interface reste aligné sur le code et la base (sans réseau ni LLM)."""
from src import db, semantique
from src.tools import registry, reglementaire


def test_dictionnaire_couvre_toutes_les_tables_de_la_base():
    tables_base = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    dico = semantique.dictionnaire()
    assert {t["table"] for t in dico} == tables_base
    for t in dico:
        colonnes_base = {r["name"] for r in db.query(f"SELECT name FROM pragma_table_info('{t['table']}')")}
        assert {c["colonne"] for c in t["colonnes"]} == colonnes_base, t["table"]


def test_relations_dont_le_lien_vers_finess():
    rel = semantique.relations()
    assert ("prelevements", "id_contrat", "contrats") in rel
    assert ("sinistres", "nofinesset", "FINESS (référentiel externe)") in rel
    assert "digraph" in semantique.dot_donnees() and "digraph" in semantique.dot_boucle()


def test_chaque_outil_du_registre_est_documente():
    docs = semantique.outils()
    assert [o["nom"] for o in docs] == list(registry.TOOLS)
    for o in docs:
        assert o["sections"]["Rôle"] and "Renvoie" in o["sections"], o["nom"]
    run_check = next(o for o in docs if o["nom"] == "run_check")
    assert any(p["paramètre"] == "params.heures" and p["type"] == "number" for p in run_check["parametres"])


def test_corpus_et_regles_metier():
    assert sum(c["articles officiels"] + c["fiches repères"] for c in semantique.corpus()) == sum(reglementaire.list_codes().values())
    assert any(r["code"] == "DELAI_NOTIFICATION_CNIL_H" for r in semantique.regles_metier())
    assert "Réponse courte" in semantique.prompt_systeme()
