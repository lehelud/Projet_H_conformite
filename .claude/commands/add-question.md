Ajoute une question au banc d'essai : $ARGUMENTS

1. Classe-la : famille (interne / externe / reglementaire / mixte) et type de notation
   (nombre / ids / exact / texte / abstention / live).
2. Ajoute-la dans `eval/questions.py` avec un id unique (`int_NN`, `ext_NN`, `reg_NN`, `mix_NN`, `pie_NN`).
   Le gold DOIT être une fonction qui le calcule sur la base courante (via `src.qdd.checks` ou `db.scalar`),
   jamais une valeur figée — sauf règle réglementaire stable (ex. 72 h).
3. Varie volontairement seuils / filtres / entités par rapport aux questions existantes (le jeu caché le fera).
4. Régénère : `python -m eval.eval_local --export data/dev_set.jsonl`, puis teste : `python -m eval.eval_local --ids <id>`.
5. Vérifie le gold sur une base variante (`--db data/interne_variante/mutuelle.db`).
