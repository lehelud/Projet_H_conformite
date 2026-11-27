# Rôles, jalons et pitch

## Jalons
| Quand | Jalon | Critère de réussite |
|---|---|---|
| H+0:30 | Carte des questions | `docs/CARTE_DES_QUESTIONS.md` rempli, rôles attribués, score de départ mesuré |
| H+1:00 | Sources | 3 à 6 sources testées (`smoke_test.py --live`) : FINESS, Sirene, BODACC, gels, data.gouv, textes |
| H+1:30 | Banc d'essai | 15 à 30 questions maison dans `eval/questions.py`, gold calculés |
| Toutes les 2 h | Point d'étape | score, régressions, tâches (tableau de la carte des questions) |
| Fin | Pitch | 5 min : démo + limites |

## Checklist « Sources » (H+1:00) — DS OpenData
- [ ] Sirene : recherche par SIREN, par SIRET, par nom (homonymes ?) ; champ `etat_administratif` A/C
- [ ] BODACC : filtre par SIREN fonctionnel (`registre like`), familles « Procédures collectives »
- [ ] Gels d'avoirs : téléchargement JSON, structure `Publications.PublicationDetail`, taille du registre
- [ ] FINESS national chargé (≈ 100 000 lignes) — ou celui embarqué dans le kit officiel
- [ ] MCP data.gouv branché dans Claude Code (`mcp_servers.json`)
- [ ] Textes : RGPD art. 33, CMF L561-12, Code de la mutualité L221-10 retrouvés par `reg_search`
- [ ] Fiches repères `a_verifier: true` vérifiées contre le texte officiel

## Trame de pitch (5 min)
1. **Le problème** (30 s) : en conformité, une réponse fausse coûte plus cher qu'un « je ne sais pas ».
2. **Démo** (2 min 30) : une question mixte dans Streamlit → réponse + preuves dépliées (SQL, FINESS→Sirene→BODACC, article cité).
   Puis un piège (homonyme ou question sans réponse) → abstention argumentée.
3. **Comment c'est fiable** (1 min) : chiffres issus d'outils, routage, contrôles prêts, robustesse testée sur une autre base.
4. **Mesures** (30 s) : score eval_local, latence médiane, tokens par question.
5. **Limites et suite** (30 s) : sources en direct (disponibilité), textes à jour, supervision humaine des alertes LCB-FT.
