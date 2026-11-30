# Livrables – POC « Avantages sportifs » (Sport Data Solution)

Dans ce document, `Code/` désigne le dossier du code, c'est-à-dire la racine du dépôt GitHub (ce dossier `Livrable/` y est recopié).

| Livrable demandé | Fichier(s) |
|---|---|
| Support de présentation (PDF) | `Presentation_POC_Avantages_Sportifs.pdf` (version modifiable : `.pptx`, avec notes de l'orateur) |
| Fichier Power BI **ou équivalent** (démo live) | `Rapport_BI_Metabase/` : tableau de bord Metabase exporté en PDF et PNG, plus sa définition (`definition_dashboard_metabase.json` : 17 questions SQL, dont la conformité mensuelle des trajets sportifs, et la mise en page). Le tableau de bord est recréé à l'identique par l'initialisation (`docker compose run --rm init --once`). |
| Lien vers le dépôt GitHub | `lien_github.txt` |

## Compléments
- `Manuel_utilisation_pipeline.pdf` : manuel d'exploitation destiné aux techniciens. Il couvre le déploiement, l'arrêt pour maintenance et le redémarrage, l'emplacement des fichiers de paramétrage avec toutes les options du `.env` et les paramètres métier, le Plan de Reprise d'Activité à partir des sauvegardes externes (perte de la base, perte totale de la machine) et le dépannage. Généré par `Code/docs/tools/gen_manuel.py`.
- `Fiche-technique_SODA.pdf` : fiche technique des 38 contrôles qualité Soda. Pour chaque règle, elle indique ce qui est contrôlé, pourquoi, son niveau (fail : bloque la publication ; warn : signale) et pourquoi le contrôle est placé à cet endroit du pipeline (données RH, couche silver, couche gold avant et après publication). Générée par `Code/docs/tools/gen_fiche_soda.py`.
- `Fiche-technique_CONTROLES.pdf` : fiche technique de tous les autres tests et contrôles du pipeline (hors Soda) : étapes `test_*`, validations à l'entrée, contraintes et droits de la base, garde-fous d'exécution, alertes Grafana et les 444 tests automatisés. Pour chacun, elle indique ce qui est contrôlé, son effet (bloque, rejette, ignore, signale, protège), pourquoi, et pourquoi il est placé à cet endroit. Générée par `Code/docs/tools/gen_fiche_controles.py`.
- `Diagrammes/` : diagramme de flux de données (`architecture_flux.drawio`) et MCD (`mcd.drawio`, dont l'entité SAISIE_ACTIVITE de la saisie RH), avec leurs exports PNG. Les contrôles qualité Soda Core (badges verts « ✔ Soda ») y sont placés sur les données contrôlées : `test_rh` (PostgreSQL sport_source), `test_silver` (Delta silver), `test_gold_staging` puis `test_gold_publie` (PostgreSQL dwh.gold). La couche gold est d'abord écrite dans `dwh.gold_staging`, contrôlée, puis basculée dans `dwh.gold` en une seule transaction : Metabase n'affiche jamais une table vide ou partielle.
- Saisie manuelle RH des activités et trajets (en attendant Strava) : modèle Excel `Code/data/modeles/saisie_activites_rh.xlsx` (onglets « Saisie » avec listes déroulantes et « Mode d'emploi »), à remplir dans `Code/data/raw/saisie_activites_rh.xlsx`. Le fichier est relu chaque nuit à 4 h : chaque ligne devient une activité du topic `strava.activites` (source `saisie_rh`). Les activités comptent pour les journées bien-être, les trajets pour la prime. Une ligne corrigée met à jour l'activité, une ligne supprimée l'annule, et une ligne invalide bloque la synchronisation avec son numéro de ligne dans l'alerte Grafana. Voir le README, §3.
- `Monitoring_Grafana/` : suivi du pipeline, où chaque étape est suivie de son test.
  - Tableau de bord de monitoring (`grafana_monitoring.png`) : état des étapes et des tests, volumétrie, qualité, historique des coûts.
  - Règles d'alerte (`grafana_alertes.png`, `regles_alertes_grafana.yml`) : test en échec, étape en échec, gold non publié, « Sauvegarde PostgreSQL absente » (critique) et « Synchronisation RH absente » (simple avertissement, non bloquant).
  - Diagnostic d'une exécution en échec (`grafana_diagnostic.png`) : logs et contrôles du test.
  - Captures de la Redpanda Console : topic `strava.activites` (activités et trajets publiés directement, sans base intermédiaire), groupes de consommateurs sans retard.
  - Définitions JSON des deux tableaux de bord.

## Robustesse et reprise après incident
- **Sauvegarde nocturne de PostgreSQL** (`sauvegarde → test_sauvegarde`, après la synchronisation de 4 h) : `pg_dump` des bases `sport_source`, `dwh` et `metabase` dans `Code/backups/` (`BACKUP_DIR`, à copier hors de la machine), relu et vérifié à chaque fois. La restauration a été testée : paramètres, historique RH, historique des KPI et questions Metabase sont retrouvés à l'identique. Procédure : README, « Sauvegarde et restauration ». Sauvegarde immédiate : `docker compose run --rm init --backup`.
- **Salariés retirés du fichier RH** : conservés en base et dans l'historique, mais exclus de la couche gold (ni prime ni jours bien-être).
- **Pseudonymisation (RGPD)** : à partir du référentiel du lakehouse, et donc dans la couche gold et dans Metabase, le salarié n'est identifié que par son **ID salarié** (matricule). Le nom et le prénom restent dans la base source RH et dans le message Slack de félicitations. Une règle Soda bloque toute publication gold qui contiendrait un nom ; les anciennes versions Delta qui en contenaient ont été purgées. Les RH retrouvent la personne à partir de l'ID dans le SIRH.
- Les référentiels RH ne sont publiés pour Spark qu'après `test_rh`. Une panne passagère du calcul d'itinéraire conserve la dernière distance valide. Le tableau de bord Metabase est mis à jour sur place (identifiant stable, questions ajoutées par les RH conservées). Le topic Redpanda écrit sur disque avant d'acquitter (`write.caching=false`).

## Pourquoi Metabase plutôt que Power BI
Power BI Desktop ne fonctionne que sous Windows. Metabase tourne dans un conteneur de la plateforme : il lit la couche `gold` avec un rôle en lecture seule et son tableau de bord est provisionné par API, donc reproductible. La consigne autorise un équivalent à Power BI.

## Résultats clés (12 derniers mois, données simulées)
- Coût annuel total : **207 668 €**, soit 2,56 % de la masse salariale.
- Prime sportive : 122 474 € pour 62 salariés éligibles. Elle est versée au prorata des mois où des trajets sportifs ont été enregistrés sur au moins 50 % des jours ouvrés ; sur simple déclaration, elle aurait été de 172 482 €.
- Journées bien-être : 85 194 € pour 73 salariés éligibles (365 jours, trajets domicile-travail exclus).
- Aucune déclaration de trajet incohérente avec les seuils de la note de cadrage.

## Démonstration live
Depuis le dossier `Code/` : `cp .env.example .env` (à remplir), puis `docker compose up -d --build`. Ensuite, le **mode démo** `docker compose --profile demo up -d demo` publie une activité sportive tout de suite, puis une toutes les 1 à 3 minutes : chacune déclenche un message Slack (en mode dry-run, journalisé et tracé en base, tant que `SLACK_WEBHOOK_URL` n'est pas renseigné), arrive dans la couche silver et relance le calcul gold. On l'arrête avec `docker compose --profile demo stop demo`. Les activités de démonstration comptent dans les indicateurs tant qu'elles ne sont pas annulées : les chiffres ci-dessus et les captures correspondent à la simulation de référence, après annulation des activités injectées en direct. Pour une injection ponctuelle : `docker compose run --rm live --count 3`. Les fichiers Excel RH et la saisie RH des activités sont resynchronisés chaque nuit à 4 h, sans doublon ; `docker compose run --rm init --sync` lance une synchronisation immédiate. Pour passer à la vraie API Strava, il suffit de renseigner `STRAVA_CLIENT_ID` et `STRAVA_CLIENT_SECRET` dans `.env` (voir le README). Après la modification d'un paramètre en base, le recalcul est automatique : chaque traitement est suivi de son test, et une alerte Grafana avec les logs se déclenche en cas d'échec. Les interfaces : Metabase sur http://localhost:3001 et Grafana sur http://localhost:3000.
