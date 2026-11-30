# Générateur de Livrable/Fiche-technique_SODA.pdf (fiche des contrôles qualité Soda).
# Prérequis : reportlab (pip install reportlab==4.2.5) et les polices DejaVu (paquet fonts-dejavu).
# Usage : python docs/tools/gen_fiche_soda.py ../Livrable/Fiche-technique_SODA.pdf
# Le contenu reprend quality/checks/*.yml : à mettre à jour si une règle est ajoutée ou modifiée.
"""Génère Livrable/Fiche-technique_SODA.pdf : fiche technique des contrôles qualité Soda du pipeline."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer  # noqa: E402

from fiche_pdf import (ACCENT, FAIL_BG, FAIL_FG, INK, MUTED, SODA_BG, SODA_FG, STEP_BG, TITLE, WARN_BG,  # noqa: E402
                       WARN_FG, W, P, build, bullets, code, legend, note_box, rules_table, st)

OUT = sys.argv[1]

# --------------------------------------------------------------------- schéma
def schema():
    d = Drawing(W, 82 * mm)
    bw, bh, gap = 25.5 * mm, 12 * mm, 3.6 * mm

    def box(x, y, lines, kind="step", w=bw):
        fill, stroke, fc, font = {"step": (STEP_BG, colors.HexColor("#9FB3C3"), INK, "DV"),
                                  "soda": (SODA_BG, SODA_FG, SODA_FG, "DVB"),
                                  "src": (colors.white, colors.HexColor("#9FB3C3"), MUTED, "DV"),
                                  "bi": (colors.HexColor("#E3E0F3"), colors.HexColor("#6E62B6"), INK, "DVB")}[kind]
        d.add(Rect(x, y, w, bh, rx=2.2 * mm, ry=2.2 * mm, fillColor=fill, strokeColor=stroke,
                   strokeWidth=1.3 if kind == "soda" else 0.7))
        n = len(lines)
        for i, line in enumerate(lines):
            d.add(String(x + w / 2, y + bh / 2 + (n - 1) * 3.6 - i * 7.2 - 2.4, line, fontName=font, fontSize=6.6,
                         fillColor=fc, textAnchor="middle"))
        return (x, y, w)

    def arrow(x1, y1, x2, y2, color=MUTED):
        d.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=0.8))
        if x2 != x1:
            s = 1 if x2 > x1 else -1
            d.add(Polygon([x2, y2, x2 - s * 4, y2 + 2, x2 - s * 4, y2 - 2], fillColor=color, strokeColor=color))
        else:
            s = 1 if y2 > y1 else -1
            d.add(Polygon([x2, y2, x2 - 2, y2 - s * 4, x2 + 2, y2 - s * 4], fillColor=color, strokeColor=color))

    def row(y, specs, label):
        d.add(String(0, y + bh + 2.2 * mm, label, fontName="DVB", fontSize=7.2, fillColor=ACCENT))
        x, out = 0, []
        for lines, kind in specs:
            b = box(x, y, lines, kind)
            if out:
                arrow(out[-1][0] + bw, y + bh / 2, x, y + bh / 2)
            out.append(b)
            x += bw + gap
        return out

    r1 = row(60 * mm, [(["Fichiers Excel", "RH / Sport"], "src"), (["rh_loader", "(PostgreSQL)"], "step"),
                       (["✔ test_rh", "rh.yml"], "soda"), (["publication_", "referentiels"], "step"),
                       (["test_referentiels", "(Parquet MinIO)"], "step")], "① Données RH : nuit (4 h) et initialisation")
    r2 = row(33 * mm, [(["Strava, simulation,", "saisie RH"], "src"), (["Redpanda", "strava.activites"], "step"),
                       (["Delta bronze", "(journal brut)"], "step"), (["Delta silver", "(état courant)"], "step"),
                       (["✔ test_silver", "sport.yml"], "soda"), (["calcul gold", "+ test_gold_calcul"], "step")],
             "② Activités : début de chaque cycle gold (Spark)")
    r3 = row(4 * mm, [(["gold_staging", "(invisible BI)"], "step"), (["✔ test_gold_", "staging · gold.yml"], "soda"),
                      (["bascule gold", "(1 transaction)"], "step"), (["✔ test_gold_", "publie · gold.yml"], "soda"),
                      (["Metabase", "(RH)"], "bi")], "③ Indicateurs : avant et après publication")
    # le référentiel RH alimente le calcul gold ; le calcul gold alimente le staging
    x_ref = r1[4][0] + bw / 2
    x_calc = r2[5][0] + bw / 2
    d.add(Line(x_ref, 60 * mm, x_ref, 52 * mm, strokeColor=MUTED, strokeWidth=0.8, strokeDashArray=[2, 2]))
    d.add(Line(x_ref, 52 * mm, x_calc, 52 * mm, strokeColor=MUTED, strokeWidth=0.8, strokeDashArray=[2, 2]))
    arrow(x_calc, 52 * mm, x_calc, 33 * mm + bh)
    d.add(String(x_ref - 1 * mm, 53.5 * mm, "référentiels lus par Spark", fontName="DV", fontSize=6, fillColor=MUTED,
                 textAnchor="end"))
    d.add(Line(x_calc, 33 * mm, x_calc, 26 * mm, strokeColor=MUTED, strokeWidth=0.8))
    d.add(Line(x_calc, 26 * mm, bw / 2, 26 * mm, strokeColor=MUTED, strokeWidth=0.8))
    arrow(bw / 2, 26 * mm, bw / 2, 4 * mm + bh)
    return d


# --------------------------------------------------------------------- contenu
story = [
    P("Fiche technique – Contrôles qualité Soda", "title"),
    P("POC « Avantages sportifs » · Sport Data Solution · 30 novembre 2026", "sub"),
    Spacer(1, 4 * mm),
    P("Cette fiche recense les contrôles qualité Soda Core du pipeline : ce que chaque règle vérifie, pourquoi, "
      "et pourquoi le contrôle est placé à cet endroit du pipeline. Les règles sont versionnées dans "
      f"{code('Code/quality/checks/')} : <b>38 règles</b> réparties dans 4 fichiers, à <b>3 points de contrôle</b>."),
    Spacer(1, 3 * mm),
    note_box([P("<b>À retenir : Soda ne filtre pas, il bloque ou il signale.</b>", "note"), Spacer(1, 1.5 * mm),
              P("Aucune règle ne retire de ligne. Chaque règle est un <b>test</b> exécuté par une étape "
                f"{code('test_*')} du pipeline, et son résultat est enregistré dans {code('dwh.monitoring.dq_result')} "
                "(visible dans Grafana).", "note"),
              *[Paragraph(t, ParagraphStyle("nb", parent=st["note"], leftIndent=11, bulletIndent=2), bulletText="•")
                for t in (
                  f'<font color="#A93226"><b>fail</b></font> : le cycle s\'arrête et la publication n\'a pas lieu ; '
                  "Grafana alerte. La donnée fautive ne passe pas à la couche suivante, qui garde sa dernière version "
                  "valide (principe <i>write-audit-publish</i>).",
                  f'<font color="#9A6700"><b>warn</b></font> : le cycle continue. C\'est une information à faire vérifier '
                  "par une personne (souvent les RH), pas une donnée fausse.")],
              Spacer(1, 1.5 * mm),
              P("Le filtrage au sens strict a lieu plus tôt : le contrat des événements "
                f"({code('validate_event')}) refuse un événement invalide avant son envoi dans Redpanda, la saisie RH "
                "est validée ligne à ligne, et la base applique ses contraintes (CHECK, clés étrangères).", "note")]),
    Spacer(1, 4 * mm),
    P("Placement des contrôles dans le pipeline", "h1"),
    schema(),
    legend([(SODA_BG, SODA_FG, "Point de contrôle Soda"), (FAIL_BG, FAIL_FG, "fail : bloque la publication"),
            (WARN_BG, WARN_FG, "warn : signale, ne bloque pas")]),
]

# ---- 1. RH
story += [
    P("1. test_rh : données RH", "h1"),
    P(f"Fichier {code('rh.yml')} · 16 règles · base PostgreSQL {code('sport_source')}. <b>Quand :</b> à "
      f"l'initialisation et chaque nuit à 4 h, juste après {code('rh_loader')} (lecture des fichiers Excel RH et Sport, "
      f"calcul des distances domicile-travail) et <b>avant</b> {code('publication_referentiels')}."),
    Spacer(1, 2 * mm),
    rules_table([
        ("Référentiel salariés chargé", "fail", "au moins 1 salarié", "un fichier vide ou mal lu donnerait une prime nulle pour tous"),
        ("Unicité des salariés", "fail", f"aucun {code('id_salarie')} en double", "un doublon compterait deux primes"),
        ("Adresse renseignée", "fail", "aucune adresse vide", "sans adresse, pas de distance, donc pas de contrôle du trajet"),
        ("Salaire brut positif", "fail", f"{code('salaire_brut')} &gt; 0", "le montant de la prime (5 %) et le coût d'un jour bien-être en dépendent"),
        ("Embauche après 16 ans", "fail", "embauche ≥ naissance + 16 ans", "détecte une inversion de colonnes ou une date mal saisie"),
        ("Date d'embauche non future", "fail", "embauche ≤ aujourd'hui", "erreur de saisie"),
        ("Une version d'historique par salarié", "fail", f"au moins 1 ligne dans {code('salarie_historique')}", "garantit la traçabilité (historique en ajout seul)"),
        ("Historique RH alimenté", "fail", "historique non vide", "idem"),
        ("Aucune version identique consécutive", "fail", "pas de doublon dans l'historique", "la synchronisation nocturne ne doit écrire que les vrais changements"),
        ("Distances domicile-travail positives", "fail", f"{code('distance_km')} ≥ 0", "la distance décide de l'éligibilité à la prime"),
        ("Contrôle des trajets exécuté", "fail", f"{code('validation_trajet')} non vide", "le contrôle des distances a bien tourné"),
        ("Salariés absents du dernier fichier", "warn", f"{code('present_dans_fichier')} = false", "départ ou suppression par erreur : à vérifier par les RH (exclus de la gold, conservés en base)"),
        ("Déclarations de trajet incohérentes", "warn", "dernier statut anomalie ou erreur", "moyen déclaré incompatible avec la distance : à vérifier, ce n'est pas une donnée fausse"),
        ("Géocodage douteux", "warn", "score BAN &lt; 0,6", "adresse tronquée ou ambiguë (13 aujourd'hui) : la distance est peut-être fausse"),
        ("Distances à vol d'oiseau (repli)", "warn", f"fournisseur {code('haversine')}", "itinéraire réel indisponible : distance approximative, recalculée la nuit suivante"),
        ("Contrôles de trajet identiques consécutifs", "warn", "lignes répétées", "héritage d'une ancienne version du chargement"),
    ]),
    P("Pourquoi à cet endroit", "h2"),
    *bullets([
        "Les données RH sont <b>à la base de tous les calculs</b> : le salaire donne le montant de la prime, le "
        "moyen de déplacement et la distance donnent l'éligibilité. Une erreur à ce niveau fausserait tous les "
        "indicateurs : il faut l'arrêter <b>dès l'entrée</b>.",
        "Le contrôle se fait dans PostgreSQL, juste après le chargement, là où se trouvent les données nettoyées, "
        "leur historique et le résultat du contrôle des distances. Les règles s'appuient sur le modèle relationnel "
        "(jointure avec l'historique, dernier contrôle par salarié).",
        "Il passe <b>avant</b> la publication des référentiels sur MinIO, la seule source que lit Spark. Si "
        f"{code('test_rh')} échoue, la couche gold reste sur sa dernière version valide. Limite connue : la base source "
        "a déjà reçu la donnée ; on la corrige dans le fichier Excel, et la synchronisation suivante la remplace.",
        "Les cas qui demandent un <b>jugement humain</b> (salariés absents, adresses douteuses, déclarations "
        "incohérentes) sont en warn. Les bloquer priverait tous les salariés de leurs avantages alors que les "
        "données sont techniquement valides.",
    ]),
]

# ---- 2. silver
story += [
    PageBreak(),
    P("2. test_silver : activités Strava", "h1"),
    P(f"Fichier {code('sport.yml')} · 13 règles, plus 1 règle de fraîcheur ({code('sport_fraicheur.yml')}) · couche "
      "silver Delta Lake, contrôlée dans Spark. <b>Quand :</b> au <b>début de chaque cycle gold</b>, avant le calcul "
      "des avantages, après une réconciliation silver / journal bronze (nombre d'activités, doublons) faite en Python."),
    Spacer(1, 2 * mm),
    rules_table([
        ("Volumétrie minimale", "fail", "plus de 1 000 activités", "une ingestion cassée ferait chuter tous les avantages"),
        ("ID salarié et date de début renseignés", "fail", "champs obligatoires présents", "sans eux, l'activité ne peut être ni attribuée ni datée"),
        ("Unicité des activités", "fail", f"aucun {code('id_activite')} en double", "un doublon (rejeu, MERGE raté) gonflerait les compteurs bien-être"),
        ("Distances positives", "fail", f"{code('distance_m')} ≥ 0", "valeur physiquement impossible"),
        ("Fin postérieure au début", "fail", f"{code('date_fin')} &gt; {code('date_debut')}", "valeur impossible"),
        ("Aucune activité dans le futur", "fail", "début ≤ maintenant", "signe d'une erreur de fuseau horaire ou de saisie"),
        ("Durée plausible", "fail", "moins de 12 h", "une montre oubliée allumée ne doit pas compter"),
        ("Vitesse plausible", "fail", "moins de 60 km/h", "un trajet fait en voiture déclaré à vélo : <b>fraude ou erreur</b> sur la prime"),
        ("Type connu et distance cohérente", "fail", "sport du référentiel ; distance vide ⇔ sport sans distance", "une activité d'un type inconnu ne serait classée nulle part"),
        ("Salarié existant dans le référentiel", "fail", f"l'{code('id_salarie')} existe", "une activité orpheline n'ouvre aucun droit"),
        ("Trajet domicile-travail avec distance", "fail", "trajet ⇒ distance renseignée", "la règle des 50 % des jours ouvrés exige un vrai trajet mesuré"),
        ("Au plus 2 trajets par jour", "warn", "un aller et un retour attendus", "au-delà, c'est suspect mais possible : à vérifier"),
        ("Fraîcheur des données", "warn", "dernière ingestion il y a moins d'un jour", "<b>uniquement avec la vraie API Strava</b> : en simulation l'historique est figé, et cette règle serait toujours en alerte"),
    ]),
    P("Pourquoi à cet endroit", "h2"),
    *bullets([
        "Sur <b>silver</b> et non sur <b>bronze</b> : bronze est le journal brut, en ajout seul, conservé tel quel "
        "pour l'audit et le rejeu ; on n'y bloque jamais rien. Silver est l'état courant de chaque activité après "
        "dédoublonnage, corrections et suppressions : c'est <b>exactement ce que lit le calcul gold</b>.",
        "<b>Au début du cycle gold, et non dans le streaming</b> : le flux continu (Redpanda, bronze, silver, Slack) "
        "n'est jamais arrêté par un contrôle ; seule la <b>publication des indicateurs</b> attend une donnée saine. "
        "Le contrôle porte sur une photo cohérente de silver, et non sur des micro-lots isolés.",
        "Les règles qui croisent les référentiels (salarié existant, type de sport) les lisent sur MinIO, "
        "directement dans Spark : Soda s'exécute sur les DataFrames, sans recopie dans PostgreSQL.",
        "C'est <b>la seule barrière commune à toutes les sources</b> : simulation, API Strava et saisie RH arrivent "
        "par le même topic. Quand la vraie API Strava sera branchée, les mêmes règles s'appliqueront.",
    ]),
]

# ---- 3. gold
story += [
    PageBreak(),
    P("3. test_gold_staging et test_gold_publie : indicateurs", "h1"),
    P(f"Fichier {code('gold.yml')} · 8 règles · base PostgreSQL {code('dwh')}. <b>Quand :</b> deux fois par cycle. "
      f"D'abord sur {code('gold_staging')} (calcul écrit mais <b>invisible</b> de Metabase), puis sur "
      f"{code('gold')}, après la bascule en une seule transaction."),
    Spacer(1, 2 * mm),
    rules_table([
        ("Une seule ligne d'indicateurs globaux", "fail", f"{code('kpi_global')} = 1 ligne", "les tuiles de Metabase lisent cette ligne unique"),
        ("Coûts positifs", "fail", "prime, bien-être et total ≥ 0", "un coût négatif révèle une erreur de paramètre ou de calcul"),
        ("Avantages calculés", "fail", f"au moins 1 ligne dans {code('avantage_salarie')}", "une table vide afficherait 0 €"),
        ("Un calcul par salarié", "fail", "aucun ID en double", "une prime serait comptée deux fois"),
        ("Prime cohérente", "fail", "0 ≤ prime ≤ 50 % du salaire", "garde-fou contre un taux mal saisi, par exemple 0,9 au lieu de 0,05 (scénario du test de bout en bout)"),
        ("Jours bien-être cohérents", "fail", "pas de jours sans éligibilité", "cohérence entre l'éligibilité et le coût"),
        ("Aucune donnée nominative (×2)", "fail", f"ni {code('nom')} ni {code('prenom')} dans {code('avantage_salarie')} et {code('trajet_mensuel')}",
         "RGPD : le BI est pseudonymisé par ID salarié ; une régression du code ne doit jamais republier des noms"),
    ]),
    P("Pourquoi à cet endroit, et pourquoi deux fois", "h2"),
    *bullets([
        "C'est la <b>dernière barrière avant les RH</b> : ces tables alimentent directement les chiffres financiers "
        "du tableau de bord Metabase.",
        f"{code('test_gold_staging')} applique le <i>write-audit-publish</i> : on écrit, on contrôle, et on ne publie "
        "que si tout est conforme. Un calcul faux n'est <b>jamais vu</b> par les RH ; Metabase garde la version précédente.",
        f"{code('test_gold_publie')} relit ce que Metabase lit réellement, après la bascule. C'est une <b>défense en "
        "profondeur</b> : il vérifie que la publication elle-même (transaction, schéma des tables, colonnes modifiées "
        "par une migration) n'a rien abîmé.",
        f"Ces règles complètent les contrôles métier faits en Python juste avant ({code('test_gold_calcul')} : prime "
        "≤ taux × salaire, mois conformes entre 0 et 12, total = prime + bien-être, KPI = somme du détail). Soda garde "
        "les règles lisibles, historisées et <b>relançables à la demande</b> "
        f"({code('docker compose run --rm quality-check gold')}).",
    ]),
]

# ---- synthèse
story += [KeepTogether([
    P("Logique d'ensemble", "h1"),
    *bullets([
        "<b>Contrôler aux frontières, là où la donnée change de mains</b> : à l'entrée des données RH, à l'entrée du "
        "calcul, à la sortie vers le BI. Pas de contrôle redondant sur les couches intermédiaires (bronze, Delta gold), "
        "qui ne sont pas lues directement.",
        "<b>Ne jamais bloquer la collecte, toujours bloquer la publication</b> : l'ingestion et Slack continuent ; "
        "seuls les indicateurs attendent des données saines.",
        "<b>fail pour une donnée fausse, warn pour une décision humaine.</b>",
        "<b>Tout est tracé</b> : chaque contrôle est enregistré avec l'exécution qui l'a lancé. Un échec déclenche "
        "l'alerte Grafana « Test du pipeline en échec », avec le lien vers les logs et la valeur fautive.",
    ]),
    Spacer(1, 3 * mm),
    note_box([P("<b>État actuel (simulation)</b> : 37 règles exécutées (la fraîcheur est réservée à l'API Strava "
                "réelle), 36 conformes, 1 avertissement : 13 adresses géocodées avec un score faible, à faire "
                "vérifier par les RH.", "note")], bg=SODA_BG, border=SODA_FG),
])]

build(OUT, story, title="Fiche technique – Contrôles qualité Soda",
      subject="POC Avantages sportifs – contrôles qualité Soda Core",
      footer="Fiche technique – Contrôles qualité Soda · POC Avantages sportifs · Sport Data Solution")
