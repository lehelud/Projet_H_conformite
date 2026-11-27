Vérifie que le bot ne dépend pas de la base de dev (la notation se fait sur une autre base).

1. `python scripts/generate_internal_db.py --seed ${ARGUMENTS:-7} --out data/interne_variante`
2. `python -m eval.eval_local --db data/interne_variante/mutuelle.db --workers 4`
3. Compare au score sur la base de dev : un écart > 1 point signale une dépendance cachée.
4. Cherche les valeurs en dur : `grep -rnE "C0[0-9]{5}|S0[0-9]{6}|A0[0-9]{5}|20(24|25|26)-[0-9]{2}-[0-9]{2}" src/ team_bot.py`
   et toute constante numérique suspecte dans `src/agent.py` (prompt compris).
5. Rapporte les causes et les corrections proposées.
