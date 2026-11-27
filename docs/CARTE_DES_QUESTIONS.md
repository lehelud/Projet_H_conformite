# Carte des questions (livrable manager — H+0:30)

But : savoir **quelles questions rapportent le plus pour le moins d'effort**, et qui s'en occupe.
Rappel barème : +1 / 0 / −¼ → toute question à faible confiance doit d'abord devenir une **abstention propre** (+0,25 par rapport à une erreur).

| Famille | Exemples (jeu de dev) | Outils clés | Risques / pièges | Priorité | Responsable |
|---|---|---|---|---|---|
| Interne — prélèvements | int_01-03 contrats résiliés encore prélevés, montant indu | `run_check contrats_resilies_preleves` | prélèvement rejeté ≠ prélevé ; filtre de période | P1 | DS internes |
| Interne — identité | int_04-05 NIR invalides | `run_check nir_invalides` | sexe incohérent, Corse, longueur | P1 | DS internes |
| Interne — sinistres | int_06-08, 14, 17 sans justificatif, FINESS inconnu, doublons, hors garantie | `sinistres_sans_justificatif`, `finess_inconnus`, `doublons`, `soins_hors_garantie` | seuil de la question vs `regles_metier` ; justificatif non valide | P1 | DS internes |
| Interne — conformité | int_09-13 violations, alertes, espèces | `violations_hors_delai`, `alertes_*`, `operations_especes` | « au-delà » = strict ; date de référence de la base | P1 | DS internes |
| Externe — FINESS | ext_01-02 SIREN, catégorie | `finess_lookup` | FINESS absent → abstention | P1 | DS OpenData |
| Externe — en direct | ext_03-05 BODACC, Sirene, gels | `bodacc_procedures`, `sirene_search`, `gels_avoirs_check` | homonymes, API en panne, référentiel pas à jour | P2 | DS OpenData |
| Réglementaire | reg_01-05 72 h, 5 ans, 2 mois, 1 mois, contrat responsable | `reg_search`, `reg_article` | citer l'article exact ; fiche repère ≠ texte officiel | P1 | DS réglementaire |
| Mixte | mix_01-02 | combinaison | latence (paralléliser, outils par lot) | P2 | DS agent |
| Pièges | pie_01-03 hors périmètre, homonymes, article inexistant | prompt d'abstention | sur-confiance | P1 | DS agent |

## Questions que le jeu caché va probablement varier
- seuils (100 € → 250 €), périodes (« depuis le 1er janvier 2026 »), statuts (payé / en cours), types d'actes ;
- autres entités (autre FINESS, autre SIREN, autre article) ;
- formulations négatives (« combien de contrats NE sont PAS… »), unités (heures vs jours, euros arrondis).

## Suivi du score (à remplir à chaque point d'étape)
| Heure | Score dev | Interne | Externe | Régl. | Mixte | Latence méd. | Tokens | Décisions |
|---|---|---|---|---|---|---|---|---|
| H+0:30 | | | | | | | | |
| H+2:00 | | | | | | | | |
| H+4:00 | | | | | | | | |
