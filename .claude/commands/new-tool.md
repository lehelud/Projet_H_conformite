Crée un nouvel outil pour l'agent : $ARGUMENTS

1. Implémente la fonction dans le bon module (`src/qdd/checks.py` pour un contrôle interne, `src/tools/public_apis.py`
   pour une API, `src/tools/reglementaire.py` pour les textes). Elle renvoie un dict JSON-sérialisable avec ses preuves
   (`sql` ou `source` + `interroge_le`, `count`, `ids`) et `{"error": ...}` en cas d'échec — jamais d'exception.
2. Accepte des LISTES (traitement par lot) dès que c'est pertinent ; mets en cache les appels réseau.
3. Aucun seuil en dur : paramètre optionnel, défaut lu dans `regles_metier`.
4. Déclare-la dans `src/tools/registry.py` (schéma JSON + familles de routage), en suivant la checklist de
   `docs/AMELIORATIONS_OUTILS.md` (section 8) :
   - nom verbe + objet [BP-1] ; description « quoi / QUAND / QUAND NE PAS / RENVOIE / PIÈGE » [BP-2][BP-6] ;
   - chaque paramètre typé et décrit, avec un exemple [BP-3] ; `enum` généré depuis la source de vérité [BP-4] ;
   - `number` / `boolean` plutôt que `string` [BP-5] (la conversion est faite par `registry.call`).
   Ne PAS l'écrire aussi avec `@tool` : la version LangChain est générée automatiquement (`src/tools/lc_tools.py`).
5. Ajoute un test sans réseau dans `tests/test_kit.py` ; `tests/test_outils.py` vérifie déjà type, description et
   RENVOIE pour tout outil du registre. Lance `python -m pytest -q`.
6. Lance `/eval` sur la famille concernée pour vérifier le gain.
