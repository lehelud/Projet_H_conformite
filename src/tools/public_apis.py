"""Sources publiques interrogées en direct : Sirene (Annuaire des entreprises), BODACC, gels d'avoirs.

Principes :
- appels par LOT et en parallèle (un outil qui vérifie 50 prestataires en un appel vaut mieux que 50 appels) ;
- cache disque (data/cache) pour la latence et la reproductibilité ;
- chaque réponse porte sa source (URL) et la date d'interrogation, pour citer « preuves à l'appui » ;
- en cas d'erreur réseau : on renvoie {"error": ...} — l'agent doit alors S'ABSTENIR plutôt qu'inventer.

⚠️ Endpoints et formats à valider au jalon H+1:00 (ils peuvent évoluer).
"""
from __future__ import annotations

import hashlib
import json
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx

from src.config import CACHE_DIR, HTTP_TIMEOUT_S
from src.tools.finess import finess_lookup

SIRENE_URL = "https://recherche-entreprises.api.gouv.fr/search"
BODACC_URL = "https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/annonces-commerciales/records"
GELS_URL = "https://gels-avoirs.dgtresor.gouv.fr/ApiPublic/api/v1/publication/derniere-publication-fichier-json"

_client = httpx.Client(timeout=HTTP_TIMEOUT_S, headers={"User-Agent": "hackathon-conformite-bot/0.1"})


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _cached_get(url: str, params: dict | None = None, ttl_s: int = 6 * 3600) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(json.dumps([url, params], sort_keys=True).encode()).hexdigest()
    path = CACHE_DIR / f"{key}.json"
    if path.exists() and time.time() - path.stat().st_mtime < ttl_s:
        return json.loads(path.read_text(encoding="utf-8"))
    for attempt in range(3):
        r = _client.get(url, params=params)
        if r.status_code == 429:  # limite de débit : on attend un peu
            time.sleep(1.5 * (attempt + 1)); continue
        r.raise_for_status()
        data = r.json()
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data
    raise RuntimeError("429 persistant")


# ----------------------------------------------------------------------------- Sirene
def sirene_search(q: str, per_page: int = 5) -> dict:
    """Recherche une entreprise par SIREN, SIRET ou nom. Signale les homonymes (plusieurs résultats)."""
    try:
        data = _cached_get(SIRENE_URL, {"q": q, "per_page": per_page, "page": 1})
    except Exception as e:  # noqa: BLE001
        return {"error": f"Sirene indisponible : {e}", "source": SIRENE_URL}
    res = []
    for e in data.get("results", []):
        siege = e.get("siege") or {}
        res.append({"siren": e.get("siren"), "nom": e.get("nom_complet"),
                    "etat_administratif": e.get("etat_administratif"),  # A = actif, C = cessé
                    "date_creation": e.get("date_creation"), "date_fermeture": e.get("date_fermeture"),
                    "siege_siret": siege.get("siret"), "siege_etat": siege.get("etat_administratif"),
                    "activite_principale": e.get("activite_principale"),
                    "etablissements_correspondants": [
                        {"siret": m.get("siret"), "etat": m.get("etat_administratif"), "date_fermeture": m.get("date_fermeture"),
                         "adresse": m.get("adresse")} for m in (e.get("matching_etablissements") or [])][:5]})
    return {"source": f"{SIRENE_URL}?q={q}", "interroge_le": _now(), "total": data.get("total_results"),
            "homonymes_possibles": (data.get("total_results") or 0) > 1, "resultats": res}


def sirene_etablissement(siret: str) -> dict:
    """État d'un établissement précis (ouvert/fermé, date de fermeture)."""
    r = sirene_search(siret, per_page=1)
    if "error" in r or not r["resultats"]:
        return {**r, "siret": siret, "trouve": False}
    ent = r["resultats"][0]
    etab = next((m for m in ent["etablissements_correspondants"] if m["siret"] == siret), None)
    return {"source": r["source"], "interroge_le": r["interroge_le"], "siret": siret, "trouve": True,
            "siren": ent["siren"], "nom": ent["nom"], "entreprise_etat": ent["etat_administratif"],
            "etablissement_etat": (etab or {}).get("etat"), "etablissement_date_fermeture": (etab or {}).get("date_fermeture")}


# ----------------------------------------------------------------------------- BODACC
def bodacc_procedures(siren: str, limit: int = 20) -> dict:
    """Annonces BODACC d'un SIREN, en particulier les procédures collectives (sauvegarde, redressement, liquidation)."""
    siren = siren.replace(" ", "")
    params = {"where": f'registre like "{siren}"', "order_by": "dateparution desc", "limit": limit}
    try:
        data = _cached_get(BODACC_URL, params)
    except Exception as e:  # noqa: BLE001
        return {"error": f"BODACC indisponible : {e}", "source": BODACC_URL}
    annonces = []
    for rec in data.get("results", []):
        jugement = rec.get("jugement")
        if isinstance(jugement, str):
            try:
                jugement = json.loads(jugement)
            except ValueError:
                jugement = {"texte": jugement}
        annonces.append({"date_parution": rec.get("dateparution"), "famille": rec.get("familleavis_lib"),
                         "nature_jugement": (jugement or {}).get("nature"), "date_jugement": (jugement or {}).get("date"),
                         "tribunal": rec.get("tribunal"), "url": rec.get("url_complete")})
    pc = [a for a in annonces if (a["famille"] or "").lower().startswith("procédure")]
    return {"source": f"{BODACC_URL}?where=registre like {siren}", "interroge_le": _now(), "siren": siren,
            "n_annonces": len(annonces), "procedures_collectives": pc, "derniere_procedure": pc[0] if pc else None}


# ----------------------------------------------------------------------------- Gels d'avoirs
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return " ".join(s.replace("-", " ").split())


def _gels_registre() -> list[dict]:
    data = _cached_get(GELS_URL, ttl_s=24 * 3600)
    pubs = (data.get("Publications") or {}).get("PublicationDetail") or []
    out = []
    for p in pubs:
        prenoms, alias = [], []
        for det in p.get("RegistreDetail") or []:
            for v in det.get("Valeur") or []:
                if det.get("TypeChamp") == "PRENOM":
                    prenoms.append(v.get("Prenom", ""))
                elif det.get("TypeChamp") == "ALIAS":
                    alias.append(v.get("Alias", ""))
        out.append({"id": p.get("IdRegistre"), "nature": p.get("Nature"), "nom": p.get("Nom"),
                    "prenoms": prenoms, "alias": alias,
                    "_keys": {_norm(p.get("Nom", "")), *(_norm(f"{pr} {p.get('Nom', '')}") for pr in prenoms), *(_norm(a) for a in alias)}})
    return out


def gels_avoirs_check(personnes: list[dict]) -> dict:
    """Criblage par lot contre le registre national des gels d'avoirs (DG Trésor).
    personnes = [{"id": "<id_assure>", "nom": "DUPONT", "prenom": "Jean"}, ...]
    Correspondance exacte normalisée (nom seul ou prénom+nom) : un « match » est une ALERTE à analyser, pas une preuve
    d'identité (homonymie) ; rapprocher avec la date de naissance avant toute conclusion."""
    try:
        reg = _gels_registre()
    except Exception as e:  # noqa: BLE001
        return {"error": f"Registre des gels indisponible : {e}", "source": GELS_URL}
    hits = []
    for pers in personnes:
        full, nom = _norm(f"{pers.get('prenom', '')} {pers.get('nom', '')}"), _norm(pers.get("nom", ""))
        for e in reg:
            if full in e["_keys"] or (pers.get("prenom") is None and nom in e["_keys"]):
                hits.append({"personne": pers, "registre_id": e["id"], "nature": e["nature"], "nom_registre": e["nom"], "prenoms_registre": e["prenoms"]})
    return {"source": GELS_URL, "interroge_le": _now(), "taille_registre": len(reg), "n_controles": len(personnes),
            "n_correspondances": len(hits), "correspondances": hits[:100]}


# ----------------------------------------------------------------------------- chaîne FINESS -> Sirene -> BODACC
def verifier_prestataires(numeros_finess: list[str], max_workers: int = 8) -> dict:
    """En UN appel : pour chaque FINESS, fiche FINESS + état Sirene de l'établissement + procédures BODACC.
    Renvoie aussi la liste des prestataires « à risque » (fermés, en procédure collective, ou inconnus)."""
    fin = finess_lookup(sorted(set(numeros_finess)))

    def one(item):
        nof, fiche = item
        siret = fiche.get("siret")
        out = {"nofinesset": nof, "raison_sociale": fiche.get("raison_sociale"), "siret": siret, "siren": fiche.get("siren")}
        if siret:
            out["sirene"] = sirene_etablissement(siret)
            out["bodacc"] = bodacc_procedures(siret[:9], limit=10)
        return out

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        details = list(ex.map(one, fin["trouves"].items()))
    a_risque = []
    for dct in details:
        s, b = dct.get("sirene") or {}, dct.get("bodacc") or {}
        motifs = []
        if s.get("etablissement_etat") == "F" or s.get("entreprise_etat") == "C":
            motifs.append(f"fermé (Sirene, {s.get('etablissement_date_fermeture') or 'date n.c.'})")
        if b.get("derniere_procedure"):
            motifs.append(f"procédure collective BODACC : {b['derniere_procedure'].get('nature_jugement')}")
        if s.get("error") or b.get("error"):
            motifs.append("vérification incomplète (erreur API)")
        if motifs:
            a_risque.append({"nofinesset": dct["nofinesset"], "raison_sociale": dct["raison_sociale"], "motifs": motifs})
    return {"sources": ["FINESS local", SIRENE_URL, BODACC_URL], "interroge_le": _now(),
            "n_verifies": len(details), "finess_inconnus": fin["inconnus"], "a_risque": a_risque, "details": details}
