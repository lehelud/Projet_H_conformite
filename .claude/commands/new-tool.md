Crée un nouvel outil pour l'agent : $ARGUMENTS

1. Implémente la fonction dans le bon module (`src/qdd/checks.py` pour un contrôle interne, `src/tools/public_apis.py`
   pour une API, `src/tools/reglementaire.py` pour les textes). Elle renvoie un dict JSON-sérialisable avec ses preuves
   (`sql` ou `source` + `interroge_le`, `count`, `ids`) et `{"error": ...}` en cas d'échec — jamais d'exception.
2. Accepte des LISTES (traitement par lot) dès que c'est pertinent ; mets en cache les appels réseau.
3. Aucun seuil en dur : paramètre optionnel, défaut lu dans `regles_metier`.
4. Déclare-la dans `src/tools/registry.py` (schéma JSON + familles de routage) avec une description qui dit
   QUAND l'utiliser.
5. Ajoute un test sans réseau dans `tests/test_kit.py` et lance `python -m pytest -q`.
6. Lance `/eval` sur la famille concernée pour vérifier le gain.
