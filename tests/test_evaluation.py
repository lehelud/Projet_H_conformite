"""La vérification expliquée (eval_local.explain) : même note que le barème, étapes lisibles. Sans réseau ni LLM."""
import pytest

from eval.eval_local import explain, origine_gold, score
from eval.questions import questions


def _q(type_, gold=None, **kw):
    return {"id": "t", "famille": "interne", "type": type_, "question": "Q ?", "gold": gold, **kw}


CAS = [
    (_q("nombre", 42), "42", 1.0),
    (_q("nombre", 42), "41", -0.25),
    (_q("nombre", 10.0, tol=0.01), "10,005", 1.0),
    (_q("ids", ["C000001", "C000002"]), "C000001, C000002", 1.0),
    (_q("ids", ["C000001", "C000002"]), "C000001, C000009", 0.5),
    (_q("ids", ["C000001"]), "C000009", -0.25),
    (_q("exact", "775672165"), "775 672 165", 1.0),
    (_q("abstention"), "Je ne sais pas", 1.0),
    (_q("abstention"), "12", -0.25),
    (_q("nombre", 42), "Je ne sais pas", 0.0),
    (_q("texte", "Non", mots_cles=["non"]), "Non, interdit.", 1.0),
    (_q("live"), "ouvert", None),
    (_q("libre", libre=True), "3", None),
]


@pytest.mark.parametrize("q,short,points", CAS)
def test_note_et_explication_coherentes(q, short, points):
    full = f"Méthode.\nRéponse courte: {short}"
    v = explain(q, short, full, ["run_check"])
    assert v["points"] == pytest.approx(points) if points is not None else v["points"] is None
    if q["type"] != "libre":  # score() n'accepte que les types du jeu de dev
        assert score(q, short, full) == v["points"]
    titres = [e["etape"] for e in v["etapes"]]
    assert titres == ["1. Format", "2. Preuves", "3. Réponse attendue", "4. Comparaison", "5. Verdict"]


def test_detail_du_f1_et_format_manquant():
    v = explain(_q("ids", ["C000001", "C000002"]), "C000001, C000009", "Réponse courte: C000001, C000009")
    comparaison = next(e for e in v["etapes"] if e["etape"] == "4. Comparaison")["detail"]
    assert "1 justes, 1 en trop, 1 oubliés" in comparaison and "F1 0.50" in comparaison
    v = explain(_q("nombre", 1), "", "Je pense que c'est 1.")
    assert v["etapes"][0]["ok"] is False and v["points"] == -0.25


def test_origine_des_reponses_attendues():
    qs = {q["id"]: q for q in questions()}
    assert "recalculée sur la base courante" in origine_gold(qs["int_01"]["gold"], "interne")
    assert "texte réglementaire" in origine_gold(qs["reg_01"]["gold"], "reglementaire")
    assert "FINESS" in origine_gold(qs["ext_01"]["gold"], "externe")
