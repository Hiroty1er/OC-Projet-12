# Générateur de Livrable/Manuel_utilisation_pipeline.pdf (manuel d'exploitation du pipeline).
# Prérequis : reportlab (pip install reportlab==4.2.5) et les polices DejaVu (paquet fonts-dejavu).
# Usage : python docs/tools/gen_manuel.py ../Livrable/Manuel_utilisation_pipeline.pdf
# Le contenu reprend docker-compose.yml, .env.example, README.md et le code : à mettre à jour avec eux.
"""Génère Livrable/Manuel_utilisation_pipeline.pdf : déploiement, maintenance, paramétrage, PRA."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.platypus import CondPageBreak, KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle  # noqa: E402

from fiche_pdf import (FAIL_BG, FAIL_FG, HEAD_BG, INFO_BG, INFO_FG, RULE, SODA_BG, SODA_FG, WARN_BG, WARN_FG,  # noqa: E402
                       ZEBRA, W, P, build_with_toc, bullets, code, code_block, note_box, st, table_of_contents)

OUT = sys.argv[1]

H2 = ParagraphStyle("h2_toc", parent=st["h2"], keepWithNext=1, spaceBefore=8)
H3 = ParagraphStyle("h3", parent=st["body"], fontName="DVB", textColor=colors.HexColor("#17394D"), spaceBefore=4,
                    spaceAfter=1, keepWithNext=1)
BUL = ParagraphStyle("bul_m", parent=st["bullet"], allowWidows=0, allowOrphans=0)
STEP = ParagraphStyle("step", parent=st["body"], leftIndent=14, bulletIndent=0, spaceAfter=2.5, allowWidows=0,
                      allowOrphans=0)


def h1(t):
    return [CondPageBreak(70 * mm), P(t, "h1")]


def h2(t):
    return Paragraph(t, H2)


def h3(t):
    return Paragraph(t, H3)


def li(items):
    return bullets(items, BUL)


def steps(items):
    """Liste numérotée ; un élément peut être un texte ou (texte, bloc de commandes)."""
    out = []
    for i, item in enumerate(items, start=1):
        if isinstance(item, tuple):
            text, cmd = item
            out.append(KeepTogether([Paragraph(text, STEP, bulletText=f"{i}."), Spacer(1, 1 * mm), code_block(cmd),
                                     Spacer(1, 1.5 * mm)]))
        else:
            out.append(Paragraph(item, STEP, bulletText=f"{i}."))
    return out


def grid(header, rows, widths, zebra=True):
    """Tableau simple : en-tête foncé, cellules en paragraphes, première colonne en gras."""
    data = [[P(h, "head") for h in header]]
    for r in rows:
        data.append([P(r[0], "cellb")] + [P(c, "cell") for c in r[1:]])
    t = Table(data, colWidths=[*widths, W - sum(widths)], repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), HEAD_BG), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE), ("TOPPADDING", (0, 0), (-1, -1), 3.2),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2), ("LEFTPADDING", (0, 0), (-1, -1), 4),
             ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if zebra:
        style += [("BACKGROUND", (0, i), (-1, i), ZEBRA) for i in range(2, len(rows) + 1, 2)]
    t.setStyle(TableStyle(style))
    return t


def warn(text):
    return note_box([P(text, "note")], bg=FAIL_BG, border=FAIL_FG)


def tip(text):
    return note_box([P(text, "note")], bg=INFO_BG, border=INFO_FG)


def ok(text):
    return note_box([P(text, "note")], bg=SODA_BG, border=SODA_FG)


S = Spacer(1, 2 * mm)

# =====================================================================================================
story = [
    P("Manuel d'utilisation du pipeline", "title"),
    P("POC « Avantages sportifs » · Sport Data Solution · version du 30 novembre 2026", "sub"),
    Spacer(1, 4 * mm),
    P("Ce manuel s'adresse aux <b>techniciens d'exploitation</b>. Il décrit le déploiement de la plateforme, son "
      "arrêt pour maintenance, l'emplacement des fichiers de paramétrage et les options disponibles, puis le "
      "<b>Plan de Reprise d'Activité</b> (PRA) à partir des sauvegardes externes. Toutes les commandes se lancent "
      f"depuis le dossier {code('Code/')} du dépôt. La plateforme se pilote entièrement avec "
      f"{code('docker compose')} : il n'y a ni Makefile ni script d'installation."),
    Spacer(1, 3 * mm),
    P("Sommaire", "h2"),
    table_of_contents(),
    PageBreak(),
]

# ----------------------------------------------------------------------------------------- 1. présentation
story += [
    *h1("1. Présentation de la plateforme"),
    P("Le pipeline calcule les avantages sportifs des salariés (prime de mobilité, journées bien-être) à partir des "
      "fichiers RH et des activités sportives (simulation, saisie RH ou API Strava), et les restitue aux RH dans "
      "Metabase. Chaque brique tourne dans son propre conteneur Docker, et toutes les interfaces ne sont accessibles "
      "que depuis la machine elle-même (127.0.0.1)."),
    S,
    tip("<b>Documents associés</b> (dossier <i>Livrable</i>) : Fiche technique – Contrôles qualité Soda ; Fiche "
        "technique – Tests et contrôles du pipeline ; diagramme de flux (Diagrammes/architecture_flux.png). "
        f"Référence complète : {code('Code/README.md')}."),
    h2("1.1 Services"),
    grid(("Service", "Rôle", "Interface (127.0.0.1)"), [
        ("postgres", "bases sport_source (RH, paramètres), dwh (gold, monitoring) et metabase", "port 5432"),
        ("redpanda", "journal des activités (topic strava.activites, rétention illimitée)", "port 19092"),
        ("minio", "stockage objet : lakehouse Delta et référentiels Parquet", "API 9000, console 9001"),
        ("init (sportdata-init)", "initialisation complète, puis synchronisation et sauvegarde chaque nuit", "–"),
        ("spark", "streaming des activités (bronze, silver) et calcul de la couche gold", "Spark UI 4040 / 4041"),
        ("slack-notifier", "message Slack pour chaque nouvelle activité sportive", "–"),
        ("strava-collector", "collecte de l'API Strava (actif seulement si STRAVA_CLIENT_ID est renseigné)", "–"),
        ("metabase", "tableau de bord des RH (lecture seule sur la couche gold)", "http://localhost:3001"),
        ("grafana", "monitoring, alertes, diagnostic des exécutions", "http://localhost:3000"),
        ("redpanda-console", "consultation du topic et du retard des consommateurs", "http://localhost:8080"),
        ("adminer", "administration de PostgreSQL", "http://localhost:8082"),
    ], (36 * mm, 92 * mm)),
    S,
    P(f"Services à la demande : profil {code('tools')} ({code('live')}, {code('quality-check')}, {code('test-e2e')}, "
      f"{code('sample')}, {code('capture')}, {code('strava-enroll')}) et profil {code('demo')}. "
      f"{code('docker compose up')} ne les démarre pas."),
    h2("1.2 Données persistantes"),
    grid(("Emplacement", "Contenu", "Sauvegarde"), [
        ("volume pgdata", "les 3 bases PostgreSQL", "dump chaque nuit dans BACKUP_DIR"),
        ("volume redpanda", "topic des activités", "non : reconstruit (voir PRA)"),
        ("volume minio", "lakehouse Delta (bronze, silver, gold) et référentiels", "non : recalculé depuis le topic"),
        ("volume grafana", "état interne de Grafana", "non : configuration provisionnée depuis le dépôt"),
        (code("Code/data/raw/"), "fichiers Excel RH, Sport et saisie RH (sources)", "copiés chaque nuit dans BACKUP_DIR"),
        (code("Code/backups/"), "sauvegardes nocturnes (BACKUP_DIR)", "à copier hors de la machine"),
        (code("Code/.env"), "configuration et secrets", "coffre séparé (jamais avec les sauvegardes)"),
    ], (36 * mm, 80 * mm)),
]

# ----------------------------------------------------------------------------------------- 2. déploiement
story += [
    *h1("2. Procédure de déploiement"),
    h2("2.1 Prérequis"),
    *li(["Linux (ou macOS / Windows avec WSL2), Docker ≥ 24 avec Docker Compose v2, et <b>openssl</b> ;",
         "environ 8 Go de RAM libre et 10 Go d'espace disque (images, volumes, sauvegardes) ;",
         "un accès Internet au premier lancement (images Docker, API de géocodage BAN et d'itinéraire OSRM) ;",
         "les fichiers Excel RH et Sport fournis par le service RH."]),
    h2("2.2 Préparation"),
    *steps([
        ("Récupérer le code et se placer dans le dossier Code.",
         "git clone <url-du-dépôt> sportdata && cd sportdata/Code     # ou décompresser l'archive du projet"),
        ("Déposer les fichiers sources (données sensibles, jamais versionnées) sous ces noms exacts.",
         'cp "<dossier>/Données+RH.xlsx"       data/raw/donnees_rh.xlsx\n'
         'cp "<dossier>/Données+Sportive.xlsx" data/raw/donnees_sportives.xlsx\n'
         "cp data/modeles/saisie_activites_rh.xlsx data/raw/      # facultatif : saisie RH des activités"),
        ("Créer le fichier de configuration et le protéger.",
         "cp .env.example .env && chmod 600 .env"),
        ("Renseigner le .env en suivant ses commentaires (chapitre 4). Générer chaque mot de passe ainsi, avec un "
         "mot de passe différent par variable :",
         "openssl rand -hex 16                 # mots de passe *_PASSWORD (lettres et chiffres uniquement)\n"
         "openssl rand -base64 32              # MB_SESSION_SECRET_KEY\n"
         "id -u ; id -g                        # HOST_UID / HOST_GID"),
    ]),
    tip("Le mot de passe Metabase doit contenir une majuscule, une minuscule et un chiffre : par exemple la sortie de "
        f"{code('openssl rand -hex 16')} suivie de « Aa1 »."),
    h2("2.3 Construction et premier démarrage"),
    *steps([
        ("Construire les images et démarrer la plateforme. Les tests automatisés s'exécutent pendant la "
         "construction : une régression bloque le déploiement. Comptez environ 5 à 10 minutes la première fois.",
         "docker compose up -d --build"),
        (f"Suivre l'initialisation. {code('sportdata-init')} applique les migrations, charge les données RH, "
         "publie l'historique des activités et provisionne Metabase. Spark et le notifier ne démarrent qu'après sa "
         "réussite.",
         "docker compose logs -f init        # attendre « initialisation terminée » (Ctrl+C pour quitter)\n"
         "docker compose ps                  # sportdata-init : Up (healthy)"),
        ("Lancer une première sauvegarde vérifiée.", "docker compose run --rm init --backup"),
    ]),
    h2("2.4 Vérifications après déploiement"),
    *li([f"{code('docker compose ps')} : tous les services sont « Up », {code('sportdata-init')} est « healthy » ;",
         "Grafana (localhost:3000), tableau « Monitoring du pipeline » : le dernier cycle (test_silver → … → "
         "test_gold_publie) est entièrement en succès ;",
         "Grafana, Alerting → Alert rules : les 5 règles sont à l'état « Normal » ;",
         "Metabase (localhost:3001), tableau « Avantages sportifs » : les indicateurs sont affichés ;",
         f"le dossier {code('backups/')} contient une sauvegarde AAAAMMJJ-HHMM, avec ses dumps et son dossier fichiers_rh."]),
    h2("2.5 Mise à jour du code"),
    P("Le code est copié dans les images : après une mise à jour du dépôt, il faut reconstruire. Les migrations SQL "
      "sont idempotentes et s'appliquent automatiquement au redémarrage de sportdata-init, sans perte de données."),
    code_block("git pull                            # ou nouvelle version de l'archive\n"
               "docker compose run --rm init --backup   # sauvegarde avant mise à jour\n"
               "docker compose build                # tests exécutés : une régression bloque la mise à jour\n"
               "docker compose up -d                # recrée seulement les conteneurs dont l'image a changé"),
    h2("2.6 Mise en production : Slack et API Strava"),
    *li([f"<b>Slack</b> : renseigner {code('SLACK_WEBHOOK_URL')} (Incoming Webhook), puis "
         f"{code('docker compose up -d slack-notifier')}. Sans URL, le notifier fonctionne en dry-run.",
         f"<b>Strava</b> : renseigner {code('STRAVA_CLIENT_ID')}, {code('STRAVA_CLIENT_SECRET')} et "
         f"{code('STRAVA_REDIRECT_URI')}, puis {code('docker compose up -d')}. Chaque salarié donne une fois son "
         "consentement (RGPD) :"]),
    code_block("docker compose run --rm strava-enroll <id_salarie>                # URL à ouvrir par le salarié\n"
               "docker compose run --rm strava-enroll <id_salarie> --code <code>  # enregistre le consentement\n"
               "docker compose run --rm strava-enroll <id_salarie> --revoke       # retrait du consentement"),
]

# ----------------------------------------------------------------------------------------- 3. maintenance
story += [
    *h1("3. Arrêt pour maintenance et redémarrage"),
    warn("<b>À ne jamais faire en exploitation</b> : <font name='DVM'>docker compose down -v</font>, "
         "<font name='DVM'>docker volume rm</font>, <font name='DVM'>docker volume prune</font> ou "
         "<font name='DVM'>docker system prune --volumes</font>. Ces commandes suppriment les volumes, donc la base, "
         "le topic des activités et le lakehouse. Seul le PRA (chapitre 5) permettrait alors de les reconstruire."),
    h2("3.1 Avant l'arrêt"),
    *steps([
        "Prévenir les RH : Metabase sera indisponible pendant la maintenance. Éviter la plage de 4 h 00 à 4 h 30 "
        "(synchronisation et sauvegarde nocturnes).",
        ("Arrêter le mode démo s'il tourne.", "docker compose --profile demo stop demo"),
        ("Faire une sauvegarde vérifiée, puis la copier hors de la machine (§ 5.3).",
         "docker compose run --rm init --backup"),
        ("Vérifier qu'aucune étape n'est en cours (aucune ligne attendue). Sinon, attendre quelques minutes.",
         "docker compose exec postgres sh -c 'psql -U $POSTGRES_USER -d dwh -c \"SELECT job_name, started_at\n"
         "  FROM monitoring.pipeline_run WHERE status = '\\''running'\\''\n"
         "  AND started_at > now() - interval '\\''1 hour'\\''\"'"),
    ]),
    h2("3.2 Arrêt ordonné"),
    P("Arrêter d'abord les consommateurs, puis l'initialisation, les interfaces et enfin le stockage :"),
    code_block("docker compose stop spark slack-notifier strava-collector\n"
               "docker compose stop init\n"
               "docker compose stop metabase grafana adminer redpanda-console\n"
               "docker compose stop postgres redpanda minio"),
    P(f"Pour une maintenance longue (mise à jour de Docker ou de la machine), {code('docker compose down')} supprime "
      "aussi les conteneurs et le réseau. <b>Les volumes, donc les données, sont conservés.</b>"),
    h2("3.3 Redémarrage"),
    code_block("docker compose up -d       # ordre géré : Spark et le notifier attendent init « healthy »\n"
               "docker compose ps"),
    P("Rattrapage automatique au redémarrage :"),
    *li(["Spark reprend le topic là où il s'était arrêté (point de reprise dans MinIO) : aucune activité perdue ;",
         "le notifier Slack reprend à sa dernière position ; seules les activités de moins de 24 h sont annoncées ;",
         "le collecteur Strava reprend depuis la dernière activité collectée de chaque salarié ;",
         "la couche gold est recalculée au premier cycle (moins de 2 minutes)."]),
    P("Si la nuit a été manquée pendant la maintenance, lancer à la main ce qui ne s'est pas exécuté :"),
    code_block("docker compose run --rm init --sync      # synchronisation des fichiers RH et de la saisie RH\n"
               "docker compose run --rm init --backup    # sauvegarde"),
    h2("3.4 Vérifications après redémarrage"),
    P("Mêmes points qu'au § 2.4 : services « Up », sportdata-init « healthy », dernier cycle gold en succès, "
      "alertes « Normal », Metabase affiché. Le diagnostic d'une étape en échec se trouve dans Grafana "
      "(tableau « Diagnostic d'une exécution ») ou avec la commande :"),
    code_block("docker compose logs --tail 100 init      # ou spark, slack-notifier, metabase…"),
    h2("3.5 Opérations courantes"),
    grid(("Opération", "Procédure"), [
        ("Changer un mot de passe de rôle PostgreSQL",
         f"modifier le .env, puis exécuter {code('ALTER ROLE')} (exemple ci-dessous), puis "
         f"{code('docker compose up -d')}. Le mot de passe de {code('sd_backup')} (BACKUP_PASSWORD) est réappliqué "
         "automatiquement au démarrage de sportdata-init. <b>Jamais</b> de down -v."),
        ("Changer le mot de passe Metabase ou Grafana",
         "le modifier dans l'interface (compte administrateur), puis dans le .env (utilisé par l'initialisation "
         "et les captures)."),
        ("Rejouer l'initialisation", f"{code('docker compose run --rm init --once')} : idempotente, sans perte de données."),
        ("Contrôles qualité à la demande", f"{code('docker compose run --rm quality-check')} (rh et gold)."),
        ("Test de bout en bout", f"{code('docker compose run --rm test-e2e')}. Il met volontairement un paramètre en "
         "échec, puis le rétablit : une alerte Grafana est attendue pendant le test."),
        ("Surveiller l'espace disque", f"{code('docker system df -v')} (volumes) et {code('du -sh backups')}. Le "
         "lakehouse Delta conserve ses anciennes versions et grossit avec le temps."),
    ], (48 * mm,)),
    S,
    code_block("docker compose exec postgres sh -c 'psql -U $POSTGRES_USER -d postgres \\\n"
               "  -c \"ALTER ROLE app_writer PASSWORD '\\''<nouveau mot de passe>'\\''\"'"),
]

# ----------------------------------------------------------------------------------------- 4. paramétrage
story += [
    *h1("4. Paramétrage : emplacements et options"),
    h2("4.1 Où se trouve le paramétrage"),
    grid(("Fichier ou table", "Ce qu'on y règle", "Prise en compte"), [
        (code("Code/.env"), "options techniques et secrets (§ 4.2)", f"{code('docker compose up -d')} (recrée les services concernés)"),
        (code("param.parametre"), "règles métier : taux, seuils, jours (§ 4.3)", "automatique : recalcul de la gold en moins d'une minute"),
        (code("Code/data/raw/*.xlsx"), "données RH, Sport et saisie RH des activités",
         f"chaque nuit à SYNC_TIME, ou {code('init --sync')}"),
        (code("quality/checks/*.yml"), "règles qualité Soda", f"{code('docker compose build init spark')} puis up -d"),
        (code("docker/grafana/") + "<br/>" + code("provisioning/"), "source de données, alertes, tableaux de bord", f"{code('docker compose build grafana')} puis up -d"),
        (code("docker-compose.yml"), "services, ports, volumes, profils", f"{code('docker compose up -d')}"),
        (code("docker/spark/conf/"), "configuration Spark (mémoire, fuseau horaire, partitions)", f"{code('docker compose build spark')} puis up -d"),
        (code("src/sportdata/bi/") + "<br/>" + code("metabase_provision.py"), "questions et mise en page du tableau de bord Metabase",
         "build init, puis init --once (mise à jour sur place)"),
    ], (46 * mm, 64 * mm)),
    h2("4.2 Options du fichier .env"),
    P(f"Modèle commenté : {code('Code/.env.example')}. Toutes les variables *_PASSWORD sont obligatoires (au moins "
      "16 caractères, lettres et chiffres). Une valeur vide utilise la valeur par défaut indiquée."),
    h3("Comptes et secrets"),
    grid(("Variable", "Rôle", "Défaut"), [
        ("POSTGRES_USER / _PASSWORD", "administrateur PostgreSQL (migrations uniquement)", "sd_admin / –"),
        ("APP_WRITER_PASSWORD", "rôle app_writer : init, notifier, collecteur Strava", "–"),
        ("SPARK_ETL_PASSWORD", "rôle spark_etl : calcul gold et monitoring", "–"),
        ("BI_READER_PASSWORD", "rôle bi_reader : lecture seule de la gold par Metabase", "–"),
        ("GRAFANA_READER_PASSWORD", "rôle grafana_reader : lecture du monitoring", "–"),
        ("METABASE_APP_PASSWORD", "base interne de Metabase", "–"),
        ("BACKUP_PASSWORD", "rôle sd_backup : sauvegarde (lecture seule)", "–"),
        ("MINIO_ROOT_USER / _PASSWORD", "compte du stockage objet", "minio_admin / –"),
        ("GRAFANA_ADMIN_USER / _PASSWORD", "connexion à Grafana", "admin / –"),
        ("METABASE_ADMIN_EMAIL / _PASSWORD", "connexion à Metabase", "admin@sportdata.local / –"),
        ("MB_SESSION_SECRET_KEY", "signature des sessions Metabase (32 caractères minimum)", "vide (déconseillé)"),
    ], (56 * mm, 76 * mm)),
    h3("Fonctionnement du pipeline"),
    grid(("Variable", "Rôle", "Défaut"), [
        ("SYNC_TIME", "heure (Europe/Paris) de la synchronisation RH, puis de la sauvegarde", "04:00"),
        ("PIPELINE_POLL_SECONDS", "fréquence de détection d'un changement (paramètre, activité, RH)", "30"),
        ("GOLD_INTERVAL_SECONDS", "recalcul de la gold même sans changement (fenêtre glissante)", "3600"),
        ("RUN_LOG_RETENTION_DAYS", "conservation des logs des étapes réussies (les échecs sont gardés)", "30"),
        ("METABASE_WAIT_SECONDS", "attente maximale de Metabase par l'initialisation", "900"),
        ("BACKUP_DIR", "dossier de l'hôte qui reçoit les sauvegardes", "./backups"),
        ("BACKUP_RETENTION_DAYS", "conservation des sauvegardes (les 3 dernières sont toujours gardées)", "14"),
        ("DISTANCE_PROVIDER", "calcul des distances : osrm, google ou haversine", "osrm"),
        ("GOOGLE_MAPS_API_KEY", "clé Google (si DISTANCE_PROVIDER=google)", "vide"),
        ("HOST_UID / HOST_GID", "propriétaire des fichiers écrits dans le dépôt (exports, sauvegardes)", "1000 / 1000"),
        ("COMPOSE_PROJECT_NAME", "préfixe des conteneurs et des volumes", "sportdata"),
    ], (56 * mm, 76 * mm)),
    h3("Sources d'activités et notifications"),
    grid(("Variable", "Rôle", "Défaut"), [
        ("SLACK_WEBHOOK_URL", "webhook Slack ; vide = mode dry-run (logs et base)", "vide"),
        ("STRAVA_CLIENT_ID / _SECRET", "identifiants de l'application Strava ; vide = simulation", "vide"),
        ("STRAVA_REDIRECT_URI", "adresse de retour du consentement OAuth", "http://localhost/<br/>strava/callback"),
        ("STRAVA_POLL_SECONDS", "fréquence de collecte (quota Strava : 200 requêtes / 15 min)", "900"),
        ("SIMULATION_REFERENCE_DATE", "date de fin (AAAA-MM-JJ) de la fenêtre de 12 mois ; vide = aujourd'hui", "vide"),
        ("SIMULATION_SEED", "graine du générateur (même graine = même historique)", "42"),
    ], (56 * mm, 76 * mm)),
    h2("4.3 Paramètres métier (table param.parametre)"),
    P("Les règles métier sont versionnées par <b>date d'effet</b> : on n'écrase jamais une valeur, on en ajoute une "
      f"nouvelle. La vue {code('param.parametre_courant')} donne les valeurs en vigueur. Après un INSERT, Spark "
      "détecte le changement et recalcule tout l'historique des indicateurs en moins d'une minute, sans aucune "
      "commande."),
    grid(("Clé", "Défaut", "Signification"), [
        ("taux_prime", "0.05", "part du salaire brut annuel versée en prime (entre 0 et 1)"),
        ("taux_min_jours_trajet", "0.5", "part minimale des jours ouvrés du mois avec un trajet sportif (mois conforme)"),
        ("max_km_marche", "15", "distance maximale domicile-travail pour la marche et la course (km)"),
        ("max_km_velo", "25", "distance maximale pour le vélo, la trottinette et les autres moyens (km)"),
        ("exclure_anomalies_prime", "true", "exclure de la prime les déclarations de trajet incohérentes"),
        ("min_activites_bien_etre", "15", "nombre minimal d'activités sur 12 mois glissants"),
        ("nb_jours_bien_etre", "5", "journées bien-être accordées"),
        ("jours_ouvres_annuels", "218", "coût d'une journée = salaire brut / jours ouvrés"),
        ("adresse_entreprise", "1362 Av. des Platanes, 34970 Lattes", "adresse du siège (distances domicile-travail)"),
    ], (44 * mm, 30 * mm)),
    S,
    code_block("docker compose exec postgres sh -c 'psql -U $POSTGRES_USER -d sport_source'\n"
               "INSERT INTO param.parametre VALUES ('taux_prime', current_date, '0.07', 'Nouvelle politique');\n"
               "SELECT * FROM param.parametre_courant;"),
    warn("Une valeur aberrante (par exemple un taux de 0,9) est arrêtée par le test test_gold_calcul : la publication "
         "est bloquée, Metabase garde les chiffres précédents et Grafana alerte. Pour annuler, ajouter une ligne avec "
         "la bonne valeur. <b>Limite</b> : un changement d'adresse_entreprise ne relance pas le calcul des distances "
         "déjà connues ; contacter l'équipe de développement."),
    h2("4.4 Commandes à la demande"),
    grid(("Commande (docker compose …)", "Effet"), [
        ("run --rm init --sync", "synchronisation immédiate des fichiers RH, Sport et de la saisie RH"),
        ("run --rm init --backup", "sauvegarde immédiate, avec sa vérification"),
        ("run --rm init --once", "initialisation complète (idempotente)"),
        ("run --rm quality-check [rh gold]", "contrôles qualité Soda à la demande"),
        ("run --rm test-e2e", "test de bout en bout sur la plateforme démarrée"),
        ("run --rm live --count 5", "injection de 5 activités de test (Slack, recalcul gold)"),
        ("--profile demo up -d demo / stop demo", "mode démonstration : une activité toutes les 1 à 3 minutes"),
        ("run --rm sample", "extraits de données à chaque étape (dossier data_sample)"),
        ("run --rm capture", "captures PNG / PDF des tableaux de bord (docs/captures)"),
        ("logs -f <service>", "suivi des logs d'un service"),
    ], (62 * mm,)),
    tip("Les activités injectées par <b>live</b> ou <b>demo</b> comptent dans les indicateurs. En exploitation réelle, "
        "ne pas utiliser ces commandes, ou annuler ensuite les activités injectées."),
]

# ----------------------------------------------------------------------------------------- 5. PRA
story += [
    *h1("5. Plan de Reprise d'Activité (PRA)"),
    h2("5.1 Ce que contient une sauvegarde"),
    P(f"Chaque nuit, après la synchronisation (même en cas d'échec de celle-ci), {code('sportdata-init')} écrit "
      f"dans {code('BACKUP_DIR/AAAAMMJJ-HHMM/')} :"),
    *li([f"{code('sport_source.dump')}, {code('dwh.dump')}, {code('metabase.dump')} : les trois bases (pg_dump, "
         "format custom) ;",
         f"{code('fichiers_rh/')} : les fichiers Excel RH, Sport et saisie RH ;",
         f"{code('manifest.json')} : empreintes SHA-256, nombre de lignes des tables clés, versions de pg_dump et du "
         "serveur."]),
    P("La sauvegarde est relue et vérifiée (étape test_sauvegarde). Une alerte Grafana critique se déclenche si "
      "aucune sauvegarde vérifiée n'a été produite depuis 26 h."),
    grid(("Élément", "Dans la sauvegarde ?", "Comment le récupérer"), [
        ("Paramètres, historique RH, consentements Strava, historique des KPI, comptes et questions Metabase",
         "oui (dumps)", "restauration (§ 5.4)"),
        ("Fichiers Excel RH, Sport et saisie", "oui (fichiers_rh/)", "copie dans data/raw"),
        ("Activités (topic Redpanda) et lakehouse (MinIO)", "non", "reconstruits : simulation, saisie RH et API Strava "
         "rejouées (§ 5.5) ; lakehouse recalculé par Spark"),
        ("Fichier .env (secrets)", "non, volontairement", "coffre de secrets séparé"),
        ("Code et configuration", "non", "dépôt Git ou archive du projet"),
    ], (66 * mm, 30 * mm)),
    h2("5.2 Objectifs de reprise"),
    *li(["<b>Perte de données maximale (RPO) : 24 h</b> pour ce qui n'existe que dans PostgreSQL (paramètres modifiés, "
         "consentements Strava, versions RH) et pour les fichiers Excel. Les activités de l'API Strava sont relues "
         "sur 365 jours : aucune perte.",
         "<b>Durée de remise en service (RTO) : environ 1 heure</b> une fois la machine disponible (construction des "
         "images, restauration en moins d'une minute, initialisation et premier cycle gold)."]),
    h2("5.3 Copie externe des sauvegardes (à faire chaque jour)"),
    P("Une sauvegarde restée sur la même machine ne protège ni d'une panne de disque ni de la perte de la machine. "
      "Copier chaque jour, après 4 h 30, le dossier BACKUP_DIR vers un support externe (NAS, disque externe, "
      "stockage distant chiffré), <b>sans</b> option de suppression, pour garder l'historique."),
    code_block("rsync -a /chemin/sportdata/Code/backups/ /mnt/sauvegarde_externe/sportdata/\n"
               "# planification (crontab -e de l'utilisateur propriétaire des sauvegardes) :\n"
               "30 5 * * * rsync -a /chemin/sportdata/Code/backups/ /mnt/sauvegarde_externe/sportdata/"),
    P("Le fichier <b>.env</b> est conservé à part, dans un coffre de secrets (gestionnaire de mots de passe "
      "d'équipe), et mis à jour à chaque modification. Il ne doit <b>jamais</b> être copié avec les sauvegardes."),
    P("Vérifier l'intégrité d'une copie externe (aucune ligne « KO » attendue) :"),
    code_block("cd /mnt/sauvegarde_externe/sportdata/<AAAAMMJJ-HHMM>\n"
               "python3 -c \"import json,hashlib; m=json.load(open('manifest.json'));\n"
               "f={**{d['fichier']:d['sha256'] for d in m['dumps'].values()},\n"
               "   **{'fichiers_rh/'+n:v['sha256'] for n,v in m['fichiers'].items()}};\n"
               "[print('OK' if hashlib.sha256(open(p,'rb').read()).hexdigest()==s else 'KO', p)\n"
               " for p,s in f.items()]\""),
    h2("5.4 Scénario A : base PostgreSQL perdue ou corrompue, machine intacte"),
    P("Cas couvert : volume pgdata détruit ou inutilisable. Redpanda, MinIO et les fichiers sont intacts. "
      "Procédure validée sur une copie isolée : les trois bases se restaurent sans erreur, avec leurs droits."),
    *steps([
        ("Arrêter tout ce qui utilise la base.",
         "docker compose stop init spark slack-notifier strava-collector metabase grafana adminer"),
        ("Si le volume est corrompu, et seulement après avoir vérifié qu'une sauvegarde récente est disponible : "
         "supprimer <b>ce seul volume</b>.",
         "docker compose rm -sf postgres\ndocker volume rm sportdata_pgdata"),
        ("Démarrer PostgreSQL seul : sur un volume neuf, il recrée les rôles et les bases vides.",
         "docker compose up -d postgres\ndocker compose ps postgres            # attendre « healthy »"),
        ("Choisir la sauvegarde (la plus récente), puis restaurer les trois bases. L'option --create recrée chaque "
         "base avec son propriétaire, ses droits de connexion et ses réglages.",
         "B=backups/<AAAAMMJJ-HHMM>\n"
         "docker compose exec -T postgres sh -c \\\n"
         "  'psql -U $POSTGRES_USER -d postgres -c \"CREATE ROLE sd_backup LOGIN\"'\n"
         "for db in sport_source dwh metabase; do\n"
         "  docker compose exec -T postgres sh -c \"dropdb -U \\$POSTGRES_USER --if-exists $db\"\n"
         "  docker compose exec -T postgres sh -c \\\n"
         "    \"pg_restore -U \\$POSTGRES_USER -d postgres --create --exit-on-error\" < $B/$db.dump\n"
         "done"),
        ("Redémarrer la plateforme. Les migrations sont rejouées, et sd_backup reçoit son mot de passe.",
         "docker compose up -d"),
        ("Rattraper ce qui a changé depuis la sauvegarde.",
         "docker compose run --rm init --sync     # republie les fichiers RH et la saisie RH du jour"),
        "Ressaisir les éventuels changements de paramètres faits depuis la sauvegarde. Refaire l'enrôlement Strava des "
        "salariés qui ont donné leur consentement depuis la sauvegarde.",
        "Faire les vérifications du § 5.6.",
    ]),
    h2("5.5 Scénario B : perte totale de la machine"),
    P("Cas couvert : machine, disques et volumes perdus. On dispose de la copie externe des sauvegardes, du .env "
      "conservé dans le coffre et du code (dépôt ou archive)."),
    *steps([
        "Préparer une nouvelle machine conforme aux prérequis (§ 2.1). Récupérer le code et se placer dans Code/.",
        ("Restaurer le .env depuis le coffre. Garder le <b>même POSTGRES_USER</b> (propriétaire des bases dans les "
         "dumps) ; les mêmes mots de passe sont recommandés.", "cp <coffre>/sportdata.env .env && chmod 600 .env"),
        ("Rapatrier la dernière sauvegarde externe dans BACKUP_DIR, vérifier ses empreintes (§ 5.3), puis replacer "
         "les fichiers Excel.",
         "mkdir -p backups && cp -a /mnt/sauvegarde_externe/sportdata/<AAAAMMJJ-HHMM> backups/\n"
         "B=backups/<AAAAMMJJ-HHMM>\n"
         "cp $B/fichiers_rh/*.xlsx data/raw/"),
        ("Construire les images, puis démarrer PostgreSQL seul.",
         "docker compose build\ndocker compose up -d postgres"),
        ("Restaurer les trois bases : mêmes commandes qu'à l'étape 4 du scénario A (CREATE ROLE sd_backup, puis "
         "boucle dropdb / pg_restore --create).",
         "# voir § 5.4, étape 4"),
        ("<b>Simulation uniquement</b> (STRAVA_CLIENT_ID vide) : retrouver la date de référence d'origine de "
         "l'historique simulé, puis la renseigner dans le .env (SIMULATION_REFERENCE_DATE=AAAA-MM-JJ, même "
         "SIMULATION_SEED).",
         "docker compose exec -T postgres sh -c \"psql -U \\$POSTGRES_USER -d dwh -tAc \\\"SELECT\n"
         "  details->>'reference_date', details->>'seed' FROM monitoring.pipeline_run\n"
         "  WHERE job_name = 'generator_history' AND (details->>'produits')::int > 0\n"
         "  ORDER BY id_run LIMIT 1\\\"\""),
        ("Préparer la republication des activités qui étaient dans le topic perdu : saisie RH, et, en mode API "
         "Strava, relecture de 365 jours d'historique. Les identifiants sont déterministes : aucun doublon possible.",
         "docker compose exec -T postgres sh -c 'psql -U $POSTGRES_USER -d sport_source -c \"\n"
         "  TRUNCATE sport.saisie_activite;\n"
         "  UPDATE sport.strava_consentement SET derniere_activite_le = NULL;\"'"),
        ("Démarrer l'initialisation seule et attendre « healthy ». Elle recrée le topic, republie l'historique simulé "
         "et la saisie RH, et provisionne Metabase.",
         "docker compose up -d init\ndocker compose logs -f init       # attendre « initialisation terminée »"),
        ("<b>Simulation uniquement</b> : vider à nouveau SIMULATION_REFERENCE_DATE dans le .env. Sinon la fenêtre de "
         "12 mois des indicateurs resterait figée à cette date. Puis démarrer tout le reste. Le topic n'étant plus "
         "vide, l'historique n'est pas regénéré.",
         "docker compose up -d"),
        ("Lancer une première sauvegarde sur la nouvelle machine, et remettre en place la copie externe (§ 5.3).",
         "docker compose run --rm init --backup"),
        "Faire les vérifications du § 5.6.",
    ]),
    tip("<b>Activités « live » de démonstration</b> : elles ne sont pas reconstruites, ce qui est sans incidence. "
        "<b>Historique simulé</b> : il est identique à l'original si la liste des salariés et leurs distances n'ont pas "
        "changé depuis la génération d'origine. En production, les activités viennent de l'API Strava et sont relues "
        "à l'identique."),
    h2("5.6 Vérifications après une reprise"),
    *li([f"{code('docker compose ps')} : tous les services « Up », sportdata-init « healthy » ;",
         "Grafana : dernier cycle gold entièrement en succès, alertes à l'état « Normal » (l'alerte « Sauvegarde "
         "absente » repasse à Normal après la première sauvegarde) ;",
         f"coût total identique à celui d'avant l'incident (Metabase, ou {code('SELECT round(cout_total) FROM gold.kpi_global')} "
         f"sur dwh) et {code('gold.kpi_historique')} complet ;",
         "Metabase : tableau de bord présent, avec le même identifiant, les comptes et les questions des RH ;",
         f"{code('docker compose run --rm init --backup')} : sauvegarde vérifiée sans erreur."]),
    h2("5.7 Exercice de PRA"),
    P("Une procédure de reprise non exercée n'est pas fiable. Réaliser un exercice <b>tous les 6 mois</b> et après "
      "chaque évolution majeure : scénario B complet sur une machine de test (ou un autre COMPOSE_PROJECT_NAME sur "
      "une machine sans plateforme active), à partir de la copie externe uniquement. Mesurer la durée réelle (RTO) "
      "et consigner les écarts dans ce manuel."),
]

# ----------------------------------------------------------------------------------------- 6. dépannage
story += [
    *h1("6. Dépannage rapide"),
    grid(("Symptôme", "Où regarder", "Action"), [
        ("sportdata-init reste « unhealthy »", "docker compose logs init ; Grafana, Diagnostic",
         "corriger la cause (fichier RH invalide, mot de passe refusé…), puis docker compose run --rm init --once"),
        ("Alerte « Test du pipeline en échec »", "lien de l'alerte → logs du test et contrôles en échec",
         "corriger la donnée source (Excel, paramètre) : le cycle suivant republie automatiquement"),
        ("Alerte « Couche gold non publiée »", "docker compose ps spark ; logs spark",
         "redémarrer Spark (docker compose up -d spark) ; vérifier le dernier test en échec"),
        ("Alerte « Sauvegarde absente »", "logs init (étapes sauvegarde / test_sauvegarde)",
         "docker compose run --rm init --backup ; vérifier l'espace disque et BACKUP_PASSWORD"),
        ("Alerte « Synchronisation RH absente »", "docker compose ps init", "redémarrer init ; docker compose run --rm init --sync"),
        ("Metabase vide ou en erreur", "Metabase, Admin → Bases de données ; logs metabase",
         "docker compose run --rm init --once (reprovisionnement sur place)"),
        ("Aucun message Slack", "logs slack-notifier ; SLACK_WEBHOOK_URL",
         "vide = dry-run ; seules les créations de moins de 24 h sont annoncées, jamais les trajets"),
        ("Saisie RH refusée", "alerte Grafana : numéro de la ligne Excel en cause",
         "corriger la ligne, puis docker compose run --rm init --sync"),
    ], (42 * mm, 52 * mm)),
    Spacer(1, 4 * mm),
    ok("<b>Règle d'or</b> : la plateforme garde toujours sa dernière version valide. Un échec ne détruit rien. On "
       "corrige la source, et le pipeline republie de lui-même. En cas de doute, sauvegarder d'abord "
       "(init --backup), et ne jamais supprimer de volume."),
]

build_with_toc(OUT, story, title="Manuel d'utilisation du pipeline",
               subject="POC Avantages sportifs – déploiement, maintenance, paramétrage, PRA",
               footer="Manuel d'utilisation du pipeline · POC Avantages sportifs · Sport Data Solution")
