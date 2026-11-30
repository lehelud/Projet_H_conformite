# Améliorer les outils de l'agent — bonnes pratiques appliquées

> Dépôt : `lehelud/Projet_H_conformite` · Rôle concerné : **DS agent & évaluation** (avec les rôles qui livrent des outils)
> Statut : **appliqué** dans la branche `outils-bonnes-pratiques-langchain` (sections 4 et 7) · Version du 30/11/2026
>
> **Décision d'équipe : l'agent passe désormais sur LangChain** (`create_agent`, moteur LangGraph). Les bonnes
> pratiques ci-dessous s'appliquent aux deux moteurs ; la mise en œuvre LangChain est décrite en **section 7**.

## 1. Pourquoi ce document

Le LLM ne lit pas notre code : il ne voit que le **nom**, la **description** et le **schéma des paramètres** de chaque
outil (`src/tools/registry.py`). Tout ce qui n'y est pas écrit, il le devine — et une devinette ratée coûte un tour
de boucle (latence, tokens = critères de départage) ou une réponse fausse (−0,25).

Ce document liste les bonnes pratiques, le diagnostic du code actuel, puis le code corrigé. **Chaque correction est
signalée dans le code par un commentaire visible `[BP-x]` ou `[PY-x]`** qui renvoie au tableau ci-dessous.

## 2. Les bonnes pratiques

### 2.1 Décrire un outil (ce que lit le LLM)

| Code | Bonne pratique | Pourquoi | Exemple |
|---|---|---|---|
| **BP-1** | Un nom verbe + objet | L'action se lit dans le nom | `run_check`, `reg_search` |
| **BP-2** | La description dit **quoi**, **quand** et **quand ne pas** | Le LLM choisit l'outil sur ce texte | « QUAND NE PAS : pour un contrôle existant, utiliser run_check » |
| **BP-3** | **Chaque paramètre** a un type et une description (format + exemple) | Sinon le LLM devine le format | `siren` : « 9 chiffres. Ex. '552100554' » |
| **BP-4** | **Listes fermées** (`enum`) dès que les valeurs sont connues | Zéro faute de frappe, pas d'appel préalable à `list_checks` | les 16 contrôles, les 4 codes juridiques |
| **BP-5** | **Types stricts** (`number`, `boolean`) + conversion à l'entrée | `"72"` n'est pas `72` | `heures: number` |
| **BP-6** | Le **résultat** et les **pièges** sont annoncés | Le LLM sait quoi lire et de quoi se méfier | « RENVOIE : … PIÈGE : homonymes_possibles » |

### 2.2 Principes Python

| Code | Principe | Application dans ce code |
|---|---|---|
| **PY-1** | `d.get(key, default)` sur toute donnée externe | réponses d'API, schémas, arguments du LLM |
| **PY-2** | Les annotations de type **ne sont pas vérifiées** à l'exécution | conversion explicite des arguments du LLM (`_coerce`) |
| **PY-3** | Jamais de **défaut mutable** (`=[]`, `={}`) | `required=None`, `params=None` puis `or {}` |
| **PY-4** | **Compréhensions de liste** pour filtrer / transformer | `schemas()`, `_coerce`, `_params_for_check` |
| **PY-5** | `@functools.wraps` sur tout décorateur maison | **devient important avec LangChain** : `@tool` lit `__name__` et `__doc__` ; un décorateur maison sans `wraps` ferait voir au LLM un outil nommé « wrapper ». Ici, les outils LangChain sont générés depuis le registre (section 7), donc non concernés |
| **PERF** | Paralléliser les appels indépendants (équivalent de `asyncio.gather`) | boucle maison : `ThreadPoolExecutor` dans `agent.py` ; LangChain : fait nativement par le nœud d'outils de LangGraph |

## 3. Diagnostic du code actuel

| Constat | Bonne pratique | Conséquence |
|---|---|---|
| Paramètres décrits par `{"type": "string"}` seul (`sql`, `q`, `siren`, `code`, `num`) | BP-3 | le LLM devine les formats ; `reg_article` doit deviner le libellé exact du code |
| `run_check.name` sans liste fermée | BP-4 | appel à `list_checks` d'abord, ou nom mal orthographié → erreur |
| `run_check.params` et `gels_avoirs_check.personnes` = `object` vide | BP-3, BP-5 | aucun paramètre de contrôle documenté |
| **Bug** : `run_check("violations_hors_delai", {"heures": "72"})` → `TypeError: '>' not supported between float and str` | PY-2, BP-5 | erreur renvoyée au LLM, un tour de boucle perdu |
| `seuil: "200"` fonctionne **par chance** (SQLite convertit) | PY-2 | aucune garantie pour les autres contrôles |
| Forme du résultat non décrite pour la plupart des outils | BP-6 | le LLM découvre la structure en appelant |
| Règle « SIREN fictifs commençant par 9 » absente des descriptions et du prompt | BP-2, BP-6 | piège à homonymes Sirene |
| Paramètre en trop (`heures` passé à un autre contrôle) → `TypeError` | PY-2 | erreur évitable |
| Outils d'un même tour exécutés l'un après l'autre (`agent.py`) | PERF | latence inutile sur les questions mixtes |
| Règle 7 du prompt placée entre les règles 2 et 3 | lisibilité | sans effet sur le modèle, visible par le jury |

Ce qui était **déjà bien fait** et conservé : descriptions orientées usage pour `verifier_prestataires` et
`describe_schema`, pièges annoncés pour `sirene_search`, `gels_avoirs_check` et `reg_search`, outils par lot,
erreurs renvoyées au LLM en `{"error": …}`, sorties tronquées, `.get()` sur les réponses d'API, aucun défaut mutable.

## 4. Le code corrigé

### 4.1 `src/tools/registry.py` (remplace le fichier)

```python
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
    "pays": _arr("operations_pays_a_risque : codes pays à cibler (optionnel, sinon liste de regles_metier)."),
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
        "(ex. non_notifiees pour violations_hors_delai).",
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
```

### 4.2 `src/agent.py` — outils d'un même tour en parallèle

```python
# en tête de fichier
from concurrent.futures import ThreadPoolExecutor


def _run_tool(c: dict) -> tuple[str, float]:
    """Exécute un appel d'outil demandé par le LLM et mesure sa durée (utilisé en parallèle par run)."""
    ts = time.time()
    return registry.call(c["name"], c.get("arguments")), round(time.time() - ts, 2)  # [PY-1] .get


# dans run(), remplace la boucle « for c in resp.tool_calls: … »
        # [PERF] Les outils demandés dans un même tour sont indépendants : on les lance en parallèle.
        # ex.map rend les résultats dans l'ordre d'appel (comme asyncio.gather) ; durée du tour = l'outil le plus lent.
        with ThreadPoolExecutor(max_workers=min(4, len(resp.tool_calls))) as ex:
            results = list(ex.map(_run_tool, resp.tool_calls))
        for c, (out, duree) in zip(resp.tool_calls, results, strict=True):
            trace.append({"step": step, "tool": c["name"], "args": c["arguments"], "output": out[:4000], "s": duree})
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
```

Pourquoi des threads et pas `asyncio` : le client HTTP (`httpx.Client`) et SQLite sont synchrones ; les threads
donnent le même gain sans tout réécrire. SQLite est sûr ici : `db.connect()` ouvre une connexion **en lecture seule
par requête** (`check_same_thread=False`).

### 4.3 `SYSTEM_PROMPT` (`src/agent.py`) — deux retouches

```text
# [BP-6] ajouter dans « RÈGLES ABSOLUES », règle 4 (pièges) :
   Les entreprises clientes de la base interne ont des SIREN FICTIFS (commençant par 9) : ne jamais les chercher
   dans Sirene ou BODACC.

# remettre la règle « 7. N'appelle QUE les outils qui te sont proposés » à la fin de la liste (après la 6).
```

### 4.4 `tests/test_outils.py` (nouveau) — les bonnes pratiques deviennent vérifiables

```python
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
```

## 5. Vérification effectuée

Sur une copie du dépôt (commit `7869d06`), avec les fichiers ci-dessus :

| Vérification | Résultat |
|---|---|
| Tests existants (`tests/test_kit.py`, 13 tests) | ✅ passent |
| Nouveaux tests (`tests/test_outils.py`, 6 tests) | ✅ passent |
| `run_check("violations_hors_delai", {"heures": "72"})` | ✅ même résultat que `{"heures": 72}` (avant : `TypeError`) |
| Listes fermées alignées sur `checks.CHECKS` et sur le corpus | ✅ |

**Non vérifié** (nécessite une clé LLM) : l'effet sur le score `eval_local`, la latence et les tokens réels.

### Le compromis à mesurer : la taille des schémas

Des descriptions plus riches coûtent des tokens **à chaque appel LLM** (critère de départage n° 2) :

| Question type (familles routées) | Schémas avant | Schémas après |
|---|---|---|
| Interne | ~1 500 caractères | ~4 900 caractères |
| Réglementaire | ~1 000 caractères | ~1 900 caractères |
| Mixte (interne + externe) | ~4 300 caractères | ~10 200 caractères |

Soit environ +850 tokens par appel LLM sur une question interne. En face : moins d'appels à `list_checks`, moins
d'erreurs de paramètres, moins de tours de boucle. **Seul `eval_local` tranche.** Si le coût l'emporte, le premier
levier est `CHECK_PARAMS` (la moitié de l'ajout) : raccourcir ses descriptions ou ne garder que les paramètres
réellement utilisés par le jeu de dev.

## 6. Procédure d'application

```bash
git checkout -b outils-bonnes-pratiques
python -m eval.eval_local > eval_avant.txt            # 1. score de référence AVANT
# 2. appliquer 4.1 à 4.4, puis la section 7 (LangChain) : uv add langchain langgraph
python -m pytest -q                                   # 3. 22 tests doivent passer
AGENT_BACKEND=maison python -m eval.eval_local > eval_maison.txt   # 3 bis. comparer les deux moteurs
python -m eval.eval_local > eval_apres.txt            # 4. comparer score, latence médiane, tokens
python scripts/generate_internal_db.py --seed 7 --out data/interne_variante
python -m eval.eval_local --db data/interne_variante/mutuelle.db   # 5. robustesse sur une autre base
```

Garder la modification si le score monte (ou reste égal avec moins d'erreurs d'outils) ; sinon commencer par
alléger `CHECK_PARAMS`. Le jour J, porter ces descriptions dans le kit officiel (règle de migration : nos outils
vont dans leur kit, jamais l'inverse).

## 7. Passage à LangChain (décision d'équipe)

### 7.1 Principe : changer le moteur, pas les outils

| Brique | Avant (boucle maison) | Avec LangChain |
|---|---|---|
| Boucle « appeler un outil, lire le résultat » | `src/agent.py` (`for step in range(...)`) | `langchain.agents.create_agent` (graphe LangGraph) |
| Appel au modèle | `src/llm.chat` | **toujours `src/llm.chat`**, via l'adaptateur `ChatKitImpose` (règle du modèle imposé) |
| Description des outils | `src/tools/registry.py` | **le même registre** : les outils LangChain en sont générés (`src/tools/lc_tools.py`) |
| Conversion des arguments, erreurs, troncature | `registry.call` | **le même `registry.call`** |
| Outils d'un même tour en parallèle | `ThreadPoolExecutor` | natif (nœud d'outils LangGraph) |
| Routage, prompt, `finalize()` | `src/agent.py` | réutilisés tels quels |
| Attente sur 429, repli « outil hors routage » (Groq) | `src/agent.py` | repris dans l'adaptateur et dans `agent_lc.py` |
| Budget de temps / nombre d'étapes | contrôlés dans la boucle | délai maximal sur l'appel + `recursion_limit` |
| Contrat `team_bot.answer` | inchangé | **inchangé** (bascule par la variable `AGENT_BACKEND`) |

Les deux règles du jeu qui contraignent LangChain :
- **Modèle imposé** : pas de `ChatOpenAI` ni `ChatAnthropic`. Un petit modèle de chat LangChain (`ChatKitImpose`)
  traduit les messages et appelle `src/llm.chat`. Le jour J, seul `src/llm.py` change.
- **Départage latence puis tokens** : `create_agent` n'ajoute pas de texte au prompt ; les tokens envoyés restent le
  prompt système + les schémas d'outils, comme avant. À confirmer avec `eval_local`.

### 7.2 Installation

```bash
uv add langchain langgraph            # met à jour pyproject.toml et uv.lock
uv export --no-hashes > requirements.txt
# Variante pip (RHODS / JupyterLab sans uv, ou index PyPI interne) :
pip install "langchain>=1.5" "langgraph>=1.2"
pip install "langchain>=1.5" "langgraph>=1.2" -i https://<index-pypi-interne>/simple
```

Versions testées : `langchain` 1.5.2, `langchain-core` 1.8.5, `langgraph` 1.2.24 (Python 3.12 / 3.13).

### 7.3 `src/lc_chat_model.py` (nouveau) — adaptateur vers le modèle imposé

```python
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
```

### 7.4 `src/tools/lc_tools.py` (nouveau) — outils LangChain générés depuis le registre

```python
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
```

Pourquoi générer plutôt qu'écrire avec `@tool` + Pydantic : une seule source de vérité. Avec `@tool`, il faudrait
recopier chaque description et chaque type dans une classe Pydantic, et toute divergence avec le registre se paierait
en réponses fausses. Le schéma JSON du registre porte déjà les types, les listes fermées et les descriptions.

### 7.5 `src/agent_lc.py` (nouveau) — l'agent LangChain

```python
"""Agent de conformité, version LangChain (create_agent / LangGraph).

Même contrat que src/agent.run : renvoie un AgentResult dont la réponse se termine par une seule « Réponse courte ».
Ce qui est réutilisé tel quel depuis src/agent.py : route(), SYSTEM_PROMPT, finalize(), extract_short().
Ce que LangChain apporte : la boucle d'appel d'outils et l'exécution PARALLÈLE des outils d'un même tour [PERF].
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FTimeout

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from src import db
from src.agent import SYSTEM_PROMPT, AgentResult, QuotaLLMEpuise, extract_short, finalize, route
from src.config import ABSTENTION, MAX_AGENT_STEPS, TIME_BUDGET_S
from src.lc_chat_model import ChatKitImpose
from src.tools.lc_tools import lc_tools

_POOL = ThreadPoolExecutor(max_workers=4)


def _abstention(motif: str) -> str:
    return f"{motif}\nRéponse courte: {ABSTENTION}"


def run(question: str, history: list[dict] | None = None) -> AgentResult:
    t0 = time.time()
    fam = route(question)  # routage conservé : moins d'outils proposés = moins de tokens
    try:
        date_ref = db.date_reference()
    except Exception:  # noqa: BLE001
        date_ref = "inconnue"
    inputs = {"messages": [*(history or []), {"role": "user", "content": question}]}
    # Garde-fou « nombre d'étapes » : chaque tour = 1 nœud modèle + 1 nœud outils.
    config = {"recursion_limit": 2 * MAX_AGENT_STEPS + 1}

    def invoke(familles: set[str] | None) -> dict:
        agent = create_agent(
            model=ChatKitImpose(t0=t0),  # passe par src/llm.chat (modèle imposé)
            tools=lc_tools(familles),
            system_prompt=SYSTEM_PROMPT.format(abst=ABSTENTION, date_ref=date_ref),
        )
        return agent.invoke(inputs, config)

    def invoke_avec_repli() -> dict:
        try:
            return invoke(fam)
        except Exception as e:  # noqa: BLE001
            # Certains fournisseurs (ex. Groq) rejettent l'appel d'un outil hors routage : on réessaie avec tous les outils, une fois.
            if "not in request.tools" not in str(e):
                raise
            fam.update({"interne", "externe", "reglementaire", "mixte"})
            return invoke(None)

    messages: list = []
    try:
        # Garde-fou « temps » : LangGraph n'a pas de budget global, on coupe nous-mêmes à TIME_BUDGET_S.
        state = _POOL.submit(invoke_avec_repli).result(timeout=TIME_BUDGET_S)
        messages = state.get("messages", [])  # [PY-1]
        final = next((m.content for m in reversed(messages) if isinstance(m, AIMessage) and not m.tool_calls), None)
        final = final or _abstention("Pas de conclusion du modèle.")
    except FTimeout:
        final = _abstention("Budget de temps dépassé avant d'avoir une réponse fiable.")
    except QuotaLLMEpuise:
        final = _abstention("Quota du fournisseur LLM atteint (limite de débit) : pas de réponse fiable.")
    except GraphRecursionError:
        final = _abstention("Nombre maximal d'étapes atteint sans conclusion fiable.")
    final = finalize(final if isinstance(final, str) else str(final))  # une seule « Réponse courte », en dernier

    # Trace « preuves » (même format que src/agent.py, pour l'app Streamlit et eval_local)
    calls = {c["id"]: c for m in messages if isinstance(m, AIMessage) for c in m.tool_calls}  # [PY-4]
    trace = [{"step": i, "tool": m.name, "args": calls.get(m.tool_call_id, {}).get("args"),  # [PY-1]
              "output": str(m.content)[:4000], "s": (m.artifact or {}).get("s")}
             for i, m in enumerate(x for x in messages if isinstance(x, ToolMessage))]
    ai = [m for m in messages if isinstance(m, AIMessage)]
    tokens = sum((m.usage_metadata or {}).get("total_tokens", 0) for m in ai)
    return AgentResult(final, extract_short(final), sorted(fam), trace, round(time.time() - t0, 2), tokens, len(ai))
```

### 7.6 Bascule entre les deux moteurs

```python
# src/config.py — ajouter
# Moteur de l'agent : "langchain" (create_agent / LangGraph, choix d'équipe) ou "maison" (boucle historique, en secours).
AGENT_BACKEND = os.getenv("AGENT_BACKEND", "langchain")

# src/agent.py — début de run() ; team_bot.py ne change pas
from src.config import ABSTENTION, AGENT_BACKEND, MAX_AGENT_STEPS, TIME_BUDGET_S

def run(question: str, history: list[dict] | None = None) -> AgentResult:
    if AGENT_BACKEND == "langchain":
        from src import agent_lc  # import tardif : agent_lc réutilise route(), SYSTEM_PROMPT et finalize() de ce module

        return agent_lc.run(question, history)
    ...  # boucle maison inchangée
```

La boucle maison reste disponible en secours (`AGENT_BACKEND=maison`) : si le kit officiel ou le modèle imposé
pose problème avec LangChain le jour J, on rebascule sans toucher au code.

### 7.7 `tests/test_agent_lc.py` (nouveau)

```python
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
```

### 7.8 Ce qui a été vérifié, et ce qui reste à mesurer

| Vérification | Résultat |
|---|---|
| 22 tests (13 existants + 6 bonnes pratiques + 3 LangChain), moteur `langchain` par défaut | ✅ passent — les tests d'agent existants (boucle, attente sur 429, repli Groq) passent **à travers LangChain** |
| Les mêmes 22 tests avec `AGENT_BACKEND=maison` | ✅ passent |
| Avertissements de dépréciation à l'import | aucun |
| Score, latence médiane et tokens réels (`eval_local` avec une clé LLM) | **à mesurer** avant d'abandonner la boucle maison |

Points de vigilance :
- **Le kit officiel** : s'il impose sa propre structure d'agent, on y porte nos outils et notre adaptateur, pas l'inverse.
- **Signature de `llm.chat`** : si elle change le jour J, seul `ChatKitImpose._generate` est à adapter.
- **Délai dépassé** : le fil d'exécution coupé continue en arrière-plan jusqu'à sa fin ; la réponse, elle, est une
  abstention immédiate. Sans effet sur la note, mais à savoir pour lire les journaux.
- **Comptage des tokens** : le compteur de `src/llm.py` est propre à chaque fil d'exécution ; l'adaptateur recopie la
  consommation de chaque appel dans le message, et `agent_lc` l'additionne.

## 8. Checklist pour tout nouvel outil (à reprendre dans `/new-tool`)

- [ ] Nom verbe + objet, en snake_case **[BP-1]**
- [ ] Description : quoi / QUAND / QUAND NE PAS / RENVOIE / PIÈGE **[BP-2][BP-6]**
- [ ] Chaque paramètre : type + description + exemple ; identifiants avec leur format **[BP-3]**
- [ ] `enum` pour toute valeur prise dans une liste connue, générée depuis la source de vérité **[BP-4]**
- [ ] `number` / `boolean` plutôt que `string` ; conversion assurée par `registry.call` **[BP-5][PY-2]**
- [ ] Entrée **par lot** (liste) si l'outil peut être appelé plusieurs fois de suite **[PERF]**
- [ ] Sortie compacte avec ses preuves (`source`, `interroge_le`, `sql`, `count`, `ids`)
- [ ] `.get()` sur toute donnée externe, aucun défaut mutable **[PY-1][PY-3]**
- [ ] Tout décorateur maison utilise `@functools.wraps` **[PY-5]**
- [ ] Un test dans `tests/test_outils.py` passe (type + description + RENVOIE)
- [ ] Ajouté **uniquement dans `registry.py`** : la version LangChain en est générée automatiquement (pas de `@tool` en double)
