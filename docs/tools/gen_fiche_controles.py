# Générateur de Livrable/Fiche-technique_CONTROLES.pdf (tests et contrôles du pipeline, hors Soda).
# Prérequis : reportlab (pip install reportlab==4.2.5) et les polices DejaVu (paquet fonts-dejavu).
# Usage : python docs/tools/gen_fiche_controles.py ../Livrable/Fiche-technique_CONTROLES.pdf
# Contenu rédigé à partir du code (init_pipeline.py, spark_jobs/, backup.py, saisie/, strava/, SQL,
# alertes Grafana, tests/) : à mettre à jour si un contrôle est ajouté ou modifié.
"""Génère Livrable/Fiche-technique_CONTROLES.pdf : fiche technique des tests et contrôles hors Soda."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reportlab.graphics.shapes import Drawing, Line, Rect, String  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.platypus import CondPageBreak, KeepTogether, Paragraph, Spacer, Table, TableStyle  # noqa: E402

from fiche_pdf import (FAIL_BG, FAIL_FG, HEAD_BG, INFO_BG, INFO_FG, INK, MUTED, RULE, SODA_BG,  # noqa: E402
                       SODA_FG, WARN_BG, WARN_FG, ZEBRA, W, P, build, bullets, code, legend, note_box,
                       rules_table, st)

OUT = sys.argv[1]

REJ_BG, REJ_FG = colors.HexColor("#EDE3F4"), colors.HexColor("#6A3D8C")
IGN_BG, IGN_FG = colors.HexColor("#ECEFF1"), colors.HexColor("#546E7A")
EFFETS = {"bloque": (FAIL_BG, FAIL_FG), "rejette": (REJ_BG, REJ_FG), "ignore": (IGN_BG, IGN_FG),
          "signale": (WARN_BG, WARN_FG), "protège": (INFO_BG, INFO_FG)}
HEADER = ("Contrôle", "Effet", "Ce qui est contrôlé", "Pourquoi")
SEVERITES = {"critique": (FAIL_BG, FAIL_FG), "avertis.": (WARN_BG, WARN_FG)}


WIDTHS = (33 * mm, 16 * mm, 62 * mm)


def table(rows):
    return rules_table(rows, levels=EFFETS, header=HEADER, widths=WIDTHS)


def section(title, intro, room=95 * mm):
    """Titre de section : nouvelle page s'il reste moins de `room`, pour ne jamais isoler un début de tableau."""
    return [CondPageBreak(room), KeepTogether([P(title, "h1"), P(intro)]), Spacer(1, 2 * mm)]


# pas de ligne isolée en haut ou en bas de page ; le titre « Pourquoi » reste collé à la première puce
BULLET = ParagraphStyle("bullet_nv", parent=st["bullet"], allowWidows=0, allowOrphans=0)
H2_NEXT = ParagraphStyle("h2_next", parent=st["h2"], keepWithNext=1)


def why(title, items):
    return [Paragraph(title, H2_NEXT), *bullets(items, BULLET)]


# --------------------------------------------------------------------- schéma d'ensemble
def carte():
    """Matrice : familles de contrôles (lignes) × moment du cycle de vie de la donnée (colonnes)."""
    cols = ["Build", "Entrée", "Stockage", "Traitement", "Publication", "Exploitation"]
    rows = [("⑥ Tests automatisés du code", "444 tests ; le bout en bout tourne sur la plateforme", [0], SODA_FG),
            ("② Validations à l'entrée", "fichiers RH, saisie RH, paramètres, contrat des événements", [1], REJ_FG),
            ("③ Contraintes et droits de la base", "CHECK, clés, ajout seul, moindre privilège", [2], MUTED),
            ("① Étapes test_* (hors Soda)", "migrations, topic, référentiels, silver, gold, BI, sauvegarde", [2, 3, 4], FAIL_FG),
            ("④ Garde-fous d'exécution", "arrêt au 1er échec, verrous, idempotence, transactions", [1, 2, 3, 4, 5], INFO_FG),
            ("⑤ Surveillance et alertes Grafana", "5 alertes, logs de chaque étape", [5], WARN_FG)]
    label_w, rh = 72 * mm, 10.5 * mm
    cw = (W - label_w) / len(cols)
    top = len(rows) * rh + 8 * mm
    d = Drawing(W, top + 2 * mm)
    for j, c in enumerate(cols):
        x = label_w + j * cw
        d.add(Rect(x + 0.5 * mm, top - 6 * mm, cw - 1 * mm, 6 * mm, fillColor=HEAD_BG, strokeColor=None))
        d.add(String(x + cw / 2, top - 4.2 * mm, c, fontName="DVB", fontSize=6.4, fillColor=colors.white,
                     textAnchor="middle"))
    for i, (name, detail, span, color) in enumerate(rows):
        y = top - 8 * mm - (i + 1) * rh
        if i % 2 == 0:
            d.add(Rect(0, y, W, rh, fillColor=ZEBRA, strokeColor=None))
        d.add(String(1.5 * mm, y + rh / 2 + 0.6 * mm, name, fontName="DVB", fontSize=7.3, fillColor=INK))
        d.add(String(1.5 * mm, y + rh / 2 - 3.2 * mm, detail, fontName="DV", fontSize=6, fillColor=MUTED))
        x0 = label_w + span[0] * cw + 1 * mm
        x1 = label_w + (span[-1] + 1) * cw - 1 * mm
        d.add(Rect(x0, y + 2.4 * mm, x1 - x0, rh - 4.8 * mm, rx=1.6 * mm, ry=1.6 * mm, fillColor=color,
                   strokeColor=None))
    d.add(Line(label_w + cw, 0, label_w + cw, top - 6.5 * mm, strokeColor=RULE, strokeWidth=0.6,
               strokeDashArray=[2, 2]))
    return d


# --------------------------------------------------------------------- contenu
story = [
    P("Fiche technique – Tests et contrôles du pipeline", "title"),
    P("Hors règles Soda · POC « Avantages sportifs » · Sport Data Solution · 30 novembre 2026", "sub"),
    Spacer(1, 4 * mm),
    P("Cette fiche complète la <b>Fiche technique – Contrôles qualité Soda</b> (38 règles, à lire séparément). "
      "Elle recense tous les <b>autres</b> mécanismes qui protègent les données du pipeline : ce que chacun vérifie, "
      "pourquoi, et pourquoi il est placé à cet endroit. Ils se répartissent en six familles, réparties sur tout "
      "le cycle de vie de la donnée, du build des images jusqu'à l'exploitation."),
    Spacer(1, 3 * mm),
    carte(),
    P("Les familles sont rangées dans l'ordre du cycle de vie de la donnée ; leur numéro renvoie à la section "
      "correspondante de cette fiche.", "sub"),
    Spacer(1, 2 * mm),
    P("<b>Effet d'un contrôle</b> (colonne « Effet » des tableaux) :", "note"),
    legend([(FAIL_BG, FAIL_FG, "bloque : l'étape échoue, rien n'est publié"),
            (REJ_BG, REJ_FG, "rejette : l'entrée est refusée en entier")], step=88 * mm),
    legend([(IGN_BG, IGN_FG, "ignore : l'élément est écarté sans erreur"),
            (WARN_BG, WARN_FG, "signale : tracé, rien n'est bloqué")], step=88 * mm),
    legend([(INFO_BG, INFO_FG, "protège : évite l'incident (verrou, transaction, nouvel essai)")], step=88 * mm),
    Spacer(1, 3 * mm),
    note_box([P("<b>Principe directeur : write-audit-publish.</b> Chaque traitement est suivi de son étape de test "
                f"({code('étape → test_étape')}). Le cycle s'arrête au premier échec, et la couche suivante garde sa "
                "dernière version valide. Chaque étape, son test, sa durée, ses volumes et ses logs sont enregistrés "
                f"dans {code('dwh.monitoring')} et visibles dans Grafana.", "note")]),
]

# ---- 1. étapes test_*
story += [
    *section("1. Étapes test_* du pipeline (hors Soda)", "Exécutées par le conteneur d'initialisation (au démarrage, puis chaque nuit à 4 h pour la synchronisation et la "
      "sauvegarde) et par l'orchestrateur Spark (à chaque cycle gold). Toutes ont l'effet <b>bloque</b>."),
    table([
        ("test_migrations", "bloque", f"8 objets attendus après les migrations SQL, dont « gold sans nom ni prénom » "
         f"(aucune colonne nominative dans {code('gold')} et {code('gold_staging')})",
         "un schéma incomplet ferait échouer plus loin, de façon moins lisible ; la pseudonymisation est vérifiée à chaque démarrage"),
        ("test_referentiels", "bloque", "Parquet MinIO : un salarié par personne présente dans le fichier RH, sans doublon, "
         "salaire > 0, aucune donnée personnelle (nom, prénom, adresse, date de naissance), nombre de sports exact",
         "Spark ne lit que ces référentiels : un référentiel tronqué ou nominatif fausserait la gold ou la rendrait non conforme au RGPD"),
        ("test_strava_topic", "bloque", f"topic {code('strava.activites')} présent, rétention illimitée, "
         f"{code('write.caching=false')}", "le topic est le journal de référence des activités : il doit tout garder, écrit sur disque"),
        ("test_activites", "bloque", "topic non vide (sauf en mode API Strava), au moins autant de messages que de messages publiés, "
         "contrat vérifié sur les 500 premiers messages", "prouve que l'historique est bien arrivé et lisible avant que Spark ne démarre"),
        ("test_saisie_<br/>activites", "bloque", "chaque ligne du fichier de saisie RH publiée exactement une fois, aucune erreur de livraison",
         "une saisie perdue ou publiée deux fois changerait le nombre de jours de trajet ou d'activités"),
        ("test_metabase", "bloque", f"tableau de bord à 17 cartes, source {code('dwh')}, rôle {code('bi_reader')}, filtre sur le schéma "
         f"{code('gold')}", "garantit un BI complet et en lecture seule sur la seule couche gold"),
        ("Réconciliation (test_silver)", "bloque", "nombre d'activités en silver = activités actives d'après le journal bronze ; "
         "aucun doublon ; aucun salarié vide. Nouvel essai toutes les 10 s pendant 90 s",
         "détecte un MERGE incomplet ou un événement perdu entre le journal et l'état courant"),
        ("test_gold_calcul", "bloque", "1 ligne par salarié, sans doublon ; primes et coûts ≥ 0 ; prime ≤ 50 % et ≤ taux × salaire ; "
         "mois conformes de 0 à 12 ; jours bien-être 0 ou n ; version des paramètres ; 1 ligne de KPI ; "
         "total = prime + bien-être ; KPI = somme du détail (à 1 € près)",
         "règles métier contrôlées en mémoire, AVANT toute écriture : un paramètre aberrant (ex. taux 0,9) est arrêté ici"),
        ("Bascule gold (gold_publication)", "bloque", f"le staging contient exactement les lignes calculées, sinon "
         f"annulation de toute la transaction (attente maximale du verrou : 60 s)",
         "une écriture JDBC interrompue ne doit jamais remplacer la gold par une version partielle"),
        ("test_sauvegarde", "bloque", "même version majeure pour pg_dump et le serveur, empreintes SHA-256 des dumps et "
         f"des fichiers Excel RH, {code('pg_restore --list')} lisible, tables clés présentes, paramètres et salariés non vides, "
         "fichiers RH et Sport présents",
         "une sauvegarde n'a de valeur que si elle se restaure : c'est vérifié chaque nuit, et pas seulement le jour de l'incident"),
    ]),
    *why("Pourquoi à ces endroits", [
        "<b>Chaque test suit immédiatement l'étape qu'il valide</b> : l'erreur est rattachée à sa cause (même cycle, "
        "mêmes logs) et l'étape suivante ne s'exécute pas. C'est ce qui rend l'alerte Grafana directement exploitable.",
        "<b>À l'initialisation, avant le démarrage des consommateurs</b> : Spark et le notifier Slack ne démarrent "
        "que lorsque l'initialisation est entièrement validée (healthcheck). On n'ingère pas d'activités dans un "
        "schéma incomplet ou sans référentiel.",
        f"<b>Dans le cycle gold, deux barrières successives</b> : {code('test_gold_calcul')} contrôle le calcul en "
        "mémoire (rien n'est écrit), puis la bascule contrôle l'écriture. Les règles Soda sur le staging s'intercalent "
        "entre les deux (voir la fiche Soda).",
        f"<b>La sauvegarde a sa propre étape de test, indépendante de la synchronisation</b> : elle s'exécute chaque "
        "nuit même si la synchronisation RH a échoué, car c'est précisément dans ce cas qu'on peut en avoir besoin.",
    ]),
]

# ---- 2. entrée
story += [
    *section("2. Validations à l'entrée des données",
             "Ces contrôles sont faits <b>avant</b> toute écriture : une source invalide n'entre pas dans le pipeline."),
    table([
        ("Fichiers RH : identifiants", "rejette", "ID salarié dupliqué dans le fichier RH ou le fichier Sport ; salarié du fichier Sport "
         "inconnu du fichier RH", "un doublon ou un orphelin fausserait les primes ; le fichier est refusé en entier et rien n'est écrit"),
        ("Fichiers RH : référentiels", "rejette", "sport ou moyen de déplacement inconnu, après normalisation (« Runing » → Course à pied, "
         "casse, accents)", "toute valeur hors référentiel resterait sans règle d'éligibilité"),
        ("Fichiers RH : adresses", "signale", "adresse sans numéro, sans code postal ou avec une abréviation tronquée",
         "le géocodage risque d'être imprécis : à faire vérifier par les RH, sans bloquer"),
        ("Paramètres métier", "rejette", f"{code('Params')} : taux entre 0 et 1, distances et jours ouvrés > 0, nombres ≥ 0",
         "un paramètre aberrant fait échouer la synchronisation. Limite : Spark relit les paramètres sans cette validation ; "
         f"c'est {code('test_gold_calcul')} qui rattrape un taux incohérent"),
        ("Saisie RH : structure", "rejette", "onglet « Saisie » et colonnes attendues présents",
         "un fichier mal formé est refusé, avec un message clair"),
        ("Saisie RH : lignes", "rejette", "N° saisie entier, positif et unique ; salarié connu ; date et heure lisibles ; durée de 1 à 719 min ; "
         "sport connu ; Oui/Non ; trajet avec un sport à distance ; distance obligatoire ou sans objet selon le sport ; "
         "pas d'activité future ; vitesse ≤ 60 km/h",
         "toutes les erreurs sont listées avec leur numéro de ligne Excel, et <b>rien n'est publié</b> tant qu'une ligne est invalide"),
        ("Contrat des événements", "rejette", f"{code('validate_event')} avant chaque envoi dans Redpanda : champs présents, opération "
         "c/u/d, ID salarié entier > 0, type connu, dates avec fuseau et fin > début, distance entière ≥ 0 et cohérente avec le sport",
         "simulation, saisie RH et API Strava produisent le même format ; un événement hors contrat n'atteint jamais le topic"),
        ("Décodage dans Spark", "ignore", f"{code('parse_strava')} : message illisible, opération inconnue ou sans "
         f"{code('id_activite')}", "protège le streaming d'un message corrompu. <b>Limite</b> : l'élément est écarté sans trace dans "
         "le monitoring (le contrat amont rend ce cas improbable)"),
        ("API Strava : types", "ignore", "types d'activité Strava non suivis (ex. ski, yoga)",
         "seuls les sports du référentiel ouvrent des droits"),
        ("API Strava : saisie manuelle", "ignore", f"une activité {code('manual')} n'est jamais comptée comme trajet domicile-travail",
         "sans trace GPS, un trajet n'est pas vérifiable ; seule une saisie validée par les RH compte"),
        ("Contrôle des trajets", "signale", "distance réelle (itinéraire BAN + OSRM) comparée au seuil : conforme, anomalie, non concerné "
         "ou erreur", "la déclaration du salarié est vérifiée ; une anomalie exclut de la prime (paramètre) et est signalée aux RH"),
        ("Calcul d'itinéraire indisponible", "protège", "repli sur une autre source de distance ; sinon, dernière distance valide "
         "conservée pour la même adresse", "une panne d'une nuit de l'API publique ne doit pas faire perdre la prime"),
    ]),
    *why("Pourquoi à cet endroit", [
        "<b>Le plus tôt possible, au plus près de la source</b> : une erreur détectée à l'entrée est facile à corriger "
        "(une ligne Excel, un numéro de ligne dans l'alerte) ; détectée en gold, elle demanderait de remonter toute la chaîne.",
        "<b>Rejet complet plutôt que partiel</b> pour les fichiers RH et la saisie : publier un fichier à moitié laisserait "
        "un état incohérent, difficile à expliquer aux RH. Le fichier est corrigé puis rejoué, et la synchronisation est idempotente.",
        "<b>Le contrat des événements est vérifié côté producteur</b>, avant Redpanda : le topic est conservé indéfiniment "
        "et rejoué à chaque reconstruction. Un événement invalide y resterait pour toujours.",
        "Les cas qui relèvent d'un <b>jugement humain</b> (adresse douteuse, déclaration incohérente) sont signalés, "
        "pas rejetés.",
    ]),
]

# ---- 3. base
story += [
    *section("3. Contraintes et droits de la base PostgreSQL", "Dernière ligne de défense, indépendante du code : même un programme défaillant ne peut pas écrire une donnée "
      "interdite. Une écriture refusée fait échouer l'étape, qui est alors tracée et alertée."),
    table([
        ("Salariés", "rejette", "salaire > 0 ; jours de congés ≥ 0 ; embauche postérieure à la naissance ; champs obligatoires",
         "les données qui déterminent le montant des avantages ne peuvent pas être absurdes"),
        ("Clés étrangères", "rejette", "BU, contrat, moyen de déplacement et sport existent dans les référentiels ; saisies, "
         "historique, contrôles de trajet et consentements rattachés à un salarié existant", "aucune donnée orpheline"),
        ("Contrôle des trajets", "rejette", "distance et durée ≥ 0 ; statut parmi conforme, anomalie, non concerné, erreur",
         "le statut décide de l'éligibilité : il ne peut prendre que des valeurs connues"),
        ("Unicités", "rejette", f"une notification Slack par activité ({code('id_activite')} unique) ; un N° de saisie par activité ; "
         "un athlète Strava par salarié ; une valeur de paramètre par date d'effet",
         "empêche les doublons même en cas de rejeu ou de redémarrage"),
        ("Monitoring", "rejette", "statut d'exécution (running, success, failed) et résultat de contrôle (pass, warn, fail) énumérés",
         "Grafana et les alertes reposent sur ces valeurs"),
        ("Historique RH en ajout seul", "rejette", f"UPDATE, DELETE et TRUNCATE retirés au rôle applicatif sur "
         f"{code('rh.salarie_historique')}", "une version passée ne peut être ni modifiée ni effacée : traçabilité garantie"),
        ("Moindre privilège", "protège", f"un rôle par usage : {code('bi_reader')} en lecture seule sur {code('gold')} et sans "
         f"droit sur {code('gold_staging')} ; {code('spark_etl')} en lecture seule sur les paramètres ; "
         f"{code('grafana_reader')} sur le monitoring ; {code('sd_backup')} en lecture seule ; aucun super-utilisateur applicatif",
         "un composant compromis ou défaillant ne peut toucher que son propre périmètre ; Metabase ne voit jamais un calcul non validé"),
    ]),
    *why("Pourquoi à cet endroit", [
        "<b>Dans la base elle-même</b> : ces règles s'appliquent à tout client (pipeline, Adminer, script ponctuel), "
        "y compris ceux qui ne passent pas par le code testé.",
        "Elles <b>doublent volontairement</b> certaines règles Soda (salaire > 0, distance ≥ 0) : Soda contrôle et "
        "historise la qualité, la base empêche physiquement l'écriture.",
    ]),
]

# ---- 4. garde-fous
story += [
    *section("4. Garde-fous d'exécution", "Mécanismes qui évitent qu'un incident technique (redémarrage, exécution "
             "concurrente, rejeu, service lent) ne se transforme en donnée fausse."),
    table([
        ("Arrêt au premier échec", "bloque", "un cycle « étape → test » s'interrompt dès qu'une étape ou un test échoue",
         "aucune étape ne s'exécute sur le résultat d'une étape non validée"),
        ("Démarrage conditionné", "bloque", f"Spark, le notifier Slack et le collecteur Strava attendent que {code('sportdata-init')} "
         "soit « healthy » (initialisation réussie)", "pas d'ingestion dans une plateforme incomplète"),
        ("Verrou de synchronisation", "protège", "verrou consultatif PostgreSQL entre la synchronisation de 4 h et une "
         f"synchronisation manuelle ({code('--sync')})", "deux synchronisations simultanées créeraient des versions en double"),
        ("Producteur idempotent", "bloque", "envoi idempotent vers Redpanda ; erreurs de livraison comptées ; l'étape échoue si un message "
         "n'est pas livré (la saisie RH n'enregistre alors rien)", "pas d'activité perdue en silence ni publiée deux fois"),
        ("Identifiants déterministes", "protège", "identifiant d'activité calculé (uuid5) à partir de la source et du contenu",
         "rejouer une génération ou une saisie met à jour l'activité au lieu de la dupliquer"),
        ("MERGE silver", "ignore", "pour chaque activité, seul l'événement le plus récent (date d'émission, puis position dans le topic) "
         "est retenu ; les suppressions sont appliquées", "un rejeu ou un événement en retard ne remplace pas une version plus récente"),
        ("Notifications Slack", "ignore", "seules les créations d'activités sportives de moins de 24 h sont publiées (ni historique, "
         "ni corrections, ni trajets) ; un seul message par activité", "évite d'inonder Slack lors d'un rejeu de l'historique"),
        ("Validation après traitement", "protège", "le notifier valide la position Kafka seulement après avoir traité le message",
         "en cas d'arrêt brutal, le message est retraité au lieu d'être perdu"),
        ("Connexions et verrous", "protège", "nouvel essai de connexion à PostgreSQL (30 × 2 s) au démarrage ; lock_timeout de 60 s ; "
         "transaction inactive coupée après 60 s", "un redémarrage de la machine ou une session oubliée ne bloque pas le pipeline"),
        ("Attente de Metabase", "protège", "jusqu'à 15 min si Metabase démarre ; échec immédiat sur une erreur définitive (ex. 401)",
         "distingue « pas encore prêt » de « mal configuré »"),
        ("Quotas Strava", "protège", "en cas de réponse 429, attente de la tranche de 15 min suivante",
         "respecte les limites de l'API sans perdre de données"),
        ("Secret administrateur", "protège", "le mot de passe administrateur PostgreSQL est retiré de l'environnement après les migrations",
         "les étapes suivantes (appels externes) n'y ont plus accès"),
    ]),
    *why("Pourquoi à ces endroits", [
        "<b>Aux points de concurrence et de reprise</b> : démarrage simultané des conteneurs, synchronisations "
        "parallèles, rejeu du topic, arrêt brutal. Ce sont les situations où une donnée se duplique ou se perd sans "
        "erreur visible.",
        "<b>L'idempotence est préférée au contrôle a posteriori</b> : un traitement rejoué donne le même résultat, "
        "ce qui rend sûres les relances manuelles et la reconstruction des couches depuis Redpanda.",
    ]),
]

# ---- 5. alertes
story += [
    *section("5. Surveillance et alertes Grafana", f"Chaque étape et chaque test enregistrent statut, durée, volumes et logs dans {code('dwh.monitoring')}. Grafana "
      "en tire deux tableaux de bord (monitoring du pipeline, diagnostic d'une exécution) et 5 règles d'alerte."),
    rules_table([
        ("Test du pipeline en échec", "critique", "dernière exécution d'un test_* en échec, sur 24 h",
         "une donnée non conforme a été arrêtée : l'alerte donne le message et le lien vers les logs du test"),
        ("Étape de traitement en échec", "critique", "dernière exécution d'une étape de traitement en échec, sur 24 h",
         "même principe pour les étapes (chargement, calcul, publication)"),
        ("Sauvegarde PostgreSQL absente", "critique", "aucune sauvegarde vérifiée depuis plus de 26 h (ou aucune sauvegarde)",
         "sans sauvegarde, les paramètres, l'historique RH et les consentements seraient irrécupérables"),
        ("Couche gold non publiée depuis 2 h", "avertis.", "dernière publication réussie trop ancienne",
         "les RH verraient des chiffres figés : Spark arrêté ou cycles en échec"),
        ("Synchronisation RH absente", "avertis.", "aucune synchronisation terminée depuis plus de 26 h",
         "non bloquant : le pipeline continue sur les dernières données chargées"),
    ], levels=SEVERITES, header=("Alerte", "Sévérité", "Condition", "Pourquoi"), widths=(40 * mm, 17.5 * mm, 52 * mm)),
    *why("Pourquoi ce fonctionnement", [
        "<b>Seule la dernière exécution compte</b> : l'alerte repasse à « Normal » dès que le test réussit à nouveau, "
        "sans intervention.",
        "<b>Fenêtre de 24 h</b> : l'échec d'un job qui ne tourne plus (injection ponctuelle, job renommé) n'alerte pas "
        "indéfiniment.",
        "<b>Les logs sont conservés avec l'exécution</b> : 30 jours pour les étapes réussies, sans limite pour les "
        "échecs. Le diagnostic reste possible longtemps après.",
        "Les alertes d'<b>absence</b> (sauvegarde, synchronisation, gold) détectent ce qu'aucun test ne voit : "
        "un composant arrêté ne produit aucun échec.",
    ]),
]

# ---- 6. tests automatisés
count_levels = {}


def themes(rows):
    for _t, n, *_x in rows:
        count_levels[n] = (ZEBRA, INK)
    return rules_table(rows, levels=count_levels, header=("Thème", "Tests", "Ce qui est testé", "Fichiers"),
                       widths=(33 * mm, 13 * mm, 70 * mm))


story += [
    *section("6. Tests automatisés du code (TDD) : 444 tests", "Écrits avant le code, puis le code a été écrit pour les faire passer. Les tests unitaires et Spark "
      f"s'exécutent <b>pendant la construction des images</b> ({code('docker compose build')}) : une régression "
      "bloque la construction de l'image, donc le déploiement."),
    P("Tests unitaires : 399 (image app)", "h2"),
    themes([
        ("Données RH et distances", "83", "nettoyage des fichiers, synchronisation en ajout seul, empreintes, "
         "contrôle des trajets, fournisseurs de distance (HTTP simulé), paramètres, calendrier des jours ouvrés",
         "test_rh_*, test_geo_providers, test_distance_rules, test_params, test_calendrier"),
        ("Activités Strava et simulation", "67", "générateur (sports, trajets, congés), contrat des événements, "
         "API Strava (OAuth, quotas, saisie manuelle), injection live", "test_generator, test_strava_*, test_live"),
        ("Initialisation et orchestration", "64", "ordre étape → test, arrêt au premier échec, démon de 4 h "
         "(changement d'heure, sauvegarde même après un échec), contrôles des étapes, monitoring, connexions",
         "test_init_pipeline, test_pipeline, test_monitoring, test_db"),
        ("Infrastructure et configuration", "57", "compose, migrations, .env documenté, images figées, alertes et "
         "tableaux Grafana, règles Soda", "test_infrastructure, test_grafana_provisioning, test_quality"),
        ("Saisie RH des activités", "30", "modèle Excel, contrôle ligne à ligne, création / correction / annulation",
         "test_saisie_*"),
        ("Notifications Slack", "25", "messages, filtrage, envoi et dry-run", "test_slack_*"),
        ("Calcul des avantages", "23", "prime au prorata des mois conformes, bien-être, cas limites", "test_avantages"),
        ("Tableau de bord Metabase", "23", "cartes, pseudonymisation, provisioning sans suppression, attente de Metabase",
         "test_metabase_provision"),
        ("Outils (captures, extraits)", "16", "captures des tableaux de bord, export des extraits de données",
         "test_capture, test_export_sample"),
        ("Sauvegarde", "11", "dumps, manifeste, rotation, droits, versions, relecture", "test_backup"),
    ]),
    P("Tests Spark : 35 (image spark)", "h2"),
    P("Calcul gold (règle des 50 % à la borne exacte, samedis exclus, prorata, bien-être hors trajets, "
      "pseudonymisation), contrôles avant publication, bascule en une transaction (annulation, staging incomplet), "
      "décodage et MERGE silver, détection des changements, ordre du cycle, Soda sur la couche silver, "
      "compatibilité du code partagé."),
    CondPageBreak(80 * mm),
    P("Tests de bout en bout : 10 (plateforme démarrée)", "h2"),
    P(f"Lancés par {code('docker compose run --rm test-e2e')} sur la plateforme réelle (PostgreSQL, Redpanda, Spark, "
      "Metabase, Grafana) :"),
]
e2e = [
    ("Historique publié", "l'historique simulé est dans Redpanda et respecte le contrat"),
    ("Activité live → Slack", "une activité injectée produit un message Slack"),
    ("Trajet non publié", "un trajet domicile-travail ne produit pas de message"),
    ("Monitoring et gold alimentés", "les tables de monitoring et la couche gold sont remplies"),
    ("Règle des 50 % et prorata", "la gold applique la règle des jours ouvrés et le prorata de la prime"),
    ("Synchronisation rejouée", "rejouer la synchronisation RH n'ajoute aucune ligne"),
    ("Saisie RH publiée une fois", "chaque ligne de saisie est publiée une seule fois"),
    ("Cycle d'initialisation", "chaque étape de l'initialisation est suivie de son test, toutes en succès"),
    ("Paramètre modifié", "un changement de paramètre recalcule la gold sans aucune commande"),
    ("Test en échec", "un taux de prime aberrant (0,9) bloque la publication, garde les logs et déclenche l'alerte Grafana"),
]
t = Table([[P("Test", "head"), P("Ce qu'il prouve", "head")]] + [[P(a, "cellb"), P(b, "cell")] for a, b in e2e],
          colWidths=[52 * mm, W - 52 * mm], repeatRows=1)
t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), HEAD_BG), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                       ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE), ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                       ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5), ("LEFTPADDING", (0, 0), (-1, -1), 4)]
                      + [("BACKGROUND", (0, i), (-1, i), ZEBRA) for i in range(2, len(e2e) + 1, 2)]))
story += [t, *why("Pourquoi à ces endroits", [
    "<b>Au build</b> : une image ne peut être construite que si ses tests passent. Il est impossible de déployer du "
    "code non testé, même par erreur.",
    "<b>Sur la plateforme démarrée</b> pour le bout en bout : il vérifie ce que les tests unitaires ne peuvent pas "
    "voir, comme l'enchaînement réel des conteneurs, les droits PostgreSQL, Redpanda, Spark et les alertes Grafana. "
    "Le test volontairement en échec prouve que le filet de sécurité fonctionne de bout en bout.",
])]

# ---- 7. synthèse
synth = [
    ("Build des images", "tests unitaires et Spark", "image non construite"),
    ("Entrée des données", "fichiers RH, saisie RH, paramètres, contrat des événements", "source rejetée en entier"),
    ("Stockage", "contraintes, clés, ajout seul, droits", "écriture refusée"),
    ("Traitement", "réconciliation silver, test_gold_calcul (+ Soda)", "cycle arrêté, gold inchangée"),
    ("Publication", "staging complet, bascule en une transaction, test_metabase (+ Soda)", "publication annulée"),
    ("Exploitation", "sauvegarde testée, alertes Grafana, logs", "alerte avec diagnostic"),
]
ts = Table([[P("Où", "head"), P("Quoi", "head"), P("Effet d'un échec", "head")]]
           + [[P(a, "cellb"), P(b, "cell"), P(c, "cell")] for a, b, c in synth],
           colWidths=[34 * mm, W - 84 * mm, 50 * mm])
ts.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), HEAD_BG), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE), ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5), ("LEFTPADDING", (0, 0), (-1, -1), 4)]
                       + [("BACKGROUND", (0, i), (-1, i), ZEBRA) for i in range(2, len(synth) + 1, 2)]))
story += [KeepTogether([
    P("7. Logique d'ensemble : la défense en profondeur", "h1"),
    P("Aucun contrôle n'est seul : chaque étape du cycle de vie de la donnée a sa propre barrière. Si l'une est "
      "contournée, la suivante arrête l'erreur avant qu'elle n'atteigne les RH."),
    Spacer(1, 2 * mm),
    ts,
    Spacer(1, 3 * mm),
    note_box([P("<b>En résumé</b> : rejeter une source invalide à l'entrée ; refuser physiquement une écriture "
                "interdite ; arrêter un calcul incohérent avant qu'il soit écrit ; ne publier qu'une version complète "
                "et contrôlée ; surveiller ce qui ne produit pas d'erreur (absence de sauvegarde, de synchronisation, "
                "de publication) ; et vérifier tout cela à chaque build et sur la plateforme réelle.", "note")],
             bg=SODA_BG, border=SODA_FG),
])]

build(OUT, story, title="Fiche technique – Tests et contrôles du pipeline",
      subject="POC Avantages sportifs – tests et contrôles hors Soda",
      footer="Fiche technique – Tests et contrôles du pipeline · POC Avantages sportifs · Sport Data Solution")
