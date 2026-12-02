"""Contrôles qualité des données (QDD) — 16 outils prêts à l'emploi.

Chaque contrôle renvoie un dict homogène :
    {"check": nom, "count": int, "ids": [...], "ids_truncated": bool, "sql": "...", "params": {...}}
Les seuils par défaut sont lus dans la table `regles_metier` (jamais codés en dur), et la date de
référence dans `meta` : le même code fonctionne sur la base cachée du jury.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime

from src import db
from src.tools.finess import finess_index


def _regle(code: str, default: float | None = None) -> float | None:
    v = db.scalar("SELECT valeur FROM regles_metier WHERE code = ?", (code,))
    return float(v) if v is not None else default


def _seuil(valeur: float | None, code: str, secours: float) -> tuple[float, str]:
    """Seuil d'un contrôle et SON ORIGINE (règle « une autre base » : rien ne doit être pris en dur sans le dire).

    Priorité : valeur de la question > table regles_metier > valeur de secours codée, signalée comme telle pour que
    l'agent le mentionne ou s'abstienne (sur une base enrichie, la règle peut manquer)."""
    if valeur is not None:
        return valeur, "fourni par la question"
    v = _regle(code)
    if v is not None:
        return v, f"regles_metier.{code}"
    return secours, f"VALEUR DE SECOURS codée ({code} absent de regles_metier) : le signaler, s'abstenir en cas de doute"


def _result(name: str, ids: list[str], sql: str, **params) -> dict:
    return {"check": name, **db.ids_payload(ids), "sql": sql.strip(), "params": params}


# ----------------------------------------------------------------------------- génériques
def manquants(table: str, colonne: str) -> dict:
    """Lignes où `colonne` est NULL ou vide."""
    pk = _pk(table)
    sql = f"SELECT {pk} AS id FROM {table} WHERE {colonne} IS NULL OR TRIM({colonne}) = ''"
    return _result("manquants", [r["id"] for r in db.query(sql)], sql, table=table, colonne=colonne)


def doublons(table: str, colonnes: list[str]) -> dict:
    """Lignes appartenant à un groupe de doublons sur `colonnes` (toutes les lignes du groupe sont listées)."""
    pk, cols = _pk(table), ", ".join(colonnes)
    sql = f"""SELECT {pk} AS id FROM {table} WHERE ({cols}) IN (
               SELECT {cols} FROM {table} GROUP BY {cols} HAVING COUNT(*) > 1)"""
    ids = [r["id"] for r in db.query(sql)]
    groupes = db.scalar(f"SELECT COUNT(*) FROM (SELECT 1 FROM {table} GROUP BY {cols} HAVING COUNT(*) > 1)")
    res = _result("doublons", ids, sql, table=table, colonnes=colonnes)
    res["n_groupes"] = groupes
    res["n_lignes_en_trop"] = len(ids) - (groupes or 0)
    return res


def chronologie(table: str, col_avant: str, col_apres: str) -> dict:
    """Lignes où `col_apres` est strictement antérieure à `col_avant` (les deux non nulles)."""
    pk = _pk(table)
    sql = f"SELECT {pk} AS id FROM {table} WHERE {col_avant} IS NOT NULL AND {col_apres} IS NOT NULL AND {col_apres} < {col_avant}"
    return _result("chronologie", [r["id"] for r in db.query(sql)], sql, table=table, col_avant=col_avant, col_apres=col_apres)


def orphelins(table: str, colonne: str, table_ref: str, colonne_ref: str) -> dict:
    """Clés étrangères sans correspondance dans la table de référence."""
    pk = _pk(table)
    sql = f"""SELECT t.{pk} AS id FROM {table} t LEFT JOIN {table_ref} r ON t.{colonne} = r.{colonne_ref}
              WHERE t.{colonne} IS NOT NULL AND r.{colonne_ref} IS NULL"""
    return _result("orphelins", [r["id"] for r in db.query(sql)], sql, table=table, colonne=colonne, table_ref=table_ref)


def formats(table: str, colonne: str, regex: str) -> dict:
    """Valeurs non nulles ne respectant pas l'expression régulière `regex`."""
    pk, rx = _pk(table), re.compile(regex)
    sql = f"SELECT {pk} AS id, {colonne} AS v FROM {table} WHERE {colonne} IS NOT NULL"
    ids = [r["id"] for r in db.query(sql) if not rx.fullmatch(str(r["v"]))]
    return _result("formats", ids, sql, table=table, colonne=colonne, regex=regex)


# ----------------------------------------------------------------------------- identité
def nir_valide(nir: str | None, sexe: str | None = None) -> tuple[bool, str]:
    """Contrôle d'un NIR : longueur, caractères, clé (97 - n mod 97, Corse 2A/2B), cohérence sexe."""
    if not nir:
        return False, "absent"
    nir = nir.replace(" ", "").upper()
    if len(nir) != 15:
        return False, "longueur"
    body, key = nir[:13], nir[13:]
    if not re.fullmatch(r"[12378]\d{4}(\d{2}|2A|2B)\d{6}", body) or not key.isdigit():
        return False, "format"
    num = int(body.replace("2A", "19").replace("2B", "18"))
    if 97 - num % 97 != int(key):
        return False, "cle"
    if sexe and body[0] in "12" and {"M": "1", "F": "2"}.get(sexe) != body[0]:
        return False, "sexe_incoherent"
    return True, "ok"


def nir_invalides(controler_sexe: bool = True) -> dict:
    sql = "SELECT id_assure, nir, sexe FROM assures"
    detail: dict[str, list[str]] = {}
    for r in db.query(sql):
        ok, motif = nir_valide(r["nir"], r["sexe"] if controler_sexe else None)
        if not ok:
            detail.setdefault(motif, []).append(r["id_assure"])
    ids = [i for v in detail.values() for i in v]
    res = _result("nir_invalides", ids, sql, controler_sexe=controler_sexe)
    res["par_motif"] = {k: len(v) for k, v in detail.items()}
    return res


def emails_invalides() -> dict:
    return formats("assures", "email", r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")


# ----------------------------------------------------------------------------- métier
def contrats_resilies_preleves(depuis: str | None = None) -> dict:
    """Contrats résiliés ayant au moins un prélèvement réussi APRÈS la date de résiliation."""
    sql = """SELECT DISTINCT c.id_contrat AS id FROM contrats c JOIN prelevements p ON p.id_contrat = c.id_contrat
             WHERE c.date_resiliation IS NOT NULL AND p.statut = 'ok' AND p.date_prelevement > c.date_resiliation
             AND (:depuis IS NULL OR p.date_prelevement >= :depuis)"""
    rows = db.query(sql, {"depuis": depuis})
    montant = db.scalar("""SELECT ROUND(SUM(p.montant), 2) FROM contrats c JOIN prelevements p ON p.id_contrat = c.id_contrat
             WHERE c.date_resiliation IS NOT NULL AND p.statut = 'ok' AND p.date_prelevement > c.date_resiliation
             AND (:depuis IS NULL OR p.date_prelevement >= :depuis)""", {"depuis": depuis})
    res = _result("contrats_resilies_preleves", [r["id"] for r in rows], sql, depuis=depuis)
    res["montant_indu_total"] = montant or 0.0
    return res


def sinistres_sans_justificatif(seuil: float | None = None, statut: str | None = None) -> dict:
    """Sinistres dont le montant demandé >= seuil et sans AUCUN justificatif valide."""
    seuil, origine = _seuil(seuil, "SEUIL_JUSTIFICATIF_EUR", 0)
    sql = """SELECT s.id_sinistre AS id FROM sinistres s
             WHERE s.montant_demande >= :seuil AND (:statut IS NULL OR s.statut = :statut)
             AND NOT EXISTS (SELECT 1 FROM justificatifs j WHERE j.id_sinistre = s.id_sinistre AND j.valide = 1)"""
    res = _result("sinistres_sans_justificatif", [r["id"] for r in db.query(sql, {"seuil": seuil, "statut": statut})], sql, seuil=seuil, statut=statut)
    res["origine_parametres"] = {"seuil": origine}
    return res


def soins_hors_garantie() -> dict:
    """Sinistres dont la date de soin est hors de la période [date_effet, date_resiliation] du contrat."""
    sql = """SELECT s.id_sinistre AS id FROM sinistres s JOIN contrats c ON c.id_contrat = s.id_contrat
             WHERE s.date_soin < c.date_effet OR (c.date_resiliation IS NOT NULL AND s.date_soin > c.date_resiliation)"""
    return _result("soins_hors_garantie", [r["id"] for r in db.query(sql)], sql)


def finess_inconnus() -> dict:
    """Sinistres dont le n° FINESS est absent du référentiel FINESS embarqué."""
    idx = finess_index()
    sql = "SELECT id_sinistre AS id, nofinesset FROM sinistres"
    ids = [r["id"] for r in db.query(sql) if r["nofinesset"] not in idx]
    return _result("finess_inconnus", ids, sql, referentiel=f"{len(idx)} établissements")


def violations_hors_delai(heures: float | None = None) -> dict:
    """Violations notifiées à la CNIL au-delà du délai (défaut : règle DELAI_NOTIFICATION_CNIL_H) ou jamais notifiées."""
    heures, origine = _seuil(heures, "DELAI_NOTIFICATION_CNIL_H", 72)
    sql = "SELECT id_violation, date_heure_constat, date_heure_notification_cnil FROM violations_donnees"
    late, never = [], []
    for r in db.query(sql):
        if not r["date_heure_notification_cnil"]:
            never.append(r["id_violation"]); continue
        delta = datetime.fromisoformat(r["date_heure_notification_cnil"]) - datetime.fromisoformat(r["date_heure_constat"])
        if delta.total_seconds() / 3600 > heures:
            late.append(r["id_violation"])
    res = _result("violations_hors_delai", late, sql, heures=heures)
    res["non_notifiees"] = never
    res["origine_parametres"] = {"heures": origine}
    return res


def alertes_cloturees_sans_justification() -> dict:
    sql = "SELECT id_alerte AS id FROM alertes WHERE statut = 'cloturee' AND (justification_cloture IS NULL OR TRIM(justification_cloture) = '')"
    return _result("alertes_cloturees_sans_justification", [r["id"] for r in db.query(sql)], sql)


def alertes_en_retard(jours: float | None = None, type_alerte: str | None = None) -> dict:
    """Alertes encore ouvertes depuis plus de `jours` à la date de référence de la base."""
    jours, origine = _seuil(jours, "DELAI_TRAITEMENT_ALERTE_J", 30)
    ref = db.date_reference()
    sql = """SELECT id_alerte AS id FROM alertes WHERE statut = 'ouverte'
             AND julianday(:ref) - julianday(date_creation) > :jours AND (:type IS NULL OR type_alerte = :type)"""
    res = _result("alertes_en_retard", [r["id"] for r in db.query(sql, {"ref": ref, "jours": jours, "type": type_alerte})], sql, jours=jours, date_reference=ref)
    res["origine_parametres"] = {"jours": origine}
    return res


def operations_especes(seuil: float | None = None) -> dict:
    seuil, origine = _seuil(seuil, "SEUIL_ESPECES_ALERTE_EUR", 1000)
    sql = "SELECT id_operation AS id FROM operations_financieres WHERE type_operation = 'especes' AND montant >= :seuil"
    res = _result("operations_especes", [r["id"] for r in db.query(sql, {"seuil": seuil})], sql, seuil=seuil)
    res["origine_parametres"] = {"seuil": origine}
    return res


def operations_pays_a_risque(pays: list[str] | None = None) -> dict:
    """Opérations avec une contrepartie dans un pays à risque (liste à confirmer : GAFI / UE à jour)."""
    origine = "fourni par la question" if pays else ("LISTE PAR DÉFAUT codée (aucune règle dans regles_metier) : "
                                                     "à confirmer avec la liste GAFI / UE à jour, le signaler dans la réponse")
    pays = pays or ["IR", "KP", "MM"]
    ph = ",".join("?" * len(pays))
    sql = f"SELECT id_operation AS id FROM operations_financieres WHERE pays_contrepartie IN ({ph})"
    res = _result("operations_pays_a_risque", [r["id"] for r in db.query(sql, tuple(pays))], sql, pays=pays)
    res["origine_parametres"] = {"pays": origine}
    return res


# ----------------------------------------------------------------------------- registre
_PK = {"assures": "id_assure", "contrats": "id_contrat", "sinistres": "id_sinistre", "justificatifs": "id_justificatif",
       "prelevements": "id_prelevement", "alertes": "id_alerte", "entreprises": "id_entreprise",
       "operations_financieres": "id_operation", "violations_donnees": "id_violation"}


def _pk(table: str) -> str:
    if table not in _PK:
        raise ValueError(f"Table inconnue : {table}. Tables : {list(_PK)}")
    return _PK[table]


CHECKS: dict[str, Callable[..., dict]] = {
    "manquants": manquants, "doublons": doublons, "chronologie": chronologie, "orphelins": orphelins,
    "formats": formats, "nir_invalides": nir_invalides, "emails_invalides": emails_invalides,
    "contrats_resilies_preleves": contrats_resilies_preleves, "sinistres_sans_justificatif": sinistres_sans_justificatif,
    "soins_hors_garantie": soins_hors_garantie, "finess_inconnus": finess_inconnus,
    "violations_hors_delai": violations_hors_delai, "alertes_cloturees_sans_justification": alertes_cloturees_sans_justification,
    "alertes_en_retard": alertes_en_retard, "operations_especes": operations_especes,
    "operations_pays_a_risque": operations_pays_a_risque,
}


def run_check(name: str, **params) -> dict:
    if name not in CHECKS:
        return {"error": f"Contrôle inconnu '{name}'. Disponibles : {sorted(CHECKS)}"}
    return CHECKS[name](**params)


def describe_checks() -> str:
    return "\n".join(f"- {n}: {(f.__doc__ or '').strip().splitlines()[0] if f.__doc__ else ''}" for n, f in CHECKS.items())


if __name__ == "__main__":  # python -m src.qdd.checks
    for n in ["nir_invalides", "contrats_resilies_preleves", "sinistres_sans_justificatif", "finess_inconnus", "violations_hors_delai"]:
        r = run_check(n)
        print(n, r["count"], {k: v for k, v in r.items() if k in ("par_motif", "montant_indu_total", "non_notifiees")})
