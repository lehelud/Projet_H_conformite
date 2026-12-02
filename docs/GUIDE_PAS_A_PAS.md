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

---

## Jour J : alimenter la base avec le MCP de données

Sans données, le bot ne peut que s'abstenir. L'organisation fournit un lien MCP pour enrichir la base et tester.
Le bot noté n'utilise pas ce MCP : il lit toujours une base SQLite, en lecture seule. Le MCP sert à fabriquer ou
enrichir cette base pendant la coding session.

| Étape | Commande | Ce qu'on vérifie |
|---|---|---|
| 1. Explorer le serveur | `python scripts/mcp_client.py --url <lien> outils` | outils et paramètres disponibles (ajouter `--header "Authorization=Bearer <jeton>"` si besoin) |
| 2. Récupérer les données | `python scripts/mcp_client.py --url <lien> appeler <outil> --args '{"table": "sinistres"}' --out data/import/sinistres.json` | un fichier par table, nommé comme la table |
| 3. Construire la base | `python scripts/importer_donnees.py data/import/ --base data/interne/mutuelle.db --out data/interne_mcp/mutuelle.db` | rapport : lignes importées, colonnes ignorées ou manquantes, diagnostic |
| 4. Diagnostiquer | onglet 🗄️ Données de l'app (`MUTUELLE_DB=data/interne_mcp/mutuelle.db streamlit run app_streamlit.py`) | verdict prêt / avec réserves / insuffisant |
| 5. Évaluer | `python -m eval.eval_local --db data/interne_mcp/mutuelle.db` | même score qu'avant (à ±1) ; sinon un contrôle dépend de la base |

Points d'attention :
- **Base de référence intacte** : l'import écrit toujours une NOUVELLE base (`--out`) ; sans `--base`, il part d'une base vide créée depuis `schema.sql`.
- **Règles métier** : si `regles_metier` n'a plus un seuil, le contrôle prend une valeur de secours et le dit dans
  `origine_parametres` ; le diagnostic le signale aussi. Compléter la règle plutôt que de laisser le secours.
- **Date de référence** : sans `meta.date_reference`, les délais et retards sont incalculables (diagnostic bloquant).
- **Formats acceptés à l'import** : CSV, JSON, JSONL, Parquet (Excel avec `uv add openpyxl`).
- **Les 4 règles du jeu restent valables** : `team_bot.answer` inchangé, LLM via `src/llm.py`, aucune valeur en dur
  (la base de notation sera encore une autre), 180 s par question.

