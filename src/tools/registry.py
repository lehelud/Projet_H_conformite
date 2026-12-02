"""Registre des outils exposés à l'agent : schéma JSON (format OpenAI) + fonction Python.

Ajouter un outil = ajouter une entrée dans TOOLS (voir /new-tool dans .claude/commands).

Légende des commentaires [BP-x] / [PY-x] : bonnes pratiques appliquées (détail dans docs/AMELIORATIONS_OUTILS.md).
  BP-1 nom verbe + objet            BP-2 description « quoi / quand / quand ne pas »
  BP-3 chaque paramètre décrit      BP-4 listes fermées (enum)
  BP-5 types stricts + conversion   BP-6 résultat et pièges annoncés
  PY-1 d.get(key, default)          PY-2 annotations non vérifiées -> on convertit nous-mêmes
  PY-3 pas de défaut mutable        PY-4 compréhensions de liste
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from src import db
from src.qdd import checks
from src.tools import finess, public_apis, reglementaire

Tool = tuple[dict, Callable[..., Any], set[str]]  # (schéma, fonction, familles)

# [BP-4] Liste fermée générée depuis la source de vérité : impossible qu'elle diverge du code des contrôles.
CHECK_NAMES: list[str] = sorted(checks.CHECKS)
# [BP-4] Libellés exacts du champ « code » du corpus (un test vérifie qu'ils correspondent à reglementaire.list_codes()).
CODES_JURIDIQUES: list[str] = ["RGPD", "Code monétaire et financier", "Code de la mutualité", "Code de la sécurité sociale"]


# [PY-3] required=None puis « or [] » : jamais de liste par défaut partagée entre les appels.
def _t(name: str, desc: str, props: dict, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required or []}}}


# [BP-3] Fabriques de paramètres : un type ET une description (format + exemple) pour chaque champ.
def _str(desc: str, enum: list[str] | None = None) -> dict:
    p: dict[str, Any] = {"type": "string", "description": desc}
    if enum:
        p["enum"] = enum  # [BP-4]
    return p


def _num(desc: str) -> dict:
    return {"type": "number", "description": desc}  # [BP-5] « number », pas « string »


def _arr(desc: str, items: dict | None = None) -> dict:
    return {"type": "array", "items": items or {"type": "string"}, "description": desc}


# [BP-3][BP-5] Tous les paramètres possibles des 16 contrôles, typés et documentés.
# Le LLM ne passe que ceux du contrôle choisi ; les autres sont écartés à l'appel (voir _params_for_check).
CHECK_PARAMS: dict[str, dict] = {
    "table": _str("Table SQL visée (manquants, doublons, chronologie, orphelins, formats). Ex. 'assures'."),
    "colonne": _str("Colonne visée. Ex. 'email'."),
    "colonnes": _arr("Colonnes formant la clé de doublon (doublons). Ex. ['nom', 'prenom', 'date_naissance']."),
    "col_avant": _str("Colonne qui doit être la plus ancienne (chronologie). Ex. 'date_soin'."),
    "col_apres": _str("Colonne qui doit être la plus récente (chronologie). Ex. 'date_declaration'."),
    "table_ref": _str("Table de référence (orphelins). Ex. 'contrats'."),
    "colonne_ref": _str("Colonne de référence (orphelins). Ex. 'id_contrat'."),
    "regex": _str("Expression régulière attendue (formats). Ex. '^[0-9]{14}$' pour un SIRET."),
    "controler_sexe": {"type": "boolean",
                       "description": "nir_invalides : vérifier aussi la cohérence sexe / 1er chiffre (défaut true)."},
    "depuis": _str("contrats_resilies_preleves : date de début AAAA-MM-JJ (optionnelle)."),
    "seuil": _num("Montant minimal en euros (sinistres_sans_justificatif, operations_especes). Ex. 200. "
                  "Absent = seuil lu dans regles_metier."),
    "statut": _str("sinistres_sans_justificatif : filtre sur le statut du sinistre (optionnel)."),
    "heures": _num("violations_hors_delai : délai en heures, comparé STRICTEMENT (> 72). "
                   "Absent = règle DELAI_NOTIFICATION_CNIL_H."),
    "jours": _num("alertes_en_retard : délai en jours. Absent = valeur de regles_metier."),
    "type_alerte": _str("alertes_en_retard : type d'alerte à filtrer (optionnel)."),
    "pays": _arr("operations_pays_a_risque : codes pays ISO à cibler. Absent = liste par défaut codée, signalée dans origine_parametres."),
}

# Rappels réutilisés dans plusieurs descriptions.
_SIREN = "SIREN = 9 chiffres ; SIRET = 14 chiffres (SIREN + NIC)."
_FICTIFS = ("Ne PAS l'utiliser pour les entreprises clientes de la base interne : leurs SIREN sont fictifs "
            "(commencent par 9) et donneraient des homonymes trompeurs.")

TOOLS: dict[str, Tool] = {
    # ------------------------------------------------------------------ interne
    # [BP-1] verbe + objet ; [BP-2] QUAND / QUAND NE PAS ; [BP-6] RENVOIE + PIÈGE
    "describe_schema": (_t("describe_schema",
        "Décrit la base interne : tables, colonnes, nombre de lignes et date de référence (« aujourd'hui »). "
        "QUAND : avant d'écrire du SQL si tu ne connais pas les colonnes. "
        "RENVOIE : le schéma en texte.", {}),
        lambda: db.schema_text(), {"interne", "mixte"}),

    "sql_query": (_t("sql_query",
        "Exécute une requête SQLite SELECT/WITH en lecture seule sur la base interne. "
        "QUAND : aucun des 16 contrôles de run_check ne couvre la question. "
        "QUAND NE PAS : pour un contrôle qualité existant (run_check est plus sûr). "
        "Compter avec COUNT(*) / GROUP BY plutôt que lister. "
        "RENVOIE : n_rows (total exact) et les 200 premières lignes.",
        {"sql": _str("Requête SQLite SELECT ou WITH. Ex. SELECT COUNT(*) FROM contrats WHERE statut = 'resilie'.")},
        ["sql"]),
        lambda sql: db.safe_sql_tool(sql), {"interne", "mixte"}),

    "regles_metier": (_t("regles_metier",
        "Lit les seuils et délais internes de la mutuelle (table regles_metier) avec leur source réglementaire. "
        "QUAND : la question parle d'un seuil ou d'un délai sans en donner la valeur. "
        "PIÈGE : si la question donne un seuil, c'est lui qui prime. "
        "RENVOIE : la liste des règles avec leur valeur et leur source.", {}),
        lambda: db.query("SELECT * FROM regles_metier"), {"interne", "mixte", "reglementaire"}),

    "list_checks": (_t("list_checks",
        "Décrit les 16 contrôles qualité en une phrase chacun. "
        "QUAND : seulement si le contrôle à lancer n'est pas évident (les noms sont déjà listés dans run_check). "
        "RENVOIE : texte.", {}),
        lambda: checks.describe_checks(), {"interne", "mixte"}),

    "run_check": (_t("run_check",
        "Lance un contrôle qualité prêt à l'emploi sur la base interne. "
        "QUAND : en priorité pour NIR invalides, contrats résiliés encore prélevés, sinistres sans justificatif valide, "
        "violations notifiées hors délai, doublons, orphelins, chronologie, formats. "
        "RENVOIE : {check, count, ids (tronqués), sql, params} ; certains contrôles ajoutent des champs "
        "(ex. non_notifiees pour violations_hors_delai). PIÈGE : origine_parametres dit d'où vient chaque seuil ; "
        "si c'est une VALEUR DE SECOURS ou une LISTE PAR DÉFAUT, le dire dans la réponse.",
        {"name": _str("Nom exact du contrôle.", CHECK_NAMES),  # [BP-4] plus besoin d'appeler list_checks d'abord
         "params": {"type": "object", "properties": CHECK_PARAMS,  # [BP-3][BP-5] objet typé au lieu d'un « object » vide
                    "description": "Uniquement les paramètres du contrôle choisi. Ex. {'heures': 72} ou {'seuil': 200}."}},
        ["name"]),
        lambda name, params=None: checks.run_check(name, **_params_for_check(name, params)),  # [PY-3] params=None
        {"interne", "mixte"}),

    # ------------------------------------------------------------------ externe
    "finess_lookup": (_t("finess_lookup",
        "Retrouve les fiches FINESS (vrais établissements de santé) d'une LISTE de numéros, en un seul appel. "
        "RENVOIE : {trouves: {n°: fiche avec raison sociale, catégorie, SIRET, SIREN, adresse}, inconnus: [n°]}. "
        "PIÈGE : un numéro absent du fichier est « inconnu », pas « fermé ».",
        {"numeros": _arr("Numéros FINESS à 9 caractères. Ex. ['750000523', '920000650'].")}, ["numeros"]),
        lambda numeros: finess.finess_lookup(numeros), {"externe", "mixte"}),

    "finess_search": (_t("finess_search",
        "Cherche des établissements FINESS par nom ou par ville. "
        "QUAND : la question cite un établissement sans donner son numéro FINESS. "
        "RENVOIE : jusqu'à 10 fiches. PIÈGE : plusieurs résultats = homonymes possibles, ne pas choisir au hasard.",
        {"texte": _str("Nom ou ville. Ex. 'Clinique Saint-Jean' ou 'Créteil'.")}, ["texte"]),
        lambda texte: finess.finess_search(texte), {"externe", "mixte"}),

    "sirene_search": (_t("sirene_search",
        "Interroge EN DIRECT l'Annuaire des entreprises (Sirene) par SIREN, SIRET ou nom. "
        f"{_SIREN} {_FICTIFS} "
        "RENVOIE : {source, interroge_le, total, homonymes_possibles, resultats: [siren, nom, etat_administratif "
        "(A = actif, C = cessé), date_fermeture, etablissements_correspondants]}. "
        "PIÈGE : homonymes_possibles = true -> départager par SIREN ou s'abstenir.",
        {"q": _str("SIREN, SIRET ou raison sociale ; préférer l'identifiant au nom. Ex. '552100554'.")}, ["q"]),
        lambda q: public_apis.sirene_search(q), {"externe", "mixte"}),

    "bodacc_procedures": (_t("bodacc_procedures",
        "Liste les annonces BODACC d'une entreprise, dont les procédures collectives "
        "(sauvegarde, redressement, liquidation judiciaire). "
        "RENVOIE : la source, la date d'interrogation, les annonces et la dernière procédure collective.",
        {"siren": _str(f"SIREN de l'entreprise. {_SIREN} Ex. '552100554'.")}, ["siren"]),
        lambda siren: public_apis.bodacc_procedures(siren), {"externe", "mixte"}),

    "verifier_prestataires": (_t("verifier_prestataires",
        "EN UN SEUL APPEL, pour une liste de n° FINESS : FINESS -> Sirene (ouvert / fermé) -> BODACC (procédures), "
        "exécutés en parallèle. QUAND : dès qu'il y a PLUSIEURS prestataires à vérifier, au lieu de N appels successifs. "
        "RENVOIE : {n_verifies, finess_inconnus, a_risque: [nofinesset, raison_sociale, motifs], details}. "
        "PIÈGE : FINESS peut dire « ouvert » quand Sirene dit « fermé » : croire Sirene et le dire.",
        {"numeros_finess": _arr("Numéros FINESS à 9 caractères. Ex. ['750000523', '920000650'].")},
        ["numeros_finess"]),
        lambda numeros_finess: public_apis.verifier_prestataires(numeros_finess), {"externe", "mixte"}),

    "gels_avoirs_check": (_t("gels_avoirs_check",
        "Crible une LISTE de personnes contre le registre national des gels d'avoirs (DG Trésor), en un appel. "
        "RENVOIE : {n_controles, n_correspondances, correspondances}. "
        "PIÈGE : une correspondance est une ALERTE (homonymie possible), jamais une preuve d'identité.",
        {"personnes": _arr("Personnes à cribler.", {  # [BP-3] structure des éléments déclarée
            "type": "object",
            "properties": {"id": _str("Identifiant interne de l'assuré (colonne id de la table assures)."),
                           "nom": _str("Nom de famille. Ex. 'DUPONT'."),
                           "prenom": _str("Prénom (optionnel, réduit les faux positifs). Ex. 'Jean'.")},
            "required": ["nom"]})},
        ["personnes"]),
        lambda personnes: public_apis.gels_avoirs_check(personnes), {"externe", "mixte"}),

    # ------------------------------------------------------------------ réglementaire
    "reg_search": (_t("reg_search",
        "Recherche par mots-clés (BM25) dans le corpus réglementaire local. "
        "QUAND : pour trouver QUEL article répond à la question, puis reg_article pour le texte exact. "
        "RENVOIE : 5 résultats {code, num, officiel, url, extrait}. "
        "PIÈGE : « officiel: false » = fiche repère (paraphrase) : le signaler dans la réponse.",
        {"query": _str("Mots-clés en français. Ex. 'délai notification violation données'."),
         "code": _str("Filtre optionnel sur un texte.", CODES_JURIDIQUES)},  # [BP-4]
        ["query"]),
        lambda query, code=None: reglementaire.search(query, 5, code), {"reglementaire", "mixte"}),

    "reg_article": (_t("reg_article",
        "Renvoie le texte intégral d'un article du corpus. "
        "QUAND : après reg_search, pour citer exactement. "
        "RENVOIE : {code, num, titre, texte, url, officiel}. "
        "PIÈGE : article introuvable -> ne pas inventer son contenu, le dire ou s'abstenir.",
        {"code": _str("Texte juridique.", CODES_JURIDIQUES),  # [BP-4] plus de libellé deviné
         "num": _str("Numéro d'article. Ex. '33' (RGPD) ou 'L221-10-2' (Code de la mutualité).")},
        ["code", "num"]),
        lambda code, num: reglementaire.get_article(code, num), {"reglementaire", "mixte"}),
}


# ----------------------------------------------------------------------------------- conversion des arguments du LLM
# [PY-2] Python ne vérifie pas les annotations : violations_hors_delai(heures: float) accepte "72"
#        puis plante sur « delta > "72" ». On convertit donc d'après le schéma JSON, en un seul endroit, pour TOUS les outils.
def _coerce(value: Any, spec: dict) -> Any:
    t = spec.get("type")  # [PY-1] .get : un schéma sans « type » ne fait pas planter
    if value is None:
        return None
    if t == "number" and isinstance(value, str):
        return float(value.replace(",", ".").replace(" ", ""))  # "72" -> 72.0 ; "1 400,5" -> 1400.5
    if t == "boolean" and isinstance(value, str):
        return value.strip().lower() in {"true", "1", "oui", "vrai"}
    if t == "array" and isinstance(value, str):
        return [value]  # un seul élément envoyé hors liste
    if t == "array" and isinstance(value, list):
        return [_coerce(v, spec.get("items", {})) for v in value]  # [PY-4]
    if t == "object" and isinstance(value, dict):
        props = spec.get("properties", {})  # [PY-1]
        return {k: _coerce(v, props.get(k, {})) for k, v in value.items()}  # [PY-4]
    return value


def _params_for_check(name: str, params: dict | None) -> dict:
    """Ne garde que les paramètres acceptés par le contrôle choisi : un paramètre en trop ferait une TypeError."""
    fn = checks.CHECKS.get(name)  # [PY-1]
    if fn is None:
        return {}
    accepted = set(fn.__code__.co_varnames[: fn.__code__.co_argcount])
    return {k: v for k, v in (params or {}).items() if k in accepted}  # [PY-3][PY-4]


def schemas(familles: set[str] | None = None) -> list[dict]:
    return [s for s, _, fam in TOOLS.values() if not familles or fam & familles]  # [PY-4]


def call(name: str, arguments: dict | None) -> str:
    """Exécute un outil et renvoie un JSON compact (tronqué pour maîtriser les tokens)."""
    if name not in TOOLS:
        return json.dumps({"error": f"Outil inconnu « {name} ». Disponibles : {sorted(TOOLS)}"}, ensure_ascii=False)
    schema, fn, _ = TOOLS[name]
    params = schema["function"]["parameters"]
    args = arguments or {}  # [PY-3] pas de {} par défaut dans la signature
    missing = [r for r in params["required"] if r not in args]  # [PY-4]
    if missing:  # erreur parlante plutôt qu'une TypeError Python
        return json.dumps({"error": f"Paramètre(s) obligatoire(s) manquant(s) pour {name} : {missing}"},
                          ensure_ascii=False)
    try:
        clean = {k: _coerce(v, params["properties"].get(k, {}))  # [PY-2] conversion selon le schéma
                 for k, v in args.items() if k in params["properties"]}  # paramètre inconnu ignoré
        out = fn(**clean)
    except Exception as e:  # noqa: BLE001  -> l'agent voit l'erreur et peut corriger
        out = {"error": f"{type(e).__name__}: {e}"}
    s = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, default=str)
    return s if len(s) < 24000 else s[:24000] + '…"[TRONQUÉ : affiner la requête]"'
