# Documentation de l'application — Chatbot de conformité mutuelle

> Document de référence destiné à servir de **connaissance de projet** (Claude Projects) et de documentation d'équipe.
> Il décrit l'objectif, les règles, l'architecture, les outils, l'évaluation, le déploiement et les facteurs clés de
> succès. Version du 27/11/2026 — dépôt `lehelud/Projet_H_conformite`, démo <https://projethconformite.streamlit.app/>.

---

## 1. Objectif et contexte

**Hackathon Agentic AI — Groupe VYV × Blent.ai.** Construire le chatbot de conformité **le plus fiable (pas le plus
bavard)** pour une mutuelle santé : il répond à des questions de conformité **preuves à l'appui** en combinant :

- la **base interne** (fictive) : assurés, contrats, prélèvements, sinistres, justificatifs, alertes LCB-FT,
  opérations financières, violations de données, entreprises clientes, règles métier ;
- des **sources publiques en direct** : FINESS, Sirene (Annuaire des entreprises), BODACC, registre des gels d'avoirs, data.gouv ;
- la **réglementation** : RGPD, LCB-FT (Code monétaire et financier), Code de la mutualité, Code de la sécurité sociale.

**Statut** : ce dépôt est un **pré-kit d'entraînement** construit avant l'événement. Le jour J, l'organisation fournit
un kit officiel (modèle LLM imposé, outils de contrôle, jeu de dev, `eval_local`). **Règle de migration** : on porte
nos outils et prompts dans leur kit, jamais l'inverse ; en cas de conflit, le README officiel gagne (format
d'abstention, notation, signature de `llm.chat`).

## 2. Règles du jeu (non négociables)

### Barème
| Résultat | Points |
|---|---|
| Bonne réponse | +1 |
| Abstention | 0 |
| Réponse fausse | −0,25 |

- **Nombre** : valeur exacte (tolérance éventuelle) · **liste d'IDs** : F1 · **texte** : juge LLM.
- **70 %** score automatique sur un **jeu caché** (autres seuils, filtres, entités ; pièges : questions sans réponse,
  homonymes, référentiels pas à jour) · **30 %** jury (démo + pitch 5 min).
- **Départage** : latence médiane, puis nombre de tokens.
- Conséquence mathématique : répondre n'est rentable que si la probabilité d'avoir juste dépasse **20 %**
  (p − 0,25 (1 − p) > 0). En pratique, viser l'abstention dès qu'une preuve manque.

### Contraintes techniques
1. **Contrat d'interface** : le jury appelle `team_bot.answer(question) -> str`. Ne jamais renommer `team_bot.py` ni changer la signature.
2. **Modèle imposé** : tout appel LLM passe par `src/llm.py` (`chat`). Aucun autre client LLM.
3. **Autre base** : la notation utilise une base différente de même schéma → **aucun chiffre, ID, seuil ou date en dur**.
   Seuils → table `regles_metier` ; « aujourd'hui » → `meta.date_reference`.
4. **180 s max** par question (budget interne 150 s).
5. La réponse se termine **toujours** par une ligne unique `Réponse courte: …`.
6. **Abstention** : `Réponse courte: Je ne sais pas` (constante `ABSTENTION` dans `src/config.py`).
7. Chaque chiffre vient d'un **outil** ; chaque affirmation d'une **source** (article précis, ou URL d'API + date).

### Format de la réponse courte
| Type de question | Format attendu |
|---|---|
| Nombre | le nombre seul, point décimal, sans unité sauf demande : `Réponse courte: 1400.08` |
| Liste d'IDs | séparés par des virgules : `Réponse courte: C000117, C000201` |
| Texte | une phrase courte |
| Abstention | `Réponse courte: Je ne sais pas` |

⚠️ Une question = **une** valeur dans la réponse courte. Pour « combien… et pour quel montant ? », le correcteur
« nombre » ne lira qu'un chiffre : mettre la valeur principale demandée, le reste dans le corps de la réponse.

## 3. Familles de questions

| Famille | Exemple | Chaîne d'outils |
|---|---|---|
| **Interne** | contrats résiliés encore prélevés ; NIR invalides ; sinistres sans justificatif valide ; violations notifiées hors délai | `run_check` ou `sql_query` + `regles_metier` |
| **Externe** | SIREN d'un établissement FINESS, toujours ouvert ? procédure collective ? | `finess_lookup` → `sirene_search` → `bodacc_procedures` (ou `verifier_prestataires` en un appel) |
| **Réglementaire** | délai de notification CNIL ; durée de conservation LCB-FT ; préavis de résiliation | `reg_search` → `reg_article` |
| **Mixte** | sinistres payés à des établissements fermés ; assurés criblés gels d'avoirs | interne → en ligne → règle, dans cet ordre |
| **Pièges** | question hors périmètre, homonymes, article inexistant | abstention argumentée |

Chaîne type : **sinistre** (base) → **n° FINESS** → **établissement** (FINESS : nom, catégorie, SIRET) →
**activité** (Sirene : ouvert/fermé) → **santé financière** (BODACC : sauvegarde / redressement / liquidation).

## 4. Architecture

```
question ─► team_bot.answer ─► src/agent.run
                                  ├─ route(question)     mots-clés -> familles -> sous-ensemble d'outils
                                  ├─ boucle LLM (src/llm.chat) ⇄ src/tools/registry.call   (≤ MAX_AGENT_STEPS)
                                  └─ garde-fous : budget temps, nb d'étapes, finalize() -> ligne « Réponse courte » unique
app_streamlit.py = vitrine (chat + preuves, évaluation, données). Aucune logique métier dedans.
```

### Fichiers clés
| Fichier | Rôle |
|---|---|
| `team_bot.py` | contrat d'interface ; toute exception → abstention |
| `src/agent.py` | prompt système, routage, boucle d'outils, `normalize_text`, `extract_short`, `finalize` |
| `src/llm.py` | passerelle unique : backends `openai` (toute API compatible), `anthropic`, `mock` ; compte appels, tokens, temps |
| `src/config.py` | chemins, budgets, `ABSTENTION` ; tout surchargeable par variable d'environnement |
| `src/db.py` | SQLite en **lecture seule**, refuse tout sauf SELECT/WITH |
| `src/qdd/checks.py` | 16 contrôles qualité paramétrables |
| `src/tools/registry.py` | schémas d'outils exposés au LLM + dispatch ; erreurs renvoyées en `{"error": …}` |
| `src/tools/finess.py`, `public_apis.py`, `reglementaire.py` | FINESS, Sirene/BODACC/gels, corpus BM25 |
| `eval/questions.py`, `eval/eval_local.py` | gold **calculés par fonction** + évaluation au barème |
| `data/dev_set.jsonl` | 32 questions de dev (17 internes, 5 externes, 5 réglementaires, 2 mixtes, 3 pièges) |

### Routage
`route()` normalise la question (minuscules, sans accents) et cherche des mots-clés par famille
(`reglementaire` : rgpd, article, conservation… ; `externe` : siren, finess, bodacc… ; `interne` : combien, contrat,
sinistre…). Deux familles ou plus ⇒ `mixte` ajouté. Aucune famille ⇒ toutes. Seuls les outils des familles
retenues sont proposés au LLM (moins de tokens, moins d'erreurs de choix).

### Garde-fous de sortie
- `normalize_text` : NFC + espaces/tirets insécables → ASCII (certains modèles comme `gpt-oss` en produisent).
- `extract_short` : tolère gras Markdown, « : » à la française ; prend la **dernière** occurrence.
- `finalize` : supprime toutes les lignes « Réponse courte », en remet **une seule**, canonique, en dernier ;
  abstention si aucune n'a été trouvée.

## 5. Outils de l'agent

| Outil | Famille | Description |
|---|---|---|
| `describe_schema` | interne | schéma SQL complet, nb de lignes, date de référence |
| `sql_query` | interne | SELECT en lecture seule ; `n_rows` exact + 200 premières lignes |
| `regles_metier` | interne / régl. | seuils et délais internes avec leur source |
| `list_checks` | interne | liste des 16 contrôles |
| `run_check` | interne | lance un contrôle : `count`, `ids`, SQL utilisé |
| `finess_lookup` | externe | fiches FINESS pour une **liste** de numéros ; signale les inconnus |
| `finess_search` | externe | recherche FINESS par nom/ville |
| `sirene_search` | externe | Annuaire des entreprises ; `etat_administratif` A/C ; signale les homonymes |
| `bodacc_procedures` | externe | procédures collectives d'un SIREN |
| `verifier_prestataires` | externe | FINESS → Sirene → BODACC **en un appel** pour une liste |
| `gels_avoirs_check` | externe | criblage par lot ; un match = alerte (homonymie possible), pas une preuve |
| `reg_search` | régl. | BM25 sur le corpus ; `officiel: false` = fiche repère |
| `reg_article` | régl. | texte intégral d'un article (code + numéro) |

**Conventions** : un outil = fonction pure → dict JSON-sérialisable avec ses preuves (`sql`, `source`,
`interroge_le`, `ids`, `count`) ; outils **par lot** ; cache disque des API (`data/cache/`) ; sorties compactes
(compter en SQL, tronquer à `MAX_IDS_RETURNED`).

### Les 16 contrôles qualité (`run_check`)
`manquants`, `doublons`, `chronologie`, `orphelins`, `formats`, `nir_invalides`, `emails_invalides`,
`contrats_resilies_preleves`, `sinistres_sans_justificatif` (param. `seuil`), `soins_hors_garantie`,
`finess_inconnus`, `violations_hors_delai` (param. `heures`), `alertes_cloturees_sans_justification`,
`alertes_en_retard`, `operations_especes`, `operations_pays_a_risque`.

## 6. Données : réel ou fictif

| Donnée | Nature | Emplacement |
|---|---|---|
| Base interne mutuelle | **fictive**, générée (graine) | `data/interne/mutuelle.db` (+ CSV, `schema.sql`) |
| Entreprises clientes | **fictives** (SIREN Luhn-valides commençant par 9) — ne pas chercher dans Sirene | table `entreprises` |
| FINESS | **réel** : 32 établissements IDF (04/05/2026) ; national via `fetch_public_data.py` | `data/public/finess/` |
| Code de la sécurité sociale | **réel** (LEGI), 41 articles | `data/public/reglementaire/` |
| RGPD, CMF, Code de la mutualité | réels après `fetch_public_data.py`, sinon **fiches repères** (`officiel: false`) | `fiches_reperes.yaml` |
| Sirene, BODACC, gels d'avoirs | **réels, en direct** | `src/tools/public_apis.py` |

`data/interne/_manifest_anomalies.json` liste les anomalies injectées : **réservé aux humains**, le bot ne doit
jamais le lire.

### Pièges connus (à faire repérer par le bot)
- **NIR** : clé fausse, longueur, sexe incohérent, Corse 2A/2B — le format seul ne suffit pas.
- **Prélèvements après résiliation** ; résiliation antérieure à la date d'effet ; contrats suspendus ; prélèvement rejeté ≠ prélevé.
- **Sinistres** : sans justificatif *valide* (≠ sans justificatif), doublons, déclaration avant soin, soin hors garantie, FINESS inconnu.
- **Référentiel pas à jour** : FINESS « ouvert », Sirene « fermé » → croire Sirene et le dire.
- **Homonymes** : deux entreprises clientes de même raison sociale ; plusieurs résultats Sirene → SIREN ou abstention.
- **Seuils** : celui de la question prime, sinon `regles_metier`. « Au-delà de 72 h » = strictement supérieur.
- **Questions sans réponse** (donnée absente, article inexistant) → abstention.

## 7. Application Streamlit

URL : <https://projethconformite.streamlit.app/> (Streamlit Community Cloud, redéployée à chaque push sur `main`).

- **Barre latérale** : backend/modèle LLM, base et date de référence, fichier FINESS, bascule « Afficher les
  preuves », « Nouvelle conversation », questions d'exemple.
- **💬 Chat** : réponse + preuves dépliables (outil, arguments, sortie, durée) ; latence, tokens, appels LLM, familles routées.
- **📊 Évaluation** : lance le jeu de dev et affiche le score au barème.
- **🗄️ Données** : aperçu des tables et exécution des contrôles qualité.

### Configuration LLM (variables d'environnement / Secrets Streamlit)
| Variable | Rôle | Démo actuelle |
|---|---|---|
| `LLM_BACKEND` | `openai` (toute API compatible) · `anthropic` · `mock` | `openai` |
| `LLM_BASE_URL` | point d'accès compatible OpenAI | `https://api.groq.com/openai/v1` |
| `LLM_MODEL` | modèle | `openai/gpt-oss-120b` |
| `LLM_API_KEY` | clé (jamais commitée) | Secrets Streamlit |
| `LLM_MAX_TOKENS` | 4000 conseillé pour un modèle à raisonnement | `4000` |
| `TIME_BUDGET_S`, `MAX_AGENT_STEPS`, `HTTP_TIMEOUT_S` | garde-fous | 150 / 8 / 10 |

Sans clé, bascule automatique en **mock** : interface et données OK, le chat s'abstient toujours.
`llama-3.3-70b-versatile` est **retiré** chez Groq (erreur 404).

## 8. Commandes

```bash
pip install -r requirements.txt            # ou uv sync ; Python 3.12 recommandé
cp .env.example .env                       # renseigner LLM_*
python -m pytest -q                        # tests sans réseau ni LLM
python scripts/smoke_test.py [--live]      # test de fumée
streamlit run app_streamlit.py             # interface
python -m eval.eval_local                  # score au barème sur le jeu de dev
python -m eval.eval_local --ids int_01 reg_02 --workers 4
python -m eval.eval_local --famille interne
python scripts/generate_internal_db.py --seed 7 --out data/interne_variante
python -m eval.eval_local --db data/interne_variante/mutuelle.db   # test anti-codage en dur
python scripts/fetch_public_data.py && python scripts/build_corpus.py   # vrais textes + FINESS national
ruff check . && ruff format .
```

Commandes Claude Code : `/eval`, `/add-question`, `/new-tool`, `/robustesse`, `/migrer-kit-officiel <chemin>`.

### Évaluation locale (`eval/eval_local.py`)
- Nombre : exact (± `tol`) ; IDs : F1 (0 → −0,25) ; texte : juge LLM (ou mots-clés en mock) ; question piège
  répondue par abstention : +1 ; questions `live` non notées.
- Toute nouvelle question a un **gold calculé par fonction** dans `eval/questions.py`, puis
  `python -m eval.eval_local --export data/dev_set.jsonl`.

### Avant de dire « terminé »
1. `pytest` vert ; 2. `eval_local` sans régression vs le dernier rapport (`eval/reports/`) ; 3. même score (±1) sur
une base variante ; 4. latence médiane < 30 s ; 5. aucune valeur en dur
(`grep -rnE "C0[0-9]{5}|S0[0-9]{6}|A0[0-9]{5}" src/ team_bot.py` ne renvoie rien).

## 9. Facteurs clés de succès

1. **Ne jamais perdre de points bêtement : le format.** Une seule ligne `Réponse courte:` en dernier, **une**
   valeur, au bon type (nombre nu, IDs séparés par des virgules). Une bonne analyse mal formatée vaut −0,25.
2. **L'abstention comme stratégie.** −0,25 contre 0 : toute réponse sans preuve outillée devient « Je ne sais pas ».
   Sur les pièges (hors périmètre, homonymes, article inexistant), l'abstention est la bonne réponse (+1 dans
   `eval_local` ; à confirmer dans le README officiel), alors qu'une réponse inventée coûte −0,25.
3. **Exactitude des chiffres internes = l'essentiel des points.** La majorité des questions sont internes :
   des contrôles fiables, paramétrables (seuil, période, statut) et des définitions précises (justificatif
   *valide*, prélèvement *réussi*, « au-delà » = strict) valent plus que n'importe quelle source externe.
4. **Robustesse au jeu caché.** Seuils et dates lus dans la base, paramètres pris dans la question, tests sur une
   base variante : un bot qui « connaît » la base de dev s'effondre sur la base de notation.
5. **Lecture attentive de la question.** Seuil de la question > `regles_metier` ; statut demandé (payé / en cours) ;
   période ; formulations négatives ; unités (heures/jours, euros).
6. **Sources citées et vérifiées.** Article exact issu de `reg_article` ; jamais de contenu prêté à un article ;
   fiche repère signalée ; pour l'externe, URL d'API + date, Sirene prioritaire sur FINESS.
7. **Latence et sobriété (départage).** Outils par lot (`verifier_prestataires`), routage qui réduit les outils
   proposés, `COUNT(*)` plutôt que des listes, peu d'étapes ; viser < 30 s médian.
8. **Migration rapide le jour J.** Le kit officiel impose son modèle et son format : porter nos outils/prompts en
   moins d'une heure, mesurer le score de départ, puis itérer par points d'étape (`docs/CARTE_DES_QUESTIONS.md`).
9. **Boucle d'évaluation disciplinée.** Chaque modification → `eval_local` → comparaison au rapport précédent ;
   chaque erreur trouvée → nouvelle question avec gold calculé.
10. **Démo et pitch (30 %).** Montrer une question mixte avec preuves dépliées, puis un piège qui finit en
    abstention argumentée ; chiffrer score, latence, tokens ; assumer les limites.

## 10. Limites connues et dépannage

| Symptôme | Cause / solution |
|---|---|
| Chat répond toujours « Je ne sais pas », bandeau orange | mode mock : renseigner `LLM_API_KEY` (Secrets) |
| `404 model does not exist` | modèle retiré chez le fournisseur (ex. `llama-3.3-70b-versatile` chez Groq) → `openai/gpt-oss-120b` |
| `401` | clé mal collée (espace, guillemets) |
| `429` | quota gratuit atteint : attendre, réduire `MAX_AGENT_STEPS`, ou `openai/gpt-oss-20b` |
| Réponse tronquée sans « Réponse courte » | `LLM_MAX_TOKENS` trop bas pour un modèle à raisonnement → 4000 |
| Questions externes en abstention | API publique indisponible ou établissement hors échantillon FINESS |
| Textes RGPD/CMF/mutualité « non officiels » | lancer `fetch_public_data.py` puis `build_corpus.py` |

Limites : sources en direct (disponibilité), FINESS embarqué limité à un échantillon IDF, modèle gratuit à quotas
pour la démo publique, décisions de conformité (Tracfin, CNIL) sous supervision humaine.

## 11. Glossaire

- **NIR** : numéro d'inscription au répertoire (n° de sécurité sociale), 13 caractères + clé de 2 chiffres.
- **FINESS** : Fichier national des établissements sanitaires et sociaux.
- **Sirene / SIREN / SIRET** : répertoire INSEE des entreprises ; SIREN = entreprise (9 chiffres), SIRET = établissement (14).
- **BODACC** : Bulletin officiel des annonces civiles et commerciales (procédures collectives).
- **LCB-FT** : lutte contre le blanchiment de capitaux et le financement du terrorisme ; **Tracfin** : cellule de renseignement financier.
- **PPE** : personne politiquement exposée.
- **Contrat responsable** : contrat santé respectant le cahier des charges de l'art. L871-1 du Code de la sécurité sociale.
- **QDD** : qualité des données (les 16 contrôles).
