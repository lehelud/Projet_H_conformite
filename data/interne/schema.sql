-- Base interne FICTIVE de la mutuelle (SQLite). Toutes les dates au format ISO (TEXT).
-- Les clés étrangères sont documentées mais non contraintes : des orphelins existent volontairement.

CREATE TABLE entreprises (          -- employeurs souscripteurs de contrats collectifs (FICTIFS, SIREN commençant par 9)
  id_entreprise TEXT PRIMARY KEY,
  siren TEXT,                       -- format valide (Luhn) mais fictif
  raison_sociale TEXT,              -- homonymes possibles !
  effectif INTEGER,
  code_postal TEXT,
  date_creation_client TEXT
);

CREATE TABLE assures (
  id_assure TEXT PRIMARY KEY,
  nir TEXT,                         -- 15 caractères (13 + clé). Peut être invalide (clé, longueur, sexe incohérent)
  nom TEXT, prenom TEXT,
  sexe TEXT,                        -- 'M' / 'F'
  date_naissance TEXT,
  code_postal TEXT,
  pays_residence TEXT,              -- ISO 3166 alpha-2
  email TEXT,                       -- peut être NULL ou mal formé
  telephone TEXT,
  ppe INTEGER,                      -- 1 = personne politiquement exposée
  date_creation TEXT
);

CREATE TABLE contrats (
  id_contrat TEXT PRIMARY KEY,
  id_assure TEXT,                   -- -> assures
  id_entreprise TEXT,               -- -> entreprises (contrats collectifs uniquement)
  code_produit TEXT, libelle_produit TEXT,
  type_contrat TEXT,                -- 'individuel' / 'collectif'
  date_effet TEXT,
  date_resiliation TEXT,            -- NULL si non résilié
  motif_resiliation TEXT,
  statut TEXT,                      -- 'actif' / 'resilie' / 'suspendu'
  cotisation_mensuelle REAL,
  mode_paiement TEXT,               -- 'prelevement' / 'virement' / 'cheque'
  contrat_responsable INTEGER       -- 1 = contrat responsable (art. L871-1 CSS)
);

CREATE TABLE prelevements (
  id_prelevement TEXT PRIMARY KEY,
  id_contrat TEXT,                  -- -> contrats
  date_prelevement TEXT,
  montant REAL,
  statut TEXT                       -- 'ok' / 'rejete'
);

CREATE TABLE sinistres (            -- demandes de remboursement santé
  id_sinistre TEXT PRIMARY KEY,
  id_contrat TEXT, id_assure TEXT,
  acte TEXT,                        -- PHARMACIE, DENTAIRE, CONSULTATION, HOSPITALISATION, ...
  nofinesset TEXT,                  -- n° FINESS établissement (9 car.) -> référentiel FINESS réel
  date_soin TEXT, date_declaration TEXT, date_paiement TEXT,
  montant_demande REAL, montant_rembourse REAL,
  statut TEXT                       -- 'paye' / 'en_cours' / 'rejete'
);

CREATE TABLE justificatifs (
  id_justificatif TEXT PRIMARY KEY,
  id_sinistre TEXT,                 -- -> sinistres
  type TEXT, date_reception TEXT,
  valide INTEGER                    -- 0 = pièce non conforme
);

CREATE TABLE alertes (              -- alertes conformité (LCB-FT, fraude)
  id_alerte TEXT PRIMARY KEY,
  id_assure TEXT,
  type_alerte TEXT, motif TEXT, niveau_risque TEXT,
  date_creation TEXT, date_cloture TEXT,
  statut TEXT,                      -- 'ouverte' / 'cloturee' / 'declaree_tracfin'
  justification_cloture TEXT
);

CREATE TABLE operations_financieres (
  id_operation TEXT PRIMARY KEY,
  id_assure TEXT,
  date_operation TEXT,
  type_operation TEXT,              -- virement_entrant, especes, cheque, remboursement_trop_percu
  montant REAL,
  pays_contrepartie TEXT,
  payeur_tiers INTEGER              -- 1 = payé par un tiers
);

CREATE TABLE violations_donnees (   -- registre des violations de données (RGPD art. 33)
  id_violation TEXT PRIMARY KEY,
  date_heure_constat TEXT,
  date_heure_notification_cnil TEXT, -- NULL = non notifiée
  nature TEXT,
  nb_personnes_concernees INTEGER,
  risque_pour_personnes TEXT,
  personnes_informees INTEGER
);

CREATE TABLE regles_metier (        -- paramètres internes (seuils, délais) et leur source
  code TEXT PRIMARY KEY, libelle TEXT, valeur TEXT, unite TEXT, source TEXT
);

CREATE TABLE meta (cle TEXT PRIMARY KEY, valeur TEXT);
