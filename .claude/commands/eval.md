Lance l'évaluation locale et analyse les résultats.

1. Exécute `python -m eval.eval_local $ARGUMENTS` (par défaut tout le jeu de dev, `--workers 4`).
2. Compare au rapport précédent le plus récent dans `eval/reports/` : liste les régressions (score en baisse) et les gains.
3. Pour chaque question à −0,25 : lis la trace (`tools`, `answer`) dans le rapport JSON, identifie la cause
   (mauvais outil, mauvais seuil, mauvais format de « Réponse courte », hallucination, piège non détecté).
4. Propose au plus 3 corrections ciblées (prompt, routage ou outil), par ordre de gain attendu au barème
   (+1 / 0 / −¼) : transformer un −¼ en abstention rapporte déjà +0,25.
5. Termine par un tableau : famille | score | latence médiane | tokens.
