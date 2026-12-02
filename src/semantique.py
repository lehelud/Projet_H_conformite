"""Modèle sémantique du bot : ce que l'agent sait, voit et peut faire, sous forme de données affichables.

Tout est LU depuis les sources de vérité (aucune description recopiée à la main) :
  - données internes  : data/interne/schema.sql (commentaires de colonnes) + base (nombre de lignes, regles_metier)
  - routage           : src/agent.ROUTES
  - outils            : src/tools/registry.TOOLS (nom, description, schéma des paramètres, familles)
  - sources externes  : src/tools/public_apis (URL), référentiel FINESS, corpus réglementaire
Utilisé par l'onglet « Modèle sémantique » de app_streamlit.py.
"""
from __future__ import annotations

import json
import re
from collections import Counter

from src import db
from src.agent import ROUTES, SYSTEM_PROMPT
from src.config import ABSTENTION, CORPUS_PATH, DB_PATH, FINESS_PATH, ROOT
from src.tools import public_apis, registry

SCHEMA_SQL = ROOT / "data" / "interne" / "schema.sql"

_TABLE = re.compile(r"^\s*CREATE TABLE (\w+)\s*\((.*)$", re.IGNORECASE)
_COL = re.compile(r"(\w+)\s+(TEXT|INTEGER|REAL)(\s+PRIMARY KEY)?", re.IGNORECASE)
_SECTIONS = ("QUAND NE PAS", "QUAND", "RENVOIE", "PIÈGE")


def _comment(line: str) -> tuple[str, str]:
    code, _, com = line.partition("--")
    return code, com.strip()


def dictionnaire() -> list[dict]:
    """Tables et colonnes de la base interne, avec leur sens (commentaires de schema.sql) et leur rôle (PK / FK)."""
    tables: list[dict] = []
    if not SCHEMA_SQL.exists():
        return tables
    for line in SCHEMA_SQL.read_text(encoding="utf-8").splitlines():
        code, com = _comment(line)
        if m := _TABLE.match(code):
            tables.append({"table": m.group(1), "description": com, "colonnes": []})
            code = m.group(2)  # une table sur une seule ligne (ex. meta) déclare ses colonnes ici
        if not tables:
            continue
        cols = _COL.findall(code)
        for i, (nom, typ, pk) in enumerate(cols):
            # sur une ligne à plusieurs colonnes (« nom TEXT, prenom TEXT »), le commentaire vaut pour la dernière
            desc = com if i == len(cols) - 1 else ""
            tables[-1]["colonnes"].append({"colonne": nom, "type": typ.upper(), "pk": bool(pk.strip()), "description": desc})
    pks = {c["colonne"]: t["table"] for t in tables for c in t["colonnes"] if c["pk"]}  # [PY-4]
    for t in tables:
        for c in t["colonnes"]:
            cible = re.search(r"->\s*(\w+)", c["description"])
            if "FINESS" in c["description"] and "->" in c["description"]:
                c["fk"] = "FINESS (référentiel externe)"  # lien vers une source publique, pas vers une table
            elif cible and cible.group(1) in {x["table"] for x in tables}:
                c["fk"] = cible.group(1)
            elif not c["pk"] and c["colonne"] in pks and pks[c["colonne"]] != t["table"]:
                c["fk"] = pks[c["colonne"]]  # même nom que la clé primaire d'une autre table
            c["role"] = "clé primaire" if c["pk"] else (f"→ {c['fk']}" if c.get("fk") else "")
    try:
        with db.connect() as con:
            for t in tables:
                t["lignes"] = con.execute(f"SELECT COUNT(*) FROM {t['table']}").fetchone()[0]
    except Exception:  # noqa: BLE001
        pass
    return tables


def relations() -> list[tuple[str, str, str]]:
    """(table source, colonne, table cible) pour le diagramme entités-relations."""
    return [(t["table"], c["colonne"], c["fk"]) for t in dictionnaire() for c in t["colonnes"] if c.get("fk")]


def dot_donnees() -> str:
    """Diagramme entités-relations au format DOT (rendu par st.graphviz_chart, sans dépendance Python)."""
    lignes = ['digraph G { rankdir=LR; node [shape=box, style="rounded,filled", fillcolor="#F4F4F4", fontname="Helvetica"];',
              'edge [color="#7A7A7A", fontname="Helvetica", fontsize=10];']
    for t in dictionnaire():
        if t["table"] not in ("meta",):
            lignes.append(f'"{t["table"]}" [label="{t["table"]}\\n{t.get("lignes", "?")} lignes"];')
    for src, col, cible in relations():
        couleur = ', color="#FF8200", fontcolor="#FF8200"' if "FINESS" in cible else ""
        lignes.append(f'"{src}" -> "{cible}" [label="{col}"{couleur}];')
    return "\n".join(lignes) + "\n}"


def dot_boucle() -> str:
    """Schéma de la boucle de l'agent au format DOT."""
    return """digraph G { rankdir=LR; node [shape=box, style="rounded,filled", fontname="Helvetica", fillcolor="#F4F4F4"];
edge [color="#7A7A7A"];
q [label="Question", fillcolor="#3C3C3C", fontcolor="white"];
tb [label="team_bot.answer\\n(contrat jury)", fillcolor="#FADCF5"];
r [label="Routage\\nmots-clés → familles", fillcolor="#FF8200", fontcolor="white"];
o [label="Outils proposés\\n(sous-ensemble du registre)"];
l [label="LLM imposé\\n(src/llm.chat)\\nchoisit un outil ou conclut", fillcolor="#3C3C3C", fontcolor="white"];
x [label="Exécution des outils\\nregistry.call\\n(conversion, erreurs, troncature)"];
g [label="Garde-fous\\nbudget · étapes · Réponse courte", fillcolor="#FADCF5"];
a [label="Réponse + preuves", fillcolor="#FF8200", fontcolor="white"];
q -> tb -> r -> o -> l; l -> x [label="appel"]; x -> l [label="résultat"]; l -> g [label="conclut"]; g -> a;
}"""


def routage() -> list[dict]:
    return [{"famille": f, "mots_cles": kws, "outils": [s["function"]["name"] for s in registry.schemas({f})]}
            for f, kws in ROUTES.items()]


def _sections(desc: str) -> dict[str, str]:
    """Découpe une description d'outil en « Rôle / QUAND / QUAND NE PAS / RENVOIE / PIÈGE »."""
    motif = re.compile(r"\b(" + "|".join(map(re.escape, _SECTIONS)) + r")\s*:")
    morceaux = motif.split(desc)
    out = {"Rôle": morceaux[0].strip()}
    for cle, val in zip(morceaux[1::2], morceaux[2::2], strict=False):
        out[cle.capitalize()] = (out.get(cle.capitalize(), "") + " " + val.strip()).strip()
    return out


def _params(props: dict, requis: list[str], prefixe: str = "") -> list[dict]:
    lignes = []
    for nom, spec in props.items():
        typ = spec.get("type", "")
        if typ == "array":
            typ = f"liste de {spec.get('items', {}).get('type', '?')}"
        lignes.append({"paramètre": prefixe + nom, "type": typ, "obligatoire": "oui" if nom in requis else "",
                       "description": spec.get("description", ""), "valeurs permises": ", ".join(spec.get("enum", []))})
        lignes += _params(spec.get("properties", {}), spec.get("required", []), prefixe + nom + ".")
        lignes += _params(spec.get("items", {}).get("properties", {}), spec.get("items", {}).get("required", []),
                          prefixe + nom + "[].")
    return lignes


def outils() -> list[dict]:
    """Chaque outil tel que le LLM le voit : description découpée, paramètres à plat, schéma JSON brut."""
    res = []
    for nom, (schema, _fn, familles) in registry.TOOLS.items():
        f = schema["function"]
        res.append({"nom": nom, "familles": sorted(familles), "sections": _sections(f["description"]),
                    "parametres": _params(f["parameters"]["properties"], f["parameters"]["required"]),
                    "schema": schema, "taille": len(json.dumps(schema, ensure_ascii=False))})
    return res


def regles_metier() -> list[dict]:
    try:
        return db.query("SELECT code, libelle, valeur, unite, source FROM regles_metier ORDER BY code")
    except Exception:  # noqa: BLE001
        return []


def sources() -> list[dict]:
    return [
        {"source": "Base interne mutuelle", "nature": "fictive (générée)", "accès": f"SQLite en lecture seule : {DB_PATH.name}",
         "outils": "describe_schema, sql_query, run_check, regles_metier"},
        {"source": "FINESS (établissements de santé)", "nature": "réelle", "accès": f"fichier local : {FINESS_PATH.name}",
         "outils": "finess_lookup, finess_search, verifier_prestataires"},
        {"source": "Sirene (Annuaire des entreprises)", "nature": "réelle, en direct", "accès": public_apis.SIRENE_URL,
         "outils": "sirene_search, verifier_prestataires"},
        {"source": "BODACC (procédures collectives)", "nature": "réelle, en direct", "accès": public_apis.BODACC_URL,
         "outils": "bodacc_procedures, verifier_prestataires"},
        {"source": "Registre des gels d'avoirs (DG Trésor)", "nature": "réelle, en direct", "accès": public_apis.GELS_URL,
         "outils": "gels_avoirs_check"},
        {"source": "Corpus réglementaire", "nature": "réel ou fiches repères", "accès": f"fichier local : {CORPUS_PATH.name}",
         "outils": "reg_search, reg_article"},
    ]


def corpus() -> list[dict]:
    """Articles du corpus par texte, en distinguant texte officiel et fiche repère (paraphrase)."""
    if not CORPUS_PATH.exists():
        return []
    docs = [json.loads(ligne) for ligne in CORPUS_PATH.read_text(encoding="utf-8").splitlines() if ligne.strip()]
    c = Counter((d["code"], bool(d.get("officiel", True))) for d in docs)  # [PY-1]
    codes = sorted({code for code, _ in c})
    return [{"texte": code, "articles officiels": c[(code, True)], "fiches repères": c[(code, False)]} for code in codes]


def prompt_systeme() -> str:
    try:
        date_ref = db.date_reference()
    except Exception:  # noqa: BLE001
        date_ref = "inconnue"
    return SYSTEM_PROMPT.format(abst=ABSTENTION, date_ref=date_ref)
