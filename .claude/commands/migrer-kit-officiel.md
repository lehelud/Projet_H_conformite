Jour J : porte notre travail dans le kit officiel situé dans : $ARGUMENTS

1. Lis le README officiel et `docs/GUIDE_PAS_A_PAS.md` du kit : note le format d'abstention, la notation exacte,
   la signature de `src/llm.py` et la structure de `dev_set.jsonl`. Mets à jour `ABSTENTION` et `eval/eval_local.py`
   si besoin. Le kit officiel gagne toujours en cas de conflit.
2. Ne touche pas à leur `team_bot.py` ni à leur `src/llm.py` (modèle imposé). Adapte nos appels à leur `llm`.
3. Compare leurs 16 contrôles `src/qdd/` aux nôtres : garde les leurs, ajoute seulement ceux qui manquent.
4. Porte nos outils externes (`public_apis.py`, `verifier_prestataires`) et réglementaires (BM25, corpus) s'ils sont
   absents ou moins bons ; branche-les dans leur agent.
5. Reprends notre prompt système (règles d'abstention, pièges, format) en le fusionnant avec le leur.
6. Mesure le score de départ AVANT toute modification, puis après chaque portage (eval officiel).
