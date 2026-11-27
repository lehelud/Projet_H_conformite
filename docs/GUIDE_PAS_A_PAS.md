# Guide pas à pas (pré-kit)

## Les dix premières minutes
1. **Installer** : `uv sync` (ou `pip install -r requirements.txt`, éventuellement avec `-i <index PyPI interne>` sur RHODS).
2. **Configurer le LLM** : `cp .env.example .env`, renseigner `LLM_BACKEND`, `LLM_MODEL`, `LLM_API_KEY` (et `LLM_BASE_URL`
   pour une passerelle compatible OpenAI). Sans clé, le bot passe en mode mock (il s'abstient toujours).
3. **Test de fumée** : `python scripts/smoke_test.py` puis `python scripts/smoke_test.py --live`.
4. **Poser une question dans l'app** : `streamlit run app_streamlit.py`.
5. **Mesurer le score de départ** : `python -m eval.eval_local` — noter le score AVANT de coder.

## Récupérer les vrais textes (poste avec Internet)
```bash
python scripts/fetch_public_data.py        # FINESS national, RGPD, Code de la mutualité, CMF (LCB-FT), CSS, gels
python scripts/build_corpus.py             # les fiches repères sont remplacées par les articles officiels
python -m pytest -q
```
Si une source échoue (proxy, allowlist), les autres continuent ; les fiches repères restent en secours.

## Boucle de travail (toutes les 2 h : point d'étape)
1. Choisir 3 questions perdues dans le dernier rapport (`eval/reports/`).
2. Corriger (outil, prompt ou routage) — une cause à la fois.
3. `python -m eval.eval_local` : pas de régression ? on garde. Sinon on revient en arrière.
4. Vérifier sur une base variante (`/robustesse` dans Claude Code).

## Interface Streamlit
`app_streamlit.py` : onglet Chat (réponse + preuves dépliables : outils, arguments, sorties), onglet Évaluation
(lancer un sous-ensemble du jeu de dev, score au barème, latence, tokens), onglet Données (aperçu des tables,
contrôles QDD). C'est la base de la démo du pitch.
