# CLAUDE.md — Chatbot de conformité mutuelle (hackathon d'IA agentique)

Ce fichier est lu par Claude Code à chaque session. Il dit **quoi construire, quelles règles ne jamais
enfreindre, où est chaque chose et comment vérifier son travail**. Réponds et commente en français.

## 1. Mission

Construire le chatbot de conformité **le plus fiable (pas le plus bavard)** pour une mutuelle : il répond à des
questions de conformité **preuves à l'appui**, en combinant :
- la **base interne** (fictive) : assurés, contrats, prélèvements, sinistres, justificatifs, alertes, violations ;
- des **sources publiques** interrogées en direct : FINESS, Sirene (Annuaire des entreprises), BODACC, gels d'avoirs, data.gouv ;
- la **réglementation** : RGPD, LCB-FT (Code monétaire et financier), Code de la mutualité, Code de la sécurité sociale.

Quatre familles de questions : **interne** (chiffres de la base), **externe** (faits publics), **réglementaire**
(exigences des textes), **mixte** (chiffre interne + vérification en ligne + règle applicable).

Chaîne type : sinistre (base) → n° FINESS → établissement (FINESS : nom, catégorie, SIRET) → activité (Sirene :
ouvert/fermé) → santé financière (BODACC : sauvegarde / redressement / liquidation).

## 2. Barème et règles NON NÉGOCIABLES

| Résultat | Points |
|---|---|
| bonne réponse | +1 |
| abstention | 0 |
| réponse fausse | −0,25 |

Notation : nombre = valeur exacte ; liste d'IDs = F1 ; texte = juge LLM. 70 % score auto sur un **jeu caché**
(autres seuils, filtres, entités ; pièges : questions sans réponse, homonymes, référentiels pas à jour), 30 % jury
(démo + pitch 5 min). Départage : latence médiane, puis tokens.

1. **Contrat d'interface** : le jury appelle `team_bot.answer(question) -> str`. Ne jamais renommer `team_bot.py`
   ni changer la signature.
2. **Modèle imposé** : tout appel LLM passe par `src/llm.py` (fonction `chat`). Aucun autre client LLM ailleurs.
3. **Autre base** : la notation se fait sur une base différente de même schéma. **Aucun chiffre, ID, seuil ou
   date codé en dur** dans le code du bot. Seuils → table `regles_metier` ; « aujourd'hui » → `meta.date_reference`.
4. **180 s max** par question (budget interne 150 s). Toujours terminer par la ligne `Réponse courte: …`.
5. **Mieux vaut s'abstenir qu'inventer** : `Réponse courte: Je ne sais pas` (constante `ABSTENTION`).
6. Chaque chiffre vient d'un outil, chaque affirmation d'une source (article précis, URL d'API + date).

## 3. Statut de ce dépôt : PRÉ-KIT d'entraînement

Ce dépôt est une **réplique** construite AVANT le hackathon pour s'entraîner. Le jour J, l'organisation fournit son
kit officiel (agent, 16 outils de contrôle, MCP, jeu de dev, `eval_local`, `docs/GUIDE_PAS_A_PAS.md`).
**Règle de migration** : on porte NOS outils/prompts dans LEUR kit, jamais l'inverse. Le fichier officiel gagne
toujours (README officiel > ce fichier en cas de conflit : format d'abstention, notation, signature de `llm.chat`).

Correspondance avec le kit officiel :

| Kit officiel (guide) | Ici |
|---|---|
| `team_bot.answer(question)` | `team_bot.py` |
| `src/llm.py` (modèle imposé) | `src/llm.py` (multi-backend, à remplacer) |
| `src/agent.py` (prompt + routage) | `src/agent.py` |
| `src/qdd/` (16 contrôles) | `src/qdd/checks.py` (16 contrôles) |
| `mcp_servers.json` | `mcp_servers.json` |
| `data/enrichi/` (corpus réglementaire) | `data/enrichi/corpus_reglementaire.jsonl` |
| `dev_set.jsonl` | `data/dev_set.jsonl` (+ gold calculés dans `eval/questions.py`) |
| `eval_local` | `eval/eval_local.py` |

## 4. Réel vs fictif (important pour ne rien inventer)

| Donnée | Nature | Fichier |
|---|---|---|
| Base interne mutuelle | **FICTIVE**, générée (graine) | `data/interne/mutuelle.db` (+ CSV), `schema.sql` |
| Entreprises clientes | **FICTIVES** (SIREN valides Luhn mais commençant par 9) — ne pas les chercher dans Sirene comme de vraies sociétés | table `entreprises` |
| FINESS | **RÉEL** : 32 établissements IDF (extraction data.gouv du 04/05/2026) ; national via `fetch_public_data.py` | `data/public/finess/` |
| Code de la sécurité sociale | **RÉEL** (base LEGI, nov. 2026), 41 articles ciblés | `data/public/reglementaire/code_securite_sociale.jsonl` |
| RGPD, CMF (LCB-FT), Code de la mutualité | **RÉEL après** `python scripts/fetch_public_data.py` ; sinon **fiches repères** (paraphrases, `officiel: false`) | `fiches_reperes.yaml` |
| Sirene, BODACC, gels d'avoirs | **RÉEL, en direct** (API publiques) | `src/tools/public_apis.py` |

`data/interne/_manifest_anomalies.json` liste les anomalies injectées : **réservé aux humains pour déboguer.
Le code du bot ne doit JAMAIS le lire** (ce serait du codage en dur déguisé).

## 5. Architecture

```
question ─► team_bot.answer ─► src/agent.run  (AGENT_BACKEND=langchain par défaut, =maison en secours)
                                  ├─ route(question)       mots-clés -> familles -> sous-ensemble d'outils
                                  ├─ langchain : src/agent_lc.run = create_agent (LangGraph) + ChatKitImpose -> src/llm.chat
                                  │   outils générés depuis le registre (src/tools/lc_tools.py) ; outils d'un même tour en parallèle
                                  ├─ maison    : boucle LLM (src/llm.chat), outils d'un même tour en parallèle (threads)
                                  ├─ les deux  : ⇄ src/tools/registry.call (conversion des arguments selon le schéma)
                                  │     interne : describe_schema, sql_query (lecture seule), regles_metier, list_checks, run_check
                                  │     externe : finess_lookup, finess_search, sirene_search, bodacc_procedures,
                                  │               verifier_prestataires (FINESS→Sirene→BODACC par lot), gels_avoirs_check
                                  │     réglementaire : reg_search (BM25), reg_article
                                  └─ garde-fous : budget temps, nb d'étapes, ligne « Réponse courte » forcée
                                  └─ événements (on_event) : routage + mots-clés, décision du LLM, résultat d'outil, fin
                                     -> affichés en direct par app_streamlit.py (AgentResult.events)
app_streamlit.py  = vitrine (chat + déroulé de la boucle, évaluation, données, modèle sémantique). Jamais de logique métier dedans.
src/semantique.py = modèle sémantique affiché (outils, routage, dictionnaire de données, sources, prompt), lu depuis les sources de vérité.
```

## 6. Commandes

```bash
uv sync                                   # installer (variante pip : pip install -r requirements.txt)
cp .env.example .env                      # renseigner LLM_* (sans clé : mode mock)
python scripts/smoke_test.py [--live]     # test de fumée (--live : API publiques + LLM + bout en bout)
python -m pytest -q                       # tests sans réseau ni LLM
streamlit run app_streamlit.py            # interface
python -m eval.eval_local                 # score au barème sur le jeu de dev
python -m eval.eval_local --ids int_01 reg_02 --workers 4
python scripts/generate_internal_db.py --seed 7 --out data/interne_variante   # « autre base »
python -m eval.eval_local --db data/interne_variante/mutuelle.db             # test anti-codage en dur
python scripts/fetch_public_data.py       # vrais textes + FINESS national (nécessite Internet)
python scripts/build_corpus.py            # reconstruit le corpus après fetch
python scripts/mcp_client.py --url <lien> outils            # jour J : explorer le MCP de données
python scripts/importer_donnees.py data/import/ --base data/interne/mutuelle.db --out data/interne_mcp/mutuelle.db
                                          # nouvelle base depuis CSV/JSON/Parquet + diagnostic (src/donnees.py)
ruff check . && ruff format .
```

## 7. Conventions de code

- Python ≥ 3.11, typé, `ruff` (config dans `pyproject.toml`). Dépendances via `uv add` ; garder `requirements.txt`
  à jour (`uv export --no-hashes > requirements.txt`) pour RHODS/JupyterLab sans uv.
- Bonnes pratiques de description et d'appel des outils : `docs/AMELIORATIONS_OUTILS.md` (codes [BP-x]/[PY-x] dans le code).
  Un outil se déclare **uniquement** dans `src/tools/registry.py` : la version LangChain en est générée (pas de `@tool` en double).
- Un outil = une fonction pure qui renvoie un **dict JSON-sérialisable** contenant ses preuves (`sql`, `source`,
  `interroge_le`, `ids`, `count`). Les erreurs sont renvoyées en `{"error": ...}`, jamais levées vers l'agent.
- Outils **par lot** (listes) plutôt qu'unitaires ; cache disque pour les API (`data/cache/`).
- Sorties d'outils compactes : compter en SQL, tronquer les listes (`MAX_IDS_RETURNED`), ne jamais renvoyer une table entière.
- La note et son explication viennent d'une seule fonction : `eval/eval_local.explain()` (étapes Format, Preuves,
  Réponse attendue, Comparaison, Verdict) ; `score()` en dépend. Ne jamais noter ailleurs.
- Toute nouvelle question du banc d'essai a un **gold calculé par fonction** dans `eval/questions.py` (jamais une valeur
  figée sauf texte réglementaire stable), puis `python -m eval.eval_local --export data/dev_set.jsonl`.
- Ne pas modifier la base : `src/db.py` ouvre en lecture seule et refuse tout ce qui n'est pas SELECT/WITH.
- Tests sans réseau : `LLM_BACKEND=mock`, LLM simulé par `monkeypatch` (voir `tests/test_kit.py`).

## 8. Pièges connus (à faire repérer par le bot)

- **NIR** : clé fausse, longueur, sexe incohérent (clé recalculée → le format seul ne suffit pas), Corse 2A/2B.
- **Prélèvements après résiliation**, résiliation antérieure à la date d'effet, contrats suspendus.
- **Sinistres** : sans justificatif *valide* (≠ sans justificatif), doublons, déclaration avant soin, soin hors garantie,
  FINESS inconnu du référentiel.
- **Référentiel pas à jour** : FINESS dit « ouvert », Sirene dit « fermé » → croire Sirene et le dire.
- **Homonymes** : deux entreprises clientes ont la même raison sociale ; Sirene renvoie plusieurs résultats → SIREN ou abstention.
- **Questions sans réponse** (donnée absente, article inexistant) → abstention.
- **Seuils** : celui de la question prime ; sinon `regles_metier`. « Au-delà de 72 h » = strictement supérieur.
  Si la règle manque, le contrôle prend une valeur de secours et le signale dans `origine_parametres` : le dire, ou s'abstenir.
- **Fiches repères** (`officiel: false`) : utiles pour router, mais signaler que ce n'est pas le texte officiel.

## 9. Répartition par rôle (où travailler)

| Rôle | Périmètre | Fichiers | Livrable |
|---|---|---|---|
| Manager (Ludovic) | priorités, suivi du score | `docs/CARTE_DES_QUESTIONS.md`, `data/dev_set.jsonl` | carte des questions, points d'étape |
| DS données internes | contrôles, jointures, anomalies | `src/qdd/`, `src/db.py` | outils de contrôle fiables |
| DS OpenData / MCP | Sirene, BODACC, gels, data.gouv | `src/tools/public_apis.py`, `mcp_servers.json` | 3 à 6 sources testées (H+1:00) |
| DS réglementaire | textes et citations | `scripts/fetch_public_data.py`, `data/public/reglementaire/`, `src/tools/reglementaire.py` | recherche dans les textes |
| DS agent & évaluation | prompt, routage, score | `src/agent.py`, `eval/` | score eval_local, régressions |

## 10. Avant de dire « terminé »

1. `python -m pytest -q` vert ; 2. `python -m eval.eval_local` sans régression vs le dernier rapport (`eval/reports/`) ;
3. même score (à ±1) sur une base variante (`--db`) ; 4. latence médiane < 30 s ; 5. aucune valeur en dur
   (`grep -rnE "C0[0-9]{5}|S0[0-9]{6}|A0[0-9]{5}" src/ team_bot.py` ne doit rien renvoyer ; voir `/robustesse`).
