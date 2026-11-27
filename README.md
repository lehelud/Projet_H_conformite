# Chatbot de conformité mutuelle — pré-kit d'entraînement

Hackathon Agentic AI (Groupe VYV × Blent.ai). Objectif : **le chatbot de conformité le plus fiable**, qui répond
preuves à l'appui en croisant base interne, sources publiques en direct et réglementation.

> Pour Claude Code : tout est dans [`CLAUDE.md`](CLAUDE.md) (mission, règles, architecture, commandes, pièges).
> Commandes dédiées : `/eval`, `/add-question`, `/new-tool`, `/robustesse`, `/migrer-kit-officiel`.

## Démarrage rapide
```bash
uv sync                       # ou : pip install -r requirements.txt
cp .env.example .env          # renseigner le LLM
python scripts/smoke_test.py --live
streamlit run app_streamlit.py
python -m eval.eval_local
```

## Contenu
```
team_bot.py                  contrat d'interface : answer(question) -> str   (NE PAS MODIFIER)
app_streamlit.py             interface (chat + preuves, évaluation, données)
src/llm.py                   passerelle LLM unique (à remplacer par celle du kit officiel)
src/agent.py                 routage, prompt, boucle d'outils, garde-fous
src/qdd/checks.py            16 contrôles qualité (manquants, formats, chronologie, doublons, jointures, métier)
src/tools/                   FINESS, Sirene, BODACC, gels d'avoirs, corpus réglementaire, registre d'outils
data/interne/                base FICTIVE (SQLite + CSV + schema.sql)
data/public/                 FINESS réel (échantillon IDF), textes officiels, fiches repères
data/enrichi/                corpus réglementaire indexé
data/dev_set.jsonl           32 questions de dev (4 familles + pièges)
eval/                        questions + gold calculés, évaluation au barème
scripts/                     génération de la base, téléchargement des sources publiques, corpus, test de fumée
docs/                        guide pas à pas, carte des questions, rôles & jalons & pitch, sources
```

## Réel ou fictif ?
Base interne et entreprises clientes : **fictives**. FINESS, Code de la sécurité sociale, Sirene, BODACC, gels
d'avoirs : **réels**. RGPD, CMF, Code de la mutualité : réels après `scripts/fetch_public_data.py`, sinon fiches
repères signalées comme telles. Détails : [`docs/SOURCES.md`](docs/SOURCES.md).

## Déploiement Streamlit Community Cloud
1. Sur [share.streamlit.io](https://share.streamlit.io) : *Create app* → ce dépôt, branche `main`,
   fichier principal `app_streamlit.py`, Python 3.12 (*Advanced settings*).
2. *Advanced settings > Secrets* : coller [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example)
   avec la vraie clé LLM. Clé gratuite : Groq (console.groq.com), modèle `openai/gpt-oss-120b`.
   Sans clé : `LLM_BACKEND = "mock"`, le bot s'abstient toujours.
3. Les dépendances sont lues dans `requirements.txt`.
