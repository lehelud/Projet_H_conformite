"""Registre des outils exposés à l'agent : schéma JSON (format OpenAI) + fonction Python.
Ajouter un outil = ajouter une entrée ici (voir /new-tool dans .claude/commands)."""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from src import db
from src.qdd import checks
from src.tools import finess, public_apis, reglementaire

Tool = tuple[dict, Callable[..., Any], set[str]]  # (schéma, fonction, familles)


def _t(name: str, desc: str, props: dict, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required or []}}}


S, ARR = {"type": "string"}, {"type": "array", "items": {"type": "string"}}

TOOLS: dict[str, Tool] = {
    # ---------------- interne
    "describe_schema": (_t("describe_schema", "Schéma SQL complet de la base interne (tables, colonnes, nb de lignes, date de référence). À appeler avant d'écrire du SQL.", {}),
                        lambda: db.schema_text(), {"interne", "mixte"}),
    "sql_query": (_t("sql_query", "Exécute une requête SQLite SELECT en lecture seule sur la base interne. Renvoie n_rows (total exact) et les 200 premières lignes. Préférer COUNT(*) / GROUP BY pour compter.",
                     {"sql": S}, ["sql"]), lambda sql: db.safe_sql_tool(sql), {"interne", "mixte"}),
    "regles_metier": (_t("regles_metier", "Seuils et délais internes de la mutuelle (table regles_metier) avec leur source.", {}),
                      lambda: db.query("SELECT * FROM regles_metier"), {"interne", "mixte", "reglementaire"}),
    "list_checks": (_t("list_checks", "Liste des 16 contrôles qualité prêts à l'emploi et leur description.", {}),
                    lambda: checks.describe_checks(), {"interne", "mixte"}),
    "run_check": (_t("run_check", "Lance un contrôle qualité. name = nom du contrôle ; params = objet JSON des paramètres "
                     "(ex. {'table':'assures','colonne':'email'} pour manquants, {'seuil':200} pour sinistres_sans_justificatif, "
                     "{'heures':72} pour violations_hors_delai). Renvoie count + ids + SQL utilisé.",
                     {"name": S, "params": {"type": "object"}}, ["name"]),
                  lambda name, params=None: checks.run_check(name, **(params or {})), {"interne", "mixte"}),
    # ---------------- externe
    "finess_lookup": (_t("finess_lookup", "Fiches FINESS (vrais établissements) pour une LISTE de n° FINESS : nom, catégorie, SIRET, SIREN, adresse. Liste les inconnus.",
                         {"numeros": ARR}, ["numeros"]), lambda numeros: finess.finess_lookup(numeros), {"externe", "mixte"}),
    "finess_search": (_t("finess_search", "Recherche d'établissements FINESS par nom ou ville.", {"texte": S}, ["texte"]),
                      lambda texte: finess.finess_search(texte), {"externe", "mixte"}),
    "sirene_search": (_t("sirene_search", "Annuaire des entreprises (Sirene) : recherche par SIREN, SIRET ou nom. Signale les homonymes. etat_administratif A=actif, C=cessé.",
                         {"q": S}, ["q"]), lambda q: public_apis.sirene_search(q), {"externe", "mixte"}),
    "bodacc_procedures": (_t("bodacc_procedures", "Annonces BODACC d'un SIREN : procédures collectives (sauvegarde, redressement, liquidation).",
                             {"siren": S}, ["siren"]), lambda siren: public_apis.bodacc_procedures(siren), {"externe", "mixte"}),
    "verifier_prestataires": (_t("verifier_prestataires", "EN UN SEUL APPEL : pour une liste de n° FINESS, enchaîne FINESS -> Sirene (ouvert/fermé) -> BODACC (procédures). Renvoie les prestataires à risque. À privilégier dès qu'il y a plusieurs prestataires.",
                                 {"numeros_finess": ARR}, ["numeros_finess"]),
                              lambda numeros_finess: public_apis.verifier_prestataires(numeros_finess), {"externe", "mixte"}),
    "gels_avoirs_check": (_t("gels_avoirs_check", "Criblage par lot contre le registre national des gels d'avoirs (DG Trésor). personnes = [{id, nom, prenom}]. Un match est une alerte (homonymie possible), pas une preuve.",
                             {"personnes": {"type": "array", "items": {"type": "object"}}}, ["personnes"]),
                          lambda personnes: public_apis.gels_avoirs_check(personnes), {"externe", "mixte"}),
    # ---------------- réglementaire
    "reg_search": (_t("reg_search", "Recherche BM25 dans le corpus réglementaire (RGPD, Code monétaire et financier LCB-FT, Code de la mutualité, Code de la sécurité sociale). Filtre optionnel code. 'officiel': false = fiche repère (paraphrase) à citer avec prudence.",
                      {"query": S, "code": S}, ["query"]), lambda query, code=None: reglementaire.search(query, 5, code), {"reglementaire", "mixte"}),
    "reg_article": (_t("reg_article", "Texte intégral d'un article : code (ex. 'RGPD', 'Code de la mutualité', 'Code monétaire et financier') et num (ex. '33', 'L221-10').",
                       {"code": S, "num": S}, ["code", "num"]), lambda code, num: reglementaire.get_article(code, num), {"reglementaire", "mixte"}),
}


def schemas(familles: set[str] | None = None) -> list[dict]:
    return [s for s, _, fam in TOOLS.values() if not familles or fam & familles]


def call(name: str, arguments: dict) -> str:
    """Exécute un outil et renvoie un JSON compact (tronqué pour maîtriser les tokens)."""
    if name not in TOOLS:
        return json.dumps({"error": f"outil inconnu {name}"})
    try:
        out = TOOLS[name][1](**(arguments or {}))
    except Exception as e:  # noqa: BLE001  -> l'agent voit l'erreur et peut corriger
        out = {"error": f"{type(e).__name__}: {e}"}
    s = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, default=str)
    return s if len(s) < 24000 else s[:24000] + '…"[TRONQUÉ : affiner la requête]"'
