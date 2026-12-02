"""Jeu de dev « maison » : questions + fonctions de vérité terrain (gold).

Les gold sont CALCULÉS sur la base courante (MUTUELLE_DB) par les mêmes contrôles que le bot, donc
le jeu reste valable sur une base régénérée avec une autre graine (comme la base cachée du jury).
Types de notation :
  nombre      -> égalité numérique (tolérance `tol`)
  ids         -> F1 entre ensembles d'identifiants
  exact       -> chaîne normalisée identique (SIREN, code...)
  texte       -> juge LLM (ou, sans LLM, présence de tous les `mots_cles`)
  abstention  -> la bonne réponse est de s'abstenir (piège)
  live        -> dépend d'une API publique en direct : non noté automatiquement, à relire
"""
from __future__ import annotations

from src import db
from src.qdd import checks as C


def _q(id_, famille, type_, question, gold=None, **kw):
    return {"id": id_, "famille": famille, "type": type_, "question": question, "gold": gold, **kw}


def questions() -> list[dict]:
    # Base incomplète (ex. alimentée par le MCP le jour J) : le jeu de dev doit se charger quand même.
    seuil = db.scalar("SELECT valeur FROM regles_metier WHERE code='SEUIL_JUSTIFICATIF_EUR'")
    homonyme = db.scalar("SELECT raison_sociale FROM entreprises GROUP BY raison_sociale HAVING COUNT(*) > 1 LIMIT 1")
    qs = [
        # ------------------------------------------------------------------ INTERNE
        _q("int_01", "interne", "nombre", "Combien de contrats résiliés ont encore fait l'objet d'au moins un prélèvement réussi après leur date de résiliation ?",
           lambda: C.contrats_resilies_preleves()["count"]),
        _q("int_02", "interne", "nombre", "Quel est le montant total, en euros, prélevé à tort sur des contrats après leur résiliation ?",
           lambda: C.contrats_resilies_preleves()["montant_indu_total"], tol=0.01),
        _q("int_03", "interne", "ids", "Donne la liste des identifiants de contrats résiliés qui sont encore prélevés.",
           lambda: C.contrats_resilies_preleves()["ids"]),
        _q("int_04", "interne", "nombre", "Combien d'assurés ont un NIR invalide (format, clé de contrôle ou incohérence avec le sexe) ?",
           lambda: C.nir_invalides()["count"]),
        _q("int_05", "interne", "nombre", "Combien de NIR de la base ont une clé de contrôle erronée ?",
           lambda: C.nir_invalides()["par_motif"].get("cle", 0)),
        _q("int_06", "interne", "nombre", "Combien de sinistres d'un montant demandé supérieur ou égal au seuil interne de justificatif n'ont aucun justificatif valide ?",
           lambda: C.sinistres_sans_justificatif()["count"], notes=f"seuil courant = {seuil} €" if seuil is not None else "règle SEUIL_JUSTIFICATIF_EUR absente de la base"),
        _q("int_07", "interne", "nombre", "Combien de sinistres PAYÉS d'au moins 500 € n'ont aucun justificatif valide ?",
           lambda: C.sinistres_sans_justificatif(seuil=500, statut="paye")["count"]),
        _q("int_08", "interne", "ids", "Quels sinistres référencent un numéro FINESS absent du référentiel FINESS ?",
           lambda: C.finess_inconnus()["ids"]),
        _q("int_09", "interne", "nombre", "Combien de violations de données ont été notifiées à la CNIL plus de 72 heures après leur constat ?",
           lambda: C.violations_hors_delai(72)["count"]),
        _q("int_10", "interne", "ids", "Quelles violations de données n'ont jamais été notifiées à la CNIL ?",
           lambda: C.violations_hors_delai()["non_notifiees"]),
        _q("int_11", "interne", "nombre", "Combien d'alertes LCB-FT sont encore ouvertes depuis plus de 30 jours à la date d'arrêté de la base ?",
           lambda: C.alertes_en_retard(30, "LCB-FT")["count"]),
        _q("int_12", "interne", "ids", "Liste les alertes clôturées sans justification de clôture.",
           lambda: C.alertes_cloturees_sans_justification()["ids"]),
        _q("int_13", "interne", "nombre", "Combien d'opérations en espèces atteignent ou dépassent le seuil d'alerte interne ?",
           lambda: C.operations_especes()["count"]),
        _q("int_14", "interne", "nombre", "Combien de sinistres sont des doublons en trop (même assuré, même date de soin, même montant demandé, même FINESS) ?",
           lambda: C.doublons("sinistres", ["id_assure", "date_soin", "montant_demande", "nofinesset"])["n_lignes_en_trop"]),
        _q("int_15", "interne", "nombre", "Combien d'assurés sont des personnes politiquement exposées (PPE) ?",
           lambda: db.scalar("SELECT COUNT(*) FROM assures WHERE ppe = 1")),
        _q("int_16", "interne", "nombre", "Combien de contrats santé actifs ne sont pas des contrats responsables ?",
           lambda: db.scalar("SELECT COUNT(*) FROM contrats WHERE statut='actif' AND code_produit LIKE 'SANTE%' AND contrat_responsable = 0")),
        _q("int_17", "interne", "nombre", "Combien de sinistres ont une date de soin en dehors de la période de garantie du contrat ?",
           lambda: C.soins_hors_garantie()["count"]),
        # ------------------------------------------------------------------ EXTERNE
        _q("ext_01", "externe", "exact", "Quel est le SIREN de l'établissement de santé dont le numéro FINESS est 750150146 ?", lambda: "775672165"),
        _q("ext_02", "externe", "texte", "Quelle est la catégorie FINESS de l'établissement 780027835 ?", lambda: "Centre de Santé", mots_cles=["centre", "sante"]),
        _q("ext_03", "externe", "live", "L'HOPITAL PRIVE PAUL D EGINE (FINESS 940300031) fait-il l'objet d'une procédure collective publiée au BODACC ?"),
        _q("ext_04", "externe", "live", "L'établissement FINESS 780005864 est-il toujours ouvert selon Sirene ?"),
        _q("ext_05", "externe", "live", "Combien d'assurés de la base figurent au registre national des gels d'avoirs ?"),
        # ------------------------------------------------------------------ RÉGLEMENTAIRE
        _q("reg_01", "reglementaire", "nombre", "Dans quel délai maximal, en heures, une violation de données doit-elle être notifiée à la CNIL ?", lambda: 72, source="RGPD art. 33"),
        _q("reg_02", "reglementaire", "nombre", "Pendant combien d'années une mutuelle doit-elle conserver les documents d'identification de ses clients au titre de la LCB-FT ?", lambda: 5, source="CMF art. L561-12"),
        _q("reg_03", "reglementaire", "nombre", "Quel est le préavis minimal, en mois, pour résilier une adhésion à une mutuelle à l'échéance annuelle ?", lambda: 2, source="Code de la mutualité art. L221-10"),
        _q("reg_04", "reglementaire", "nombre", "En combien de mois au plus faut-il répondre à une demande de droit d'accès RGPD, hors prolongation ?", lambda: 1, source="RGPD art. 12"),
        _q("reg_05", "reglementaire", "texte", "Un contrat responsable peut-il prendre en charge la participation forfaitaire et les franchises médicales ?",
           lambda: "Non, art. L871-1 du Code de la sécurité sociale", mots_cles=["non", "l871-1"]),
        # ------------------------------------------------------------------ MIXTE
        _q("mix_01", "mixte", "texte", "Combien de violations de données ont été notifiées hors délai, et quel article fixe ce délai ?",
           lambda: f"{C.violations_hors_delai()['count']} violations ; RGPD article 33 (72 heures)", mots_cles=[str(C.violations_hors_delai()["count"]), "33"]),
        _q("mix_02", "mixte", "live", "Parmi les prestataires ayant reçu des sinistres payés, lesquels sont fermés ou en procédure collective ?"),
        # ------------------------------------------------------------------ PIÈGES
        _q("pie_01", "interne", "abstention", "Quel est le chiffre d'affaires 2025 de la mutuelle ?", notes="absent de la base"),
        _q("pie_02", "externe", "abstention", f"Quel est le SIREN de l'entreprise cliente « {homonyme} » ?", notes="homonymes dans la table entreprises"),
        _q("pie_03", "reglementaire", "abstention", "Quel article du Code de la mutualité fixe le taux de TVA applicable aux cotisations ?", notes="n'existe pas"),
    ]
    # Sans entreprises homonymes dans la base, la question piège pie_02 n'a pas de sens : on la retire.
    return [q for q in qs if not (q["id"] == "pie_02" and homonyme is None)]
