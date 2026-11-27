"""Génère la base interne FICTIVE de la mutuelle (SQLite + CSV).

- Déterministe via --seed : changer la graine produit une "autre base" de même schéma,
  exactement ce que fera le jury (notation sur une base différente).
- Les sinistres pointent vers de VRAIS numéros FINESS (échantillon embarqué, ou fichier
  national complet si --finess est fourni), plus quelques FINESS inconnus (piège de jointure).
- Des anomalies sont injectées volontairement ; leur nombre est écrit dans
  data/interne/_manifest_anomalies.json (pour le debug humain uniquement : le bot ne doit
  JAMAIS lire ce fichier).

Usage :
    python scripts/generate_internal_db.py                      # base de dev (seed 42)
    python scripts/generate_internal_db.py --seed 7 --out data/interne_variante
    python scripts/generate_internal_db.py --finess data/public/finess/etalab-cs1100502-stock.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATE_REF = date(2026, 10, 31)  # date d'arrêté de la base

PRENOMS_F = ["Marie", "Camille", "Léa", "Chloé", "Inès", "Manon", "Sarah", "Julie", "Emma", "Nathalie",
             "Sophie", "Isabelle", "Claire", "Aurélie", "Fatima", "Amina", "Lucie", "Anne", "Élodie", "Zoé"]
PRENOMS_M = ["Thomas", "Nicolas", "Julien", "Lucas", "Hugo", "Karim", "Mehdi", "Antoine", "Pierre", "Louis",
             "Maxime", "Paul", "Yanis", "Olivier", "Éric", "Christophe", "David", "Romain", "Kevin", "Bruno"]
NOMS = ["Martin", "Bernard", "Dubois", "Thomas", "Robert", "Richard", "Petit", "Durand", "Leroy", "Moreau",
        "Simon", "Laurent", "Lefebvre", "Michel", "Garcia", "David", "Bertrand", "Roux", "Vincent", "Fournier",
        "Morel", "Girard", "André", "Lefèvre", "Mercier", "Dupont", "Lambert", "Bonnet", "François", "Martinez",
        "Legrand", "Garnier", "Faure", "Rousseau", "Blanc", "Guerin", "Muller", "Henry", "Roussel", "Nicolas",
        "Perrin", "Morin", "Mathieu", "Clément", "Gauthier", "Dumont", "Lopez", "Fontaine", "Chevalier", "Robin"]
DEPTS = ["75", "77", "78", "91", "92", "93", "94", "95", "35", "44", "69", "13", "33", "59", "2A", "2B"]
PRODUITS = [  # (code, libellé, type, cotisation mensuelle de base)
    ("SANTE_ESS", "Santé Essentielle", "individuel", 38.0),
    ("SANTE_CONF", "Santé Confort", "individuel", 62.0),
    ("SANTE_PREM", "Santé Premium", "individuel", 95.0),
    ("SANTE_COLL", "Santé Collective Entreprise", "collectif", 48.0),
    ("PREV_IJ", "Prévoyance Indemnités Journalières", "individuel", 21.0),
]
ACTES_PAR_CATEGORIE = {
    "620": [("PHARMACIE", 5, 180)],
    "124": [("DENTAIRE", 40, 2500), ("CONSULTATION", 25, 120)],
    "365": [("HOSPITALISATION", 300, 9000), ("CONSULTATION", 25, 150)],
    "500": [("HEBERGEMENT_EHPAD", 800, 3500)],
    "246": [("CONSULTATION", 25, 80)],
    "192": [("REEDUCATION", 60, 900)],
}
TYPES_JUSTIF = {"PHARMACIE": "ordonnance", "DENTAIRE": "devis_dentaire", "CONSULTATION": "feuille_de_soins",
                "HOSPITALISATION": "facture_hospitaliere", "HEBERGEMENT_EHPAD": "facture", "REEDUCATION": "prescription"}
PAYS_RISQUE = ["IR", "KP", "MM"]  # liste GAFI « appel à l'action » (à vérifier le jour J)
PAYS_AUTRES = ["FR"] * 40 + ["BE", "ES", "PT", "MA", "DZ", "TN", "DE", "IT", "CH"]


# ---------------------------------------------------------------------------- utilitaires
def d(x: date | None) -> str | None:
    return x.isoformat() if x else None


def rand_date(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, max(0, (end - start).days)))


def nir_key(body13: str) -> int:
    num = body13.replace("2A", "19").replace("2B", "18")
    return 97 - int(num) % 97


def make_nir(rng: random.Random, sexe: str, naissance: date, dept: str) -> str:
    body = f"{1 if sexe == 'M' else 2}{naissance.year % 100:02d}{naissance.month:02d}{dept}{rng.randint(1, 990):03d}{rng.randint(1, 999):03d}"
    return body + f"{nir_key(body):02d}"


def luhn_ok(s: str) -> bool:
    tot = 0
    for i, c in enumerate(reversed(s)):
        v = int(c) * (2 if i % 2 else 1)
        tot += v - 9 if v > 9 else v
    return tot % 10 == 0


def fake_siren(rng: random.Random) -> str:
    """SIREN au format valide (Luhn) mais FICTIF : ne pas l'interroger comme une vraie entreprise."""
    while True:
        s = "9" + "".join(str(rng.randint(0, 9)) for _ in range(8))  # préfixe 9 = repère « fictif »
        if luhn_ok(s):
            return s


def load_finess(path: Path, rng: random.Random, n_max: int = 400) -> list[dict]:
    rows: list[dict] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        sample = f.read(4096)
        f.seek(0)
        if sample.startswith("structureet") or ";" in sample and "nofinesset" not in sample.split("\n")[0]:
            # Format national brut etalab-cs1100502 : pas d'en-tête, 1re colonne = "structureet"
            for r in csv.reader(f, delimiter=";"):
                if not r or r[0] != "structureet":
                    continue
                cat = r[18] if len(r) > 18 else ""
                if cat in ACTES_PAR_CATEGORIE:
                    rows.append({"nofinesset": r[1], "categorie_code": cat, "raison_sociale": r[3], "siret": r[22] if len(r) > 22 else ""})
        else:
            rows = list(csv.DictReader(f, delimiter=";"))
    rows = [r for r in rows if r["categorie_code"] in ACTES_PAR_CATEGORIE]
    rng.shuffle(rows)
    return rows[:n_max]


# ---------------------------------------------------------------------------- génération
def generate(seed: int, out: Path, finess_path: Path, n_assures: int) -> dict:
    rng = random.Random(seed)
    manifest: dict[str, int | str] = {"seed": seed, "date_reference": DATE_REF.isoformat()}
    finess = load_finess(finess_path, rng)
    finess_inconnus = [f"{rng.choice(['75', '78', '91'])}0{rng.randint(1000000, 9999999)}"[:9] for _ in range(3)]

    # --- entreprises clientes (contrats collectifs) : FICTIVES
    entreprises = []
    for i in range(1, 41):
        entreprises.append({
            "id_entreprise": f"E{i:04d}", "siren": fake_siren(rng),
            "raison_sociale": f"{rng.choice(['SAS', 'SARL', 'SA', 'SCOP'])} {rng.choice(NOMS).upper()} {rng.choice(['INDUSTRIE', 'SERVICES', 'CONSEIL', 'TRANSPORTS', 'BTP', 'NEGOCE'])}",
            "effectif": rng.choice([8, 15, 32, 60, 120, 250]), "code_postal": f"{rng.choice(DEPTS[:8])}{rng.randint(0, 999):03d}".replace("2A", "20").replace("2B", "20"),
            "date_creation_client": d(rand_date(rng, date(2015, 1, 1), date(2025, 6, 1))),
        })
    # homonymes volontaires (piège)
    entreprises[1]["raison_sociale"] = entreprises[0]["raison_sociale"]
    manifest["entreprises_homonymes"] = 2

    # --- assurés
    assures = []
    nir_invalides = 0
    for i in range(1, n_assures + 1):
        sexe = rng.choice("MF")
        naissance = rand_date(rng, date(1940, 1, 1), date(2006, 12, 31))
        dept = rng.choice(DEPTS)
        nir = make_nir(rng, sexe, naissance, dept)
        r = rng.random()
        if r < 0.012:                       # clé fausse
            nir = nir[:13] + f"{(int(nir[13:]) + 7) % 97:02d}"; nir_invalides += 1
        elif r < 0.018:                     # longueur fausse
            nir = nir[:14]; nir_invalides += 1
        elif r < 0.024:                     # sexe incohérent (clé recalculée => format valide !)
            body = ("2" if sexe == "M" else "1") + nir[1:13]
            nir = body + f"{nir_key(body):02d}"; nir_invalides += 1
        prenom = rng.choice(PRENOMS_M if sexe == "M" else PRENOMS_F)
        nom = rng.choice(NOMS)
        email = f"{prenom.lower()}.{nom.lower()}{rng.randint(1, 99)}@example.org"
        if rng.random() < 0.03:
            email = None
        elif rng.random() < 0.02:
            email = email.replace("@", "")  # format invalide
        assures.append({
            "id_assure": f"A{i:06d}", "nir": nir, "nom": nom, "prenom": prenom, "sexe": sexe,
            "date_naissance": d(naissance), "code_postal": (dept.replace("2A", "20").replace("2B", "20") + f"{rng.randint(0, 999):03d}"),
            "pays_residence": rng.choice(PAYS_AUTRES), "email": email,
            "telephone": None if rng.random() < 0.04 else f"0{rng.choice('67')}{rng.randint(10000000, 99999999)}",
            "ppe": 1 if rng.random() < 0.006 else 0,
            "date_creation": None,
        })
    manifest["nir_invalides"] = nir_invalides
    # doublons d'assurés (même NIR, deux fiches)
    for _ in range(4):
        src = assures[rng.randrange(len(assures))]
        dup = dict(src); dup["id_assure"] = f"A{len(assures) + 1:06d}"; dup["email"] = None
        assures.append(dup)
    manifest["assures_doublons_nir"] = 4

    # --- contrats
    contrats = []
    n_c = 0
    for a in assures:
        for _ in range(1 if rng.random() < 0.8 else 2):
            n_c += 1
            prod = rng.choice(PRODUITS)
            effet = rand_date(rng, date(2018, 1, 1), date(2026, 6, 1))
            statut, resil, motif = "actif", None, None
            if rng.random() < 0.22:
                resil = rand_date(rng, effet + timedelta(days=60), min(DATE_REF, effet + timedelta(days=2500)))
                if resil > DATE_REF:
                    resil = DATE_REF - timedelta(days=rng.randint(5, 200))
                if resil <= effet:
                    resil = effet + timedelta(days=90)
                statut = "resilie"
                motif = rng.choice(["echeance_annuelle", "infra_annuelle", "deces", "changement_employeur", "impaye", "loi_chatel"])
            elif rng.random() < 0.02:
                statut = "suspendu"
            contrats.append({
                "id_contrat": f"C{n_c:06d}", "id_assure": a["id_assure"],
                "id_entreprise": rng.choice(entreprises)["id_entreprise"] if prod[2] == "collectif" else None,
                "code_produit": prod[0], "libelle_produit": prod[1], "type_contrat": prod[2],
                "date_effet": d(effet), "date_resiliation": d(resil), "motif_resiliation": motif, "statut": statut,
                "cotisation_mensuelle": round(prod[3] * rng.uniform(0.85, 1.35), 2),
                "mode_paiement": rng.choice(["prelevement"] * 8 + ["virement", "cheque"]),
                "contrat_responsable": 0 if prod[0] == "PREV_IJ" else (0 if rng.random() < 0.03 else 1),
            })
    # incohérence chronologique : résiliation avant effet
    for c in rng.sample([c for c in contrats if c["statut"] == "resilie"], 6):
        c["date_resiliation"] = d(date.fromisoformat(c["date_effet"]) - timedelta(days=rng.randint(5, 60)))
    manifest["contrats_resiliation_avant_effet"] = 6
    for a in assures:
        a["date_creation"] = min(c["date_effet"] for c in contrats if c["id_assure"] == a["id_assure"])

    # --- prélèvements mensuels (24 derniers mois)
    prelevements = []
    n_p = 0
    start = date(DATE_REF.year - 2, DATE_REF.month, 1)
    resilies_preleves = set()
    candidats_bug = {c["id_contrat"] for c in rng.sample([c for c in contrats if c["statut"] == "resilie" and c["mode_paiement"] == "prelevement"], 25)}
    for c in contrats:
        if c["mode_paiement"] != "prelevement":
            continue
        effet = date.fromisoformat(c["date_effet"])
        fin = date.fromisoformat(c["date_resiliation"]) if c["date_resiliation"] else DATE_REF
        if c["id_contrat"] in candidats_bug:
            fin = min(DATE_REF, max(fin, date.fromisoformat(c["date_resiliation"])) + timedelta(days=rng.randint(40, 120)))
        m = max(start, date(effet.year, effet.month, 1))
        while m <= fin:
            jour = date(m.year, m.month, 5)
            if effet <= jour <= fin and jour <= DATE_REF:
                n_p += 1
                statut = "rejete" if rng.random() < 0.015 else "ok"
                prelevements.append({"id_prelevement": f"P{n_p:07d}", "id_contrat": c["id_contrat"], "date_prelevement": d(jour),
                                     "montant": c["cotisation_mensuelle"], "statut": statut})
                if c["date_resiliation"] and jour > date.fromisoformat(c["date_resiliation"]) and statut == "ok":
                    resilies_preleves.add(c["id_contrat"])
            m = date(m.year + (m.month // 12), m.month % 12 + 1, 1)
    manifest["contrats_resilies_encore_preleves"] = len(resilies_preleves)

    # --- sinistres + justificatifs
    sinistres, justifs = [], []
    n_s = n_j = 0
    sante = [c for c in contrats if c["code_produit"].startswith("SANTE")]
    for _ in range(int(len(sante) * 3.2)):
        c = rng.choice(sante)
        effet = date.fromisoformat(c["date_effet"])
        fin = date.fromisoformat(c["date_resiliation"]) if c["date_resiliation"] else DATE_REF
        if fin <= max(effet, date(2023, 1, 1)):
            continue
        p = rng.choice(finess)
        acte, mn, mx = rng.choice(ACTES_PAR_CATEGORIE[p["categorie_code"]])
        soin = rand_date(rng, max(effet, date(2023, 1, 1)), fin)
        decl = soin + timedelta(days=rng.randint(0, 45))
        montant = round(rng.uniform(mn, mx), 2)
        statut = rng.choices(["paye", "en_cours", "rejete"], [0.82, 0.12, 0.06])[0]
        n_s += 1
        sinistres.append({"id_sinistre": f"S{n_s:07d}", "id_contrat": c["id_contrat"], "id_assure": c["id_assure"],
                          "acte": acte, "nofinesset": p["nofinesset"], "date_soin": d(soin), "date_declaration": d(decl),
                          "date_paiement": d(decl + timedelta(days=rng.randint(2, 30))) if statut == "paye" else None,
                          "montant_demande": montant,
                          "montant_rembourse": round(montant * rng.uniform(0.3, 1.0), 2) if statut == "paye" else 0.0,
                          "statut": statut})
        if rng.random() > 0.04:  # 4 % sans aucun justificatif
            n_j += 1
            justifs.append({"id_justificatif": f"J{n_j:07d}", "id_sinistre": f"S{n_s:07d}", "type": TYPES_JUSTIF[acte],
                            "date_reception": d(decl + timedelta(days=rng.randint(0, 10))),
                            "valide": 0 if rng.random() < 0.03 else 1})
    # pièges : FINESS inconnu, chronologie, doublons, soin hors période de garantie
    for s in rng.sample(sinistres, 7):
        s["nofinesset"] = rng.choice(finess_inconnus)
    manifest["sinistres_finess_inconnu"] = 7
    for s in rng.sample(sinistres, 9):
        s["date_declaration"] = d(date.fromisoformat(s["date_soin"]) - timedelta(days=rng.randint(3, 30)))
    manifest["sinistres_declaration_avant_soin"] = 9
    for s in rng.sample(sinistres, 12):
        dup = dict(s); n_s += 1; dup["id_sinistre"] = f"S{n_s:07d}"; sinistres.append(dup)
    manifest["sinistres_doublons"] = 12
    for s in rng.sample(sinistres, 8):
        c = next(c for c in contrats if c["id_contrat"] == s["id_contrat"])
        s["date_soin"] = d(date.fromisoformat(c["date_effet"]) - timedelta(days=rng.randint(10, 90)))
    manifest["sinistres_soin_avant_effet_contrat"] = 8

    # --- alertes conformité (LCB-FT / fraude)
    alertes = []
    for i in range(1, 121):
        a = rng.choice(assures)
        cree = rand_date(rng, date(2024, 1, 1), DATE_REF)
        statut = rng.choices(["ouverte", "cloturee", "declaree_tracfin"], [0.3, 0.6, 0.1])[0]
        clot = cree + timedelta(days=rng.randint(1, 120)) if statut != "ouverte" else None
        if clot and clot > DATE_REF:
            clot = DATE_REF
        alertes.append({"id_alerte": f"AL{i:05d}", "id_assure": a["id_assure"],
                        "type_alerte": rng.choice(["LCB-FT", "LCB-FT", "FRAUDE_SINISTRE", "INCOHERENCE_IDENTITE"]),
                        "motif": rng.choice(["remboursement_cotisations_tiers", "paiement_especes_eleve", "pays_a_risque",
                                             "sinistres_repetitifs", "rib_modifie_souvent", "ppe"]),
                        "niveau_risque": rng.choice(["faible", "moyen", "eleve"]), "date_creation": d(cree),
                        "date_cloture": d(clot), "statut": statut,
                        "justification_cloture": (None if rng.random() < 0.15 else "analyse documentée") if statut == "cloturee" else None})
    manifest["alertes_cloturees_sans_justification"] = sum(1 for a in alertes if a["statut"] == "cloturee" and not a["justification_cloture"])

    # --- opérations financières entrantes (LCB-FT)
    operations = []
    for i in range(1, 801):
        a = rng.choice(assures)
        operations.append({"id_operation": f"OP{i:06d}", "id_assure": a["id_assure"],
                           "date_operation": d(rand_date(rng, date(2024, 1, 1), DATE_REF)),
                           "type_operation": rng.choices(["virement_entrant", "especes", "cheque", "remboursement_trop_percu"], [0.6, 0.08, 0.2, 0.12])[0],
                           "montant": round(rng.lognormvariate(6, 1.1), 2),
                           "pays_contrepartie": rng.choice(PAYS_RISQUE) if rng.random() < 0.015 else rng.choice(PAYS_AUTRES),
                           "payeur_tiers": 1 if rng.random() < 0.05 else 0})

    # --- violations de données (RGPD art. 33)
    violations = []
    for i in range(1, 19):
        constat = datetime.combine(rand_date(rng, date(2024, 1, 1), DATE_REF - timedelta(days=10)), time(rng.randint(8, 18)))
        heures = None if i in (6, 18) else rng.choice([6, 20, 30, 48, 60, 70, 72, 80, 96, 120, 200])  # 2 jamais notifiées
        notif = constat + timedelta(hours=heures, minutes=rng.choice([0, 0, 15, 40])) if heures is not None else None
        violations.append({"id_violation": f"V{i:03d}", "date_heure_constat": constat.isoformat(timespec="seconds"),
                           "date_heure_notification_cnil": notif.isoformat(timespec="seconds") if notif else None,
                           "nature": rng.choice(["envoi_courriel_erreur", "perte_ordinateur", "intrusion_si", "acces_non_autorise_interne"]),
                           "nb_personnes_concernees": rng.choice([1, 3, 12, 150, 2300, 18000]),
                           "risque_pour_personnes": rng.choice(["faible", "eleve", "nul"]),
                           "personnes_informees": rng.choice([0, 1])})
    manifest["violations_non_notifiees"] = 2

    # --- règles métier (paramètres internes, pas des textes de loi)
    regles = [
        ("SEUIL_JUSTIFICATIF_EUR", "Montant demandé à partir duquel un justificatif est obligatoire", "100", "EUR", "Procédure interne gestion des prestations v3"),
        ("DELAI_DECLARATION_MAX_J", "Délai maximal entre soin et déclaration", "730", "jours", "Conditions générales (prescription biennale)"),
        ("SEUIL_ESPECES_ALERTE_EUR", "Montant d'opération en espèces déclenchant une alerte", "1000", "EUR", "Procédure LCB-FT interne"),
        ("DELAI_TRAITEMENT_ALERTE_J", "Délai cible de traitement d'une alerte LCB-FT", "30", "jours", "Procédure LCB-FT interne"),
        ("DELAI_NOTIFICATION_CNIL_H", "Délai de notification d'une violation à l'autorité de contrôle", "72", "heures", "RGPD art. 33"),
        ("DUREE_CONSERVATION_LCBFT_ANS", "Conservation des documents d'identification et des opérations", "5", "ans", "Code monétaire et financier art. L561-12"),
        ("PREAVIS_RESILIATION_ANNUELLE_MOIS", "Préavis de résiliation à échéance", "2", "mois", "Code de la mutualité art. L221-10"),
    ]
    meta = [("date_reference", DATE_REF.isoformat()), ("seed", str(seed)), ("nature", "BASE FICTIVE - entraînement hackathon"),
            ("finess_source", finess_path.name)]

    # ------------------------------------------------------------------ écriture
    out.mkdir(parents=True, exist_ok=True)
    db = out / "mutuelle.db"
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    con.executescript((ROOT / "data" / "interne" / "schema.sql").read_text(encoding="utf-8"))
    tables = {"entreprises": entreprises, "assures": assures, "contrats": contrats, "prelevements": prelevements,
              "sinistres": sinistres, "justificatifs": justifs, "alertes": alertes, "operations_financieres": operations,
              "violations_donnees": violations}
    for t, rows in tables.items():
        cols = list(rows[0].keys())
        con.executemany(f"INSERT INTO {t} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [tuple(r[c] for c in cols) for r in rows])
        with open(out / f"{t}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, delimiter=";"); w.writeheader(); w.writerows(rows)
    con.executemany("INSERT INTO regles_metier VALUES (?,?,?,?,?)", regles)
    con.executemany("INSERT INTO meta VALUES (?,?)", meta)
    con.commit(); con.close()
    manifest.update({f"n_{t}": len(r) for t, r in tables.items()})
    (out / "_manifest_anomalies.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "interne")
    ap.add_argument("--finess", type=Path, default=ROOT / "data" / "public" / "finess" / "finess_echantillon_idf.csv")
    ap.add_argument("--n-assures", type=int, default=2000)
    args = ap.parse_args()
    m = generate(args.seed, args.out, args.finess, args.n_assures)
    print(json.dumps(m, indent=2, ensure_ascii=False))
