# Sources de données — provenance et licences

| Source | Statut dans le dépôt | Origine | Licence |
|---|---|---|---|
| FINESS — échantillon IDF (32 établissements : pharmacies, centres de santé, établissements de soins, médico-social) | embarqué, **réel** | data.gouv.fr, « FINESS Extraction du Fichier des établissements franciliens » (Région Île-de-France), données au 04/05/2026 | Licence Ouverte Etalab 2.0 |
| FINESS — national (~100 000 établissements) | à télécharger (`fetch_public_data.py finess`) | data.gouv.fr, ressource `etalab-cs1100502-stock` (Ministère de la Santé) | Licence Ouverte Etalab 2.0 |
| Code de la sécurité sociale (41 articles : L114-12/17, L161-36-x, L861-x, L871-1, R871-1/2, L911-x, L912-x) | embarqué, **réel** | base LEGI (DILA) via npm `@socialgouv/legi-data` 2.581.0 (novembre 2026) | Licence Ouverte Etalab 2.0 |
| Code de la mutualité | à télécharger | base LEGI via Hugging Face `louisbrulenaudet/code-mutualite` | Apache-2.0 (données LEGI) |
| Code monétaire et financier (L561-x, R561-x, L562-x) | à télécharger | base LEGI via Hugging Face `louisbrulenaudet/code-monetaire-financier` | Apache-2.0 (données LEGI) |
| RGPD (Règlement (UE) 2016/679, FR) | à télécharger | EUR-Lex CELEX 32016R0679 | réutilisation libre (décision 2011/833/UE) |
| Registre national des gels d'avoirs | en direct + instantané téléchargeable | DG Trésor, API publique | Licence Ouverte |
| Sirene — Annuaire des entreprises | en direct | recherche-entreprises.api.gouv.fr | Licence Ouverte |
| BODACC | en direct | bodacc-datadila.opendatasoft.com (DILA) | Licence Ouverte |
| Fiches repères (RGPD, CMF, Code de la mutualité) | embarqué, **paraphrases** | rédigées pour l'entraînement, `officiel: false` | — |
| Base interne mutuelle | embarquée, **fictive** | `scripts/generate_internal_db.py` (graine 42) | — |

Ce qui n'a pas pu être embarqué directement : le FINESS national, le RGPD, le Code de la mutualité et le CMF
(sites non joignables depuis l'environnement de préparation). Le script `fetch_public_data.py` les récupère sur un
poste connecté ; en attendant, les fiches repères assurent un fonctionnement dégradé, signalé dans les réponses.
