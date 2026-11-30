"""Tests des bonnes pratiques de description et d'appel des outils (sans réseau ni LLM)."""
import json

from src.qdd import checks
from src.tools import registry, reglementaire


def test_chaque_parametre_est_type_et_decrit():
    """[BP-3][BP-5] Aucun paramètre sans type ni description, y compris dans les objets imbriqués."""
    def walk(props: dict, where: str):
        for k, spec in props.items():
            assert spec.get("type"), f"{where}.{k} sans type"
            assert spec.get("description") or where.endswith("items"), f"{where}.{k} sans description"
            walk(spec.get("properties", {}), f"{where}.{k}")
            walk(spec.get("items", {}).get("properties", {}), f"{where}.{k}.items")
    for s in registry.schemas():
        walk(s["function"]["parameters"]["properties"], s["function"]["name"])


def test_descriptions_disent_quoi_renvoie():
    """[BP-2][BP-6] Chaque outil (sauf les plus simples) annonce ce qu'il renvoie."""
    for s in registry.schemas():
        assert "RENVOIE" in s["function"]["description"], s["function"]["name"]


def test_enums_alignes_sur_la_source_de_verite():
    """[BP-4] Les listes fermées ne divergent pas du code ni du corpus."""
    assert registry.CHECK_NAMES == sorted(checks.CHECKS)
    assert set(registry.CODES_JURIDIQUES) == set(reglementaire.list_codes())


def test_nombre_envoye_en_texte_est_converti():
    """[PY-2] « "72" » au lieu de 72 ne fait plus planter violations_hors_delai."""
    a = json.loads(registry.call("run_check", {"name": "violations_hors_delai", "params": {"heures": 72}}))
    b = json.loads(registry.call("run_check", {"name": "violations_hors_delai", "params": {"heures": "72"}}))
    assert "error" not in b and a["count"] == b["count"]


def test_parametre_en_trop_ignore_et_obligatoire_manquant_explique():
    out = json.loads(registry.call("run_check", {"name": "contrats_resilies_preleves", "params": {"heures": 72}}))
    assert "error" not in out
    err = json.loads(registry.call("reg_article", {"code": "RGPD"}))
    assert "num" in err["error"]


def test_code_juridique_exact_trouve_l_article():
    out = json.loads(registry.call("reg_article", {"code": "RGPD", "num": "33"}))
    assert out.get("num") == "33"
