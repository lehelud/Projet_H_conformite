# 🛡️ Chatbot de conformité mutuelle — preuves à l'appui

[![Démo Streamlit](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://projethconformite.streamlit.app/)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Statut](https://img.shields.io/badge/statut-pr%C3%A9--kit%20d'entra%C3%AEnement-orange)

**▶ Démo en ligne : <https://projethconformite.streamlit.app/>**

Un agent conversationnel qui répond aux questions de **conformité d'une mutuelle santé** en croisant trois mondes
— la base de gestion interne, les registres publics interrogés en direct et les textes réglementaires — et qui
**justifie chaque réponse** (requête SQL, URL d'API et date, article cité). Quand les preuves manquent, il
**s'abstient** plutôt que d'inventer.

---

## Contexte

Projet préparé pour un **hackathon d'IA agentique**. Le défi : construire le chatbot de
conformité **le plus fiable, pas le plus bavard**. Le barème le traduit directement :

| Résultat | Points |
|---|---|
| Bonne réponse | **+1** |
| Abstention (« Je ne sais pas ») | **0** |
| Réponse fausse | **−0,25** |

La notation (70 % automatique, 30 % jury démo + pitch) se fait sur un **jeu de questions caché** et sur une
**autre base de données de même schéma** : aucun chiffre, identifiant, seuil ou date ne peut être codé en dur.
Le jeu caché contient des pièges : homonymes, référentiels pas à jour, questions sans réponse.

> **Statut** : ce dépôt est un **pré-kit d'entraînement**, une réplique construite avant l'événement. Le jour J,
> l'organisation fournit son kit officiel (modèle LLM imposé, outils de contrôle, jeu de dev) ; nos outils et
> prompts y sont portés (`/migrer-kit-officiel`).

## Le problème métier

Un responsable conformité de mutuelle doit répondre vite à des questions comme :

| Famille | Exemple | Ce qu'il faut |
|---|---|---|
| **Interne** | « Combien de contrats résiliés sont encore prélevés, et pour quel montant ? » | un chiffre exact tiré de la base |
| **Externe** | « Cet établissement de santé est-il toujours en activité ? Fait-il l'objet d'une procédure collective ? » | FINESS → Sirene → BODACC, en direct |
| **Réglementaire** | « Quel est le délai de notification d'une violation de données à la CNIL ? » | l'article exact (RGPD art. 33) |
| **Mixte** | « Combien de sinistres ont été payés à des établissements aujourd'hui fermés ? » | chiffre interne + vérification en ligne + règle applicable |

Les données sont piégées comme dans la vraie vie : NIR à clé invalide ou sexe incohérent, prélèvements après
résiliation, sinistres sans justificatif *valide*, doublons, FINESS « ouvert » mais Sirene « fermé »,
entreprises homonymes…

## Ce que fait l'agent

```mermaid
flowchart LR
    Q[Question] --> R{Routage<br/>mots-clés}
    R -->|interne| I[describe_schema · sql_query<br/>run_check 16 contrôles · regles_metier]
    R -->|externe| E[finess_lookup · sirene_search<br/>bodacc_procedures · gels_avoirs_check<br/>verifier_prestataires par lot]
    R -->|réglementaire| G[reg_search BM25 · reg_article]
    I & E & G <--> L[Agent LangChain<br/>create_agent → src/llm.chat]
    L --> F[Garde-fous<br/>budget 150 s · nb d'étapes<br/>ligne « Réponse courte » unique]
    F --> A[Réponse + preuves<br/>Réponse courte: …]
```

**Moteur de l'agent** : LangChain (`create_agent`, moteur LangGraph) par défaut. Un adaptateur (`ChatKitImpose`)
fait passer chaque appel par `src/llm.chat`, pour respecter la règle du modèle imposé. Les outils d'un même tour
s'exécutent en parallèle. La boucle maison historique reste disponible en secours : `AGENT_BACKEND=maison`.

**Principes de fiabilité**
- **Chaque chiffre vient d'un outil** (SQL en lecture seule, contrôle qualité, API publique) — jamais de la mémoire du modèle.
- **Chaque affirmation cite sa source** : article précis, ou URL d'API + date d'interrogation. Le prompt interdit de
  citer un article qu'aucun outil n'a renvoyé.
- **Abstention plutôt qu'invention** : donnée absente, homonymes non départagés, API en panne → `Réponse courte: Je ne sais pas`.
- **Robuste à une autre base** : seuils lus dans `regles_metier`, « aujourd'hui » = `meta.date_reference`, aucune valeur en dur.
- **Sortie normalisée** : la réponse se termine toujours par une seule ligne `Réponse courte: <valeur>` (nombre, liste d'IDs ou phrase).
- **Outils bien décrits** : chaque paramètre est typé et documenté, avec des listes fermées (16 contrôles, codes
  juridiques) ; les arguments du LLM sont convertis selon le schéma (`"72"` → `72`). Un outil se déclare une seule
  fois, dans `src/tools/registry.py` ; sa version LangChain en est générée. Détail : [`docs/AMELIORATIONS_OUTILS.md`](docs/AMELIORATIONS_OUTILS.md).

## L'application Streamlit

<https://projethconformite.streamlit.app/> — quatre onglets :
- **💬 Chat** : posez une question et suivez **la boucle de l'agent en direct** : famille retenue et mots-clés
  déclencheurs, outils proposés au LLM, outil choisi à chaque étape avec ses arguments, résultat de chaque outil,
  motif de fin. Le déroulé se replie ensuite dans l'historique ; latence, tokens et appels LLM sous chaque réponse.
- **📊 Évaluation** : la méthode de vérification expliquée (5 étapes, pourquoi s'y fier, limites) ; passage du jeu
  de dev (32 questions, 4 familles + pièges) avec, pour chaque question, la vérification détaillée (format, preuves,
  origine de la réponse attendue, comparaison, verdict) ; **question libre** en langage naturel, vérifiée et notée
  comme le jeu de dev si l'on indique la réponse attendue.
- **🗄️ Données** : aperçu de la base interne et des 16 contrôles qualité.
- **🧠 Modèle sémantique** : tout ce que l'agent sait, voit et peut faire, lu directement dans le code et la base :
  schéma de la boucle, mots-clés de routage (avec un testeur), fiche de chaque outil (paramètres et schéma JSON exact
  envoyé au LLM), diagramme et dictionnaire des données internes, règles métier, sources, corpus, prompt système.

Sur téléphone, les questions d'exemple sont dans le panneau latéral (chevrons `>>` en haut à gauche).

La démo utilise un LLM gratuit compatible OpenAI (**Groq, `openai/gpt-oss-120b`**). Sans clé, l'app tourne en
**mode mock** : l'interface et les données fonctionnent, le chat s'abstient systématiquement.

## Données : réel ou fictif ?

| Donnée | Nature |
|---|---|
| Base interne (assurés, contrats, prélèvements, sinistres, justificatifs, alertes, violations) | **Fictive**, générée (`scripts/generate_internal_db.py`) |
| Entreprises clientes | **Fictives** (SIREN valides mais commençant par 9) |
| FINESS — 32 établissements d'Île-de-France | **Réel** (data.gouv, 04/05/2026) ; national via `fetch_public_data.py` |
| Code de la sécurité sociale — 41 articles | **Réel** (base LEGI) |
| RGPD, Code monétaire et financier (LCB-FT), Code de la mutualité | Réels après `fetch_public_data.py`, sinon **fiches repères** signalées `officiel: false` |
| Sirene, BODACC, gels d'avoirs | **Réels, interrogés en direct** (API publiques) |

Provenance et licences : [`docs/SOURCES.md`](docs/SOURCES.md).

## Démarrage local

```bash
py -3.12 -m venv .venv && .venv/Scripts/activate      # Windows (Linux/macOS : python3.12 -m venv .venv && source .venv/bin/activate)
uv sync                                                # ou, sans uv (RHODS / JupyterLab) : pip install -r requirements.txt
cp .env.example .env                                   # renseigner LLM_* (sans clé : mode mock)
python -m pytest -q                                    # tests sans réseau ni LLM
python scripts/smoke_test.py --live                    # API publiques + LLM + bout en bout
streamlit run app_streamlit.py                         # interface
python -m eval.eval_local                              # score au barème sur le jeu de dev
AGENT_BACKEND=maison python -m eval.eval_local         # même évaluation avec la boucle maison (comparaison)
```

Jour J, alimenter la base avec le MCP de données fourni par l'organisation (procédure détaillée dans
[`docs/GUIDE_PAS_A_PAS.md`](docs/GUIDE_PAS_A_PAS.md)) :
```bash
python scripts/mcp_client.py --url <lien-mcp> outils
python scripts/mcp_client.py --url <lien-mcp> appeler <outil> --args '{"table": "sinistres"}' --out data/import/sinistres.json
python scripts/importer_donnees.py data/import/ --base data/interne/mutuelle.db --out data/interne_mcp/mutuelle.db
```

Test anti-codage en dur sur une base variante :
```bash
python scripts/generate_internal_db.py --seed 7 --out data/interne_variante
python -m eval.eval_local --db data/interne_variante/mutuelle.db
```

## Déploiement (Streamlit Community Cloud)

1. [share.streamlit.io](https://share.streamlit.io) → *Create app* → ce dépôt, branche `main`, fichier `app_streamlit.py`, Python 3.12.
2. *Settings > Secrets* : coller [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example) avec la vraie clé
   (clé gratuite : [console.groq.com](https://console.groq.com), modèle `openai/gpt-oss-120b`). Sans clé : `LLM_BACKEND = "mock"`.
3. Chaque `git push` sur `main` redéploie l'app automatiquement.

## Structure du dépôt

```
team_bot.py              contrat d'interface du jury : answer(question) -> str   (NE PAS MODIFIER)
app_streamlit.py         vitrine : chat + déroulé de la boucle, évaluation, données, modèle sémantique
src/agent.py             routage, prompt système, boucle maison, garde-fous, événements, normalisation de la sortie
src/agent_lc.py          agent LangChain (create_agent / LangGraph), moteur par défaut
src/lc_chat_model.py     adaptateur LangChain -> src/llm.chat (modèle imposé)
src/llm.py               passerelle LLM unique (OpenAI-compatible / Anthropic / mock)
src/semantique.py        modèle sémantique affiché (outils, routage, dictionnaire de données, sources, prompt)
src/qdd/checks.py        16 contrôles qualité (formats, chronologie, doublons, jointures, règles métier)
src/tools/               FINESS, Sirene, BODACC, gels d'avoirs, corpus réglementaire, registre d'outils (+ version LangChain)
data/interne/            base fictive (SQLite + CSV + schema.sql)
data/public/             FINESS réel, textes officiels, fiches repères
data/enrichi/            corpus réglementaire indexé (BM25)
data/dev_set.jsonl       32 questions de dev
eval/                    questions + gold calculés par fonction, évaluation au barème
scripts/                 génération de base, téléchargement des sources, corpus, test de fumée
docs/                    guide pas à pas, carte des questions, rôles & jalons & pitch, sources, bonnes pratiques des outils
tests/                   tests sans réseau ni LLM (31), pour les deux moteurs
CLAUDE.md                règles du projet pour Claude Code (/eval, /add-question, /new-tool, /robustesse)
```

## Limites connues

- Sources publiques interrogées **en direct** : leur disponibilité conditionne les réponses externes (l'agent s'abstient si une API est en panne).
- Sans `fetch_public_data.py`, RGPD / CMF / Code de la mutualité reposent sur des **paraphrases** signalées comme telles.
- Le FINESS embarqué est un **échantillon** francilien ; un établissement hors échantillon est traité comme inconnu.
- La démo publique utilise un modèle gratuit à quotas : latence variable, erreurs 429 possibles en cas d'affluence.
- Les décisions de conformité (déclaration Tracfin, notification CNIL…) restent sous **supervision humaine**.
