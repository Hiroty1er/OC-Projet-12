# Sport Data Solution – POC « Avantages sportifs »

Ce POC mesure la faisabilité et le coût de deux avantages proposés aux salariés :

| Avantage | Règle (paramétrable) |
|---|---|
| **Prime sportive** | 5 % du salaire brut annuel si le salarié déclare venir au bureau par un moyen sportif (marche/running, vélo/trottinette/autres), que la distance domicile → bureau est cohérente (≤ 15 km à pied, ≤ 25 km à vélo) **et** que ses trajets Strava le confirment : un mois est **conforme** si des trajets domicile-travail sont enregistrés sur au moins **50 % des jours ouvrés** (lundi-vendredi hors fériés). Prime = 5 % × salaire × **mois conformes / 12** (12 derniers mois complets). |
| **5 journées bien-être** | Au moins 15 activités physiques **hors trajets domicile-travail** sur les 12 derniers mois. |

Le pipeline couvre toute la chaîne : génération de données type Strava (activités sportives **et** trajets domicile-travail) publiées directement dans Redpanda, streaming, lakehouse Delta, calcul des indicateurs, qualité des données, monitoring, notifications Slack, tableau de bord, et synchronisation nocturne des fichiers RH. Le passage à la vraie API Strava se fait **uniquement par le `.env`**.

![Architecture](docs/export/architecture_flux.png)

---

## 1. Architecture et choix techniques

| Brique | Rôle | Pourquoi ce choix |
|---|---|---|
| **PostgreSQL 16** | Base opérationnelle `sport_source` (RH et leur historique, paramètres, notifications, consentements Strava) et entrepôt `dwh` (gold, monitoring) | SGBD robuste, rôles fins pour sécuriser les données RH |
| **Python** (générateur / collecteur) | Simule l'API Strava (12 mois d'activités et de trajets, injection « live ») ou, en production, interroge la vraie API Strava | Données cohérentes avec les fichiers RH (sport déclaré, moyen de déplacement, distance validée, congés), reproductibles (graine fixe) ; même format d'événement dans les deux modes |
| **Redpanda** (+ Console) | Bus d'événements compatible Kafka : topic `strava.activites`, **rétention illimitée** | Les activités y sont publiées **directement** (comme le ferait un connecteur Strava), sans base SQL intermédiaire ni CDC : le topic est le journal de référence, rejouable vers le lakehouse. Un seul binaire, sans ZooKeeper |
| **Python** (slack-notifier) | Consomme le topic et publie un message Slack par activité sportive (pas pour les trajets) | Commit d'offset après traitement + contrainte d'unicité : un seul message par activité |
| **Spark 3.5 + Delta Lake** | Streaming bronze → silver (MERGE), batch gold | Delta apporte ACID, MERGE (mises à jour et suppressions) et *time travel* (historique des versions) |
| **MinIO** (`pgsty/minio`) | Stockage objet S3 : référentiels et lakehouse | API S3 standard, transposable vers AWS S3 ou Azure. MinIO ne publiant plus d'images Docker officielles, on utilise le fork communautaire `pgsty/minio`. |
| **Soda Core** | Tests de qualité déclaratifs (SodaCL) sur PostgreSQL (RH, gold) et sur la couche silver Delta (DataFrame Spark) | Règles lisibles en YAML et versionnées ; résultats historisés pour le monitoring |
| **Grafana** | Monitoring : état et durée des jobs, volumétrie, qualité, alertes | Lit directement le schéma `monitoring` ; alerting intégré |
| **Metabase** | Restitution des KPI (équivalent de Power BI, compatible Linux) | Tableau de bord provisionné par API : reproductible, démo live |
| **BAN + OSRM** | Distance domicile → bureau selon le mode (piéton, vélo) | Gratuit, sans clé ; `GoogleMapsProvider` disponible (même interface) avec `DISTANCE_PROVIDER=google` |

### Flux de données
1. `sportdata-init` (conteneur unique d'initialisation **et** de synchronisation) applique les migrations SQL, charge et nettoie les fichiers RH et Sport, calcule les distances des trajets déclarés sportifs, publie les référentiels **entreprise** et **sportif** (Parquet) sur MinIO, crée le topic `strava.activites`, y publie 12 mois d'activités simulées (sport et trajets domicile-travail), puis provisionne le tableau de bord Metabase. Il reste ensuite actif et **resynchronise chaque nuit à 4 h** les fichiers Excel RH / Sport (§3).
2. Les activités Strava (simulation, injection « live » ou collecteur de l'API réelle) sont publiées directement dans le topic `strava.activites` de Redpanda, au même format (`sportdata/strava/events.py`, identifiant déterministe : un rejeu ne crée pas de doublon).
3. `slack-notifier` lit le topic et publie le message (*« Bravo Juliette Mendes ! Tu viens de courir 10,8 km en 46 min ! Quelle énergie ! 🔥🏅 »*). L'historique et les trajets domicile-travail ne déclenchent pas de message.
4. `spark` (streaming) écrit les événements bruts en **bronze**, puis fusionne l'état courant de chaque activité en **silver** (MERGE sur l'identifiant).
5. L'orchestrateur du conteneur `spark` surveille les sources toutes les 30 s (paramètres en vigueur, version Delta de silver, dernier chargement RH). Dès qu'une source change, il recalcule **intégralement** la couche **gold**, la **contrôle**, puis la publie dans Delta (MinIO) et dans `dwh.gold` (PostgreSQL).
6. Chaque traitement est suivi de son **test** (Soda ou contrôle métier), et le cycle s'arrête au premier échec. Chaque étape, son état et ses logs sont écrits dans `dwh.monitoring`, et Grafana alerte en cas d'échec (voir §4 et §5).
7. Metabase présente les KPI, et Grafana surveille le pipeline.

Le modèle de données (MCD) est dans [docs/mcd.drawio](docs/mcd.drawio) ([PNG](docs/export/mcd.png)), et l'analyse du besoin dans [docs/analyse_besoin.md](docs/analyse_besoin.md).

---

## 2. Démarrage

### Prérequis
- Docker ≥ 24 avec Docker Compose v2, et `openssl` (pour générer les mots de passe)
- environ 8 Go de RAM libre et 7 Go d'espace disque pour les images
- accès Internet au premier lancement (images, API BAN/OSRM pour les distances)

### Lancement
Tout se pilote avec **docker compose**, sans Makefile.
```bash
cd Code
cp "<dossier>/Données+RH.xlsx"       data/raw/donnees_rh.xlsx        # données sensibles : non versionnées
cp "<dossier>/Données+Sportive.xlsx" data/raw/donnees_sportives.xlsx
cp .env.example .env && chmod 600 .env   # puis remplir .env en suivant les commentaires
docker compose up -d --build             # construit (tests compris) et démarre tout (~5 min au 1er lancement)
docker compose ps                        # état des conteneurs (sportdata-init : « Up (healthy) »)
```
Le fichier [.env.example](.env.example) décrit chaque variable : son rôle, le service qui l'utilise et le format attendu. Les mots de passe sont à générer avec `openssl rand -hex 16`.

Au démarrage, un **seul conteneur**, `sportdata-init`, réalise toute l'initialisation : il applique les migrations SQL (idempotentes), puis déroule le cycle « étape → test » (voir §4), provisionnement de Metabase compris. En cas de succès il devient **healthy** et Spark, le notifier et le collecteur Strava démarrent ; si une étape ou un test échoue, il reste « unhealthy » (ces services ne démarrent pas) et retente l'initialisation la nuit suivante. Le détail est disponible dans `docker compose logs init` et dans Grafana. L'initialisation est idempotente : `docker compose run --rm init --once` la rejoue sans perte de données. Metabase est démarré avec l'init et attendu jusqu'à 15 min (`METABASE_WAIT_SECONDS`) ; une erreur définitive, comme un mot de passe refusé, arrête l'init immédiatement. Le mot de passe administrateur PostgreSQL ne sert qu'aux migrations : il est retiré de l'environnement avant les autres étapes. Au redémarrage de la machine, Docker relance tous les conteneurs en même temps, sans respecter `depends_on` : les connexions PostgreSQL sont donc réessayées pendant 1 min (30 × 2 s) tant que la base démarre (« the database system is starting up »), au lieu d'interrompre l'initialisation jusqu'à la nuit suivante.

| Interface | URL | Identifiants |
|---|---|---|
| Metabase (KPI) | http://localhost:3001 | `METABASE_ADMIN_EMAIL` / `METABASE_ADMIN_PASSWORD` (.env) |
| Grafana (monitoring, alertes, diagnostic) | http://localhost:3000 | `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` |
| Redpanda Console | http://localhost:8080 | – |
| MinIO Console | http://localhost:9001 | `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` |
| Adminer (administration PostgreSQL) | http://localhost:8082 | Système *PostgreSQL*, serveur `postgres`, `POSTGRES_USER` / `POSTGRES_PASSWORD`, base `sport_source` ou `dwh` |
| Spark UI (streaming / cycle gold) | http://localhost:4040 / http://localhost:4041 | – |

Toutes les interfaces sont liées à `127.0.0.1` uniquement.

### Commandes utiles
| Commande | Effet |
|---|---|
| `docker compose run --rm live --count 5` | injecte 5 activités « live » : messages Slack en quelques secondes, puis recalcul gold automatique |
| `docker compose run --rm quality-check [rh gold]` | lance les contrôles qualité Soda PostgreSQL à la demande (ils sont aussi exécutés dans le pipeline ; les activités de la couche silver sont contrôlées par Spark) |
| `docker compose run --rm test-e2e` | lance le test de bout en bout (plateforme démarrée) |
| `docker compose run --rm init --sync` | synchronise immédiatement les fichiers RH / Sport (comme la tâche de 4 h) |
| `docker compose run --rm init --once` | rejoue toute l'initialisation (migrations, données, topic Strava, tableau de bord Metabase), sans perte de données |
| `docker compose run --rm strava-enroll <id_salarie>` | mode API Strava : enregistre le consentement d'un salarié (voir « Strava » ci-dessous) |
| `docker compose run --rm sample` | exporte un extrait des données à chaque étape du pipeline dans `../data_sample/` (panel de 9 salariés) |
| `docker compose run --rm capture` | produit les captures PNG/PDF des tableaux de bord dans `docs/captures/` (code de sortie 1 si une capture échoue : les fichiers correspondants ne sont alors pas mis à jour) |
| `docker compose logs -f spark slack-notifier` | suit les cycles gold et les notifications |
| `docker compose down` / `docker compose down -v` | arrête la plateforme / l'arrête et supprime les volumes (données) |

Les services outils (`live`, `quality-check`, `test-e2e`, `sample`, `capture`, `strava-enroll`) appartiennent au profil `tools` : `docker compose up` ne les démarre pas.

### Modifier un script
Le code est **copié dans les images** : aucun code n'est monté en volume. Après une modification :
```bash
docker compose build spark        # ou init, grafana, postgres, sample, capture…
docker compose up -d              # recrée les conteneurs dont l'image a changé
```
Les tests unitaires (image `app`) et les tests Spark (image `spark`) s'exécutent **pendant le build**. Une régression bloque donc la construction de l'image.

### Slack
Sans `SLACK_WEBHOOK_URL`, le notifier tourne en mode **dry-run** : les messages sont écrits dans les logs (`docker compose logs -f slack-notifier`) et tracés dans `sport.notification_slack`. Pour publier réellement, créez un *Incoming Webhook* Slack, renseignez son URL dans `.env`, puis lancez `docker compose up -d slack-notifier`.

### Strava (mise en production)
Même principe que Slack : **seul le `.env` change**. Sans `STRAVA_CLIENT_ID`, la plateforme tourne sur la simulation. Pour brancher la vraie API :
1. créer une application sur https://www.strava.com/settings/api et renseigner `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` et `STRAVA_REDIRECT_URI` dans `.env`, puis `docker compose up -d` ;
2. Strava n'a pas de clé globale : chaque salarié donne **une fois** son consentement (obligation RGPD) :
   ```bash
   docker compose run --rm strava-enroll 12497                 # affiche l'URL à ouvrir par le salarié
   docker compose run --rm strava-enroll 12497 --code <code>   # code renvoyé sur STRAVA_REDIRECT_URI
   docker compose run --rm strava-enroll 12497 --revoke        # retrait du consentement
   ```
Le service `strava-collector` interroge alors l'API toutes les 15 min (`STRAVA_POLL_SECONDS`, quotas respectés) et publie dans `strava.activites` le même format d'événement : Spark, Slack, la couche gold et Metabase sont inchangés. Seuls le type, les dates, la distance et l'indicateur `commute` sont conservés (ni trace GPS, ni titre) ; une saisie **manuelle** n'est jamais comptée comme trajet. Les jetons sont stockés dans `sport.strava_consentement` et ne sont jamais journalisés.

---

## 3. Paramètres et recalcul de l'historique

Les paramètres sont stockés et versionnés dans `param.parametre` (clé, **date d'effet**, valeur). La vue `param.parametre_courant` donne les valeurs en vigueur.

| Clé | Défaut | Description |
|---|---|---|
| `taux_prime` | 0.05 | part du salaire brut versée en prime |
| `nb_jours_bien_etre` | 5 | jours accordés |
| `min_activites_bien_etre` | 15 | activités minimales sur 12 mois |
| `max_km_marche` / `max_km_velo` | 15 / 25 | seuils de cohérence du trajet |
| `jours_ouvres_annuels` | 218 | coût d'une journée = salaire / 218 |
| `exclure_anomalies_prime` | true | exclure de la prime les déclarations incohérentes |
| `taux_min_jours_trajet` | 0.5 | part minimale des jours ouvrés du mois avec un trajet sportif enregistré (mois conforme) |

**Modifier un paramètre : le recalcul est automatique.**
```sql
-- docker compose exec postgres psql -U <POSTGRES_USER> sport_source   (ou tout client SQL sur localhost:5432)
INSERT INTO param.parametre VALUES ('taux_prime', current_date, '0.07', 'Nouvelle politique');
```
En moins d'une minute, l'orchestrateur Spark détecte la nouvelle version des paramètres et relance le cycle gold : **tout l'historique des indicateurs est recalculé**, contrôlé puis publié. Aucune commande n'est nécessaire. Chaque publication ajoute une ligne dans `gold.kpi_historique`, avec l'empreinte des paramètres (`params_version`). Les versions précédentes des tables Delta restent consultables (*time travel*).

Une modification des données sources est propagée de la même façon : une activité corrigée ou supprimée (événement `u` / `d` dans le topic) est fusionnée en silver, et un fichier RH mis à jour est pris en compte par la synchronisation de la nuit (ou `docker compose run --rm init --sync`). Sans aucun changement, la couche gold est quand même recalculée toutes les heures (`GOLD_INTERVAL_SECONDS`), car la fenêtre de 12 mois glisse.

### Synchronisation nocturne des fichiers RH / Sport
Le service RH modifie directement `data/raw/donnees_rh.xlsx` et `data/raw/donnees_sportives.xlsx` selon les déclarations des salariés. Chaque nuit à **4 h** (`SYNC_TIME`), `sportdata-init` relit ces fichiers (`rh_loader → test_rh → test_referentiels`) **en ajout seul et sans doublon** :
- un salarié modifié prend sa nouvelle valeur dans `rh.salarie` **et** une nouvelle version est ajoutée à `rh.salarie_historique` — seulement si son contenu a changé (empreinte SHA-256) ; le rôle applicatif n'a d'ailleurs pas le droit de modifier ni de supprimer une version ;
- **rien n'est supprimé** : un salarié retiré du fichier RH par erreur reste en base (`present_dans_fichier = false`, avertissement Soda) ; un salarié absent du fichier Sport garde son sport (seule une cellule vide signifie « aucun sport ») ;
- un contrôle de trajet n'est ajouté que si son résultat change (nouvelle adresse, nouveau seuil…) : une nuit sans modification n'écrit rien ;
- un verrou PostgreSQL empêche deux synchronisations simultanées ; un fichier invalide (identifiant dupliqué, sport inconnu) fait échouer l'étape **sans rien écrire** : la base garde son dernier état valide, le reste de la plateforme continue, et l'alerte « Étape de traitement en échec » donne le détail.

Le recalcul de la couche gold suit automatiquement.

---

## 4. Qualité des données et tests

### Tests intégrés au traitement (étape → test)
Comme dans un flow Kestra, chaque traitement est suivi d'une étape de test qui le valide. Le cycle **s'arrête au premier échec** : un résultat non conforme n'est jamais publié (principe *write-audit-publish*).

| Cycle | Étape de traitement | Test qui la valide |
|---|---|---|
| Initialisation (`sportdata-init`) | migrations SQL (compte administrateur, avant le cycle) | `test_migrations` (tables, colonnes et fonctions attendues présentes) |
| | `rh_loader` : RH + trajets + référentiels MinIO | `test_rh` (Soda `rh.yml`), `test_referentiels` (Parquet complets, sans doublon ni donnée personnelle) |
| | `strava_topic` : topic `strava.activites` | `test_strava_topic` (topic présent, rétention illimitée) |
| | `generator_history` : 12 mois d'activités et de trajets publiés dans Redpanda | `test_activites` (messages présents, contrat des événements respecté) |
| | `metabase_provision` : compte, source `bi_reader`, questions, tableau de bord | `test_metabase` (toutes les cartes présentes, source `dwh`/`gold` en lecture seule) |
| Synchronisation (`sportdata-init`, chaque nuit à 4 h) | `rh_loader` : fichiers RH / Sport en ajout seul | `test_rh`, `test_referentiels` |
| Gold (`spark`, à chaque changement) | streaming bronze → silver | `test_silver` (réconciliation avec le journal bronze, pas de doublon, puis Soda `sport.yml` sur silver) |
| | `spark_gold_avantages` : calcul en mémoire (dont `trajet_mensuel`) | `test_gold_calcul` (1 ligne de KPI, 1 ligne par salarié, coûts ≥ 0, prime ≤ 50 % du salaire et ≤ taux × salaire, mois conformes entre 0 et 12, cohérence des totaux) |
| | `gold_publication` : Delta + `dwh.gold` | `test_gold_publie` (Soda `gold.yml`) |

Un test en échec déclenche une **alerte Grafana**, qui renvoie vers ses logs (voir §5).

### Tests automatisés du code (approche TDD)
Les tests ont été écrits **avant** le code, puis le code a été écrit pour les faire passer. Ils s'exécutent **pendant la construction des images** (`docker compose build`).

| Suite | Où | Contenu |
|---|---|---|
| Unitaires (324) | build de l'image `app` | nettoyage RH, synchronisation append-only (empreintes, lignes absentes, contrôles de trajet sans doublon), paramètres, calendrier des jours ouvrés, distances, fournisseurs géo (HTTP simulé), générateur (sport et trajets), contrat des événements Strava, API Strava (HTTP simulé), Slack, avantages (prorata), monitoring, orchestration étape → test, démon de synchronisation (4 h, changement d'heure), runner Soda, init, configuration Grafana/compose/migrations, outils d'export et de capture |
| Spark (29) | build de l'image `spark` | décodage des événements Strava, MERGE silver, règle des 50 % (borne exacte, samedis exclus), prorata de la prime, bien-être hors trajets, calcul et contrôles gold, Soda sur la couche silver, détection des changements, ordre du cycle, compatibilité du code partagé (Python 3.8) |
| Bout en bout (9) | `docker compose run --rm test-e2e` | init conforme, historique dans Redpanda, activité live → Slack, trajet non publié, règle des 50 % et prorata en gold, synchronisation RH rejouée sans nouvelle ligne, recalcul automatique après un changement de paramètre, test en échec → publication bloquée + logs + alerte Grafana |

### Contrôles Soda ([quality/checks](quality/checks))
- **Activités** (couche silver, exécuté par Spark) : volumétrie minimale, distances ≥ 0, `date_fin > date_debut`, aucune date future, durée < 12 h, vitesse < 60 km/h, type connu et distance vide ⇔ sport sans distance, salarié existant, unicité, trajet avec distance, au plus 2 trajets par jour (avertissement), fraîcheur (> 1 jour, avertissement). La fraîcheur ([sport_fraicheur.yml](quality/checks/sport_fraicheur.yml)) n'est contrôlée qu'en mode API Strava (`STRAVA_CLIENT_ID` renseigné) : en simulation, l'historique est figé et ce contrôle serait en avertissement permanent.
- **RH** : unicité, salaire > 0, embauche après 16 ans, adresses renseignées, une version d'historique par salarié, aucune version identique consécutive, salariés absents du dernier fichier (avertissement), déclarations de trajet incohérentes (avertissement), géocodage douteux (avertissement), contrôles de trajet identiques antérieurs à la synchronisation sans doublon (avertissement).
- **Gold** : une ligne de KPI, coûts positifs, prime < 50 % du salaire, cohérence des jours bien-être.

Les contraintes de la base (CHECK, clés étrangères) et le contrat des événements (`validate_event`, vérifié avant chaque envoi dans Redpanda) sont une première ligne de défense. Soda contrôle en plus les règles métier, et continuera de le faire quand les données viendront de la vraie API Strava.

---

## 5. Monitoring et alertes

- `dwh.monitoring.pipeline_run` : une ligne par étape (job, cycle `id_cycle`, statut, durée, lignes lues/écrites, détails JSON, erreur).
- `dwh.monitoring.run_log` : les **logs de chaque étape**, avec la trace complète de l'exception en cas d'échec. Les logs des étapes réussies sont purgés après 30 jours ; ceux des échecs sont conservés.
- `dwh.monitoring.dq_result` : le résultat de chaque contrôle Soda, relié au test qui l'a exécuté (`id_run`).
- `dwh.monitoring.table_volume` : la volumétrie par couche (bronze, silver, gold) à chaque publication.
- **Grafana**, dossier « Sport Data Solution » :
  - *Monitoring du pipeline* : état de chaque étape, dernier cycle (étapes et tests), derniers tests en échec, volumétrie, durées, résultats qualité, historique des coûts ;
  - *Diagnostic d'une exécution* : pour une exécution en échec, ses logs, les contrôles en échec avec leur valeur, et les étapes du même cycle.
- **Alertes Grafana** :
  - « Test du pipeline en échec » : une alerte par test, qui donne le message d'erreur et le lien vers le diagnostic ;
  - « Étape de traitement en échec » : même principe pour les étapes de traitement ;
  - « Couche gold non publiée depuis 2 heures » ;
  - « Synchronisation RH absente » : **simple avertissement, non bloquant** (`severity: warning`) si la tâche de 4 h n'a pas tourné depuis 26 h (conteneur `sportdata-init` arrêté, par exemple). Une nuit sans modification des fichiers est normale et n'alerte pas.

  Une alerte repasse à « Normal » dès que la dernière exécution du test réussit. Seules les exécutions des dernières 24 h sont prises en compte : l'échec d'un job qui ne tourne plus (un `live` ponctuel, un job renommé) n'alerte donc pas indéfiniment. Pour recevoir les alertes, ajoutez un point de contact (Slack, e-mail) dans Grafana.
- Le tableau *Monitoring du pipeline* affiche aussi la dernière synchronisation RH (en heures) et le dernier événement Strava traité.
- **Redpanda Console** : messages du topic `strava.activites` et retard des groupes de consommateurs (`slack-notifier`, Spark).

## 6. Sécurité (données RH sensibles)

- **Aucun secret dans le code** : `.env` (non versionné, `chmod 600`) est généré avec des mots de passe aléatoires.
- **Moindre privilège dans PostgreSQL** : un rôle par usage (`app_writer` – sans droit de modification ni de suppression sur l'historique RH –, `spark_etl` limité aux paramètres et à `gold`/`monitoring`, `bi_reader` en lecture seule sur `gold`, `grafana_reader` sur `monitoring`). Les droits par défaut de `PUBLIC` sont révoqués, et l'authentification se fait en SCRAM-SHA-256. Plus de réplication logique : le rôle `debezium` d'une installation antérieure est désactivé par la migration 002.
- **Strava** : consentement explicite et révocable de chaque salarié ; seules les données nécessaires sont gardées (type, dates, distance, indicateur de trajet) ; jetons OAuth jamais journalisés ni exportés.
- **Minimisation des données** : les référentiels du lakehouse et la couche gold ne contiennent ni adresse ni date de naissance. Les données brutes RH restent dans `sport_source`.
- **Exposition réseau** : les ports ne sont publiés que sur `127.0.0.1`, et les services communiquent sur le réseau Docker interne.
- **Dépôt** : les fichiers RH ne sont pas versionnés (`.gitignore`).
- **Conteneurs** : les images applicatives tournent avec un utilisateur non root ; les images tierces sont figées (version ou digest, jamais `latest`).
- **Metabase** : sessions signées avec `MB_SESSION_SECRET_KEY` (à renseigner dans `.env`, sinon une session administrateur pourrait être forgée par qui lit la base applicative) ; fonctions d'IA (Metabot) désactivées, aucun fournisseur LLM n'étant configuré.
- **À prévoir en production** : TLS sur PostgreSQL, Kafka et S3 ; un gestionnaire de secrets (Vault) ; des comptes MinIO dédiés par service (le POC utilise le compte root) ; la pseudonymisation des noms dans le BI ; une politique de rétention RGPD.

---

## 7. Résultats du POC (données simulées, 12 derniers mois)

| Indicateur | Valeur |
|---|---|
| Événements Strava publiés | 25 958 : 4 864 activités sportives (12 mois glissants) + 21 094 trajets domicile-travail |
| Salariés déclarant un moyen sportif | 68 / 161 (aucune déclaration de distance incohérente) |
| Mois conformes (≥ 50 % des jours ouvrés avec trajet) | de 48 à 57 salariés sur 68 selon le mois, 29 en juillet-août (congés) |
| Salariés éligibles à la prime | 62 / 161 (6 sans aucun mois conforme) |
| Coût de la prime (prorata des mois conformes) | ≈ 122 k€ (≈ 172 k€ sur simple déclaration) |
| Salariés éligibles aux jours bien-être | 73 / 161 → 365 jours |
| Coût des jours bien-être | ≈ 85 k€ |
| **Coût total** | **≈ 208 k€, soit 2,6 % de la masse salariale** |

Les valeurs exactes dépendent de la date de référence (fenêtre glissante de 12 mois) ; elles sont visibles dans Metabase.

---

## 8. Livrables et captures
- `docker compose run --rm capture` produit les captures PNG/PDF des tableaux de bord (Metabase, Grafana, Redpanda Console) dans `docs/captures/`, avec un navigateur headless (Playwright).
- Le support de présentation est généré par `docs/presentation/build_presentation.js` (pptxgenjs).
- Les livrables finaux sont rassemblés dans le dossier `../Livrable/`.

## 9. Structure du dépôt
```
Code/
├── docker-compose.yml        # 1 conteneur par brique + services outils (profil « tools »)
├── .env.example              # modèle de configuration commenté (sans secret)
├── docker/                   # 1 dossier par image : Dockerfile + scripts copiés dans l'image
│   ├── app/  spark/          # images du pipeline (tests exécutés au build)
│   ├── postgres/             # init SQL + migrations idempotentes (appliquées par sportdata-init)
│   ├── grafana/              # source, alertes, tableaux de bord (monitoring + diagnostic)
│   └── sample/  capture/     # outils : extraits de données, captures des tableaux de bord
├── src/sportdata/            # code Python (pipeline étape → test, rh, geo, generator, strava, slack, quality, monitoring, bi)
├── spark_jobs/               # pipeline.py (orchestrateur), stream_bronze.py, gold_avantages.py
├── quality/checks/           # règles Soda (YAML)
├── tests/                    # unit / spark / integration
└── docs/                     # analyse du besoin, diagrammes, exports, captures
```

## 10. Limites et évolutions
- **Strava** : le collecteur interroge l'API périodiquement ; en production, les *webhooks* Strava (push) réduiraient la latence et la consommation de quota.
- **Trajets** : les congés ne sont pas déduits des jours ouvrés (dates inconnues des fichiers RH) : le seuil de 50 % et le prorata mensuel absorbent une absence ponctuelle ; une intégration du SIRH (absences) affinerait la règle. Un salarié sans Strava ne peut pas prouver ses trajets : un régime déclaratif de repli serait à arbitrer.
- **Simulation figée** : l'historique simulé couvre les 12 mois précédant l'initialisation ; seules les activités « live » s'y ajoutent ensuite. Fixer `SIMULATION_REFERENCE_DATE` garde des indicateurs stables pour une démonstration.
- **Orchestration** : l'orchestrateur Python « étape → test » (sans JVM supplémentaire) suffit pour le POC. On pourra passer à Kestra ou Dagster si les flux se multiplient : les étapes et les tests sont déjà découpés de la même façon.
- **Passage à l'échelle** : cluster Spark ou Databricks, Redpanda en 3 nœuds, stockage S3 managé.
- **Redpanda en mode développement** (`--mode=dev-container`, fsync désactivé) : économe en ressources pour le POC, mais un arrêt brutal de la machine peut perdre les derniers messages. En production : mode `production`, volume XFS, Admin API authentifiée.
- **Notification des alertes** : les alertes Grafana sont visibles dans Grafana, mais aucun canal d'envoi n'est encore configuré (pas de SMTP, Slack en dry-run) : brancher le webhook Slack sur un point de contact Grafana en même temps que `SLACK_WEBHOOK_URL`.
