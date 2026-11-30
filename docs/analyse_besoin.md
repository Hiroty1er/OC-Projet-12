# Analyse du besoin – POC « Avantages sportifs »

## 1. Besoins globaux du client (mail de Juliette)

| # | Besoin | Traduction technique |
|---|--------|----------------------|
| 1 | Tester la faisabilité d'un système d'avantages sportifs | POC de bout en bout, conteneurisé et reproductible |
| 2 | Comprendre quelles données seront collectées | MCD, dictionnaire de données, simulation type Strava |
| 3 | Calculer l'impact financier | KPI : coût de la prime, coût des jours bien-être, nb de bénéficiaires |
| 4 | Prime de 5 % du salaire brut annuel (trajet domicile-travail sportif « la majorité du temps ») | Règle paramétrable : déclaration RH + distance cohérente + trajets Strava sur ≥ 50 % des jours ouvrés du mois, prime au prorata des mois conformes |
| 5 | 5 jours « bien-être » (activité physique soutenue) | Règle paramétrable : ≥ 15 activités / 12 mois |
| 6 | Publication Slack automatique à chaque activité | Activités Strava publiées directement dans Redpanda → consommateur Python → webhook Slack (trajets exclus) |
| 7 | Rapport BI des principaux indicateurs | Metabase (équivalent Power BI) sur une couche gold |
| 8 | Relancer l'historique si une source ou un taux change | Paramètres en base, recalcul complet idempotent, Delta Lake time travel |
| 9 | Robuste, sécurisé (données RH), documenté | Rôles à moindre privilège, secrets hors dépôt, tests, monitoring, README |
| 10 | Fichiers Excel RH / Sport modifiés au fil des déclarations des salariés | Synchronisation chaque nuit à 4 h, en ajout seul (historique des versions), sans doublon ni suppression |
| 11 | Mise en production : brancher la vraie API Strava sans développement | Mode API activé par le `.env` (identifiants de l'application) + consentement OAuth de chaque salarié |

## 2. Incohérences et ambiguïtés relevées

| # | Constat | Hypothèse retenue |
|---|---------|-------------------|
| 1 | Mail : prime pour « chaque salarié venant au bureau en faisant du sport » ; note : « la majorité du temps », sur simple déclaratif RH. | Éligibilité = moyen de déplacement déclaré sportif **et** distance domicile-travail cohérente **et** trajets Strava (`commute`) enregistrés sur au moins 50 % des jours ouvrés du mois (lundi-vendredi hors fériés, paramètre `taux_min_jours_trajet`). La prime est versée **au prorata** des mois conformes sur les 12 derniers mois complets (choix validé : plus juste qu'un « tout ou rien » pour un mois de congés ou une embauche en cours d'année). |
| 2 | Mail : « activité physique **soutenue** » (non chiffrée) ; note : **≥ 15 activités** / an. Les trajets domicile-travail comptent-ils ? | Seuil paramétrable (15) ; seules les activités hors trajet sont comptées. |
| 3 | Note : déclaration dans un Google Doc ; périmètre : simulation type API Strava. | Simulation Strava ; le Google Doc est remplacé par un **fichier Excel de saisie RH** (`data/raw/saisie_activites_rh.xlsx`) : activités et trajets déclarés, publiés dans le même topic que Strava (`source = saisie_rh`) ; les trajets saisis comptent pour la prime. |
| 4 | Tableau d'exemple : « Temps écoulé (s) » ; métadonnées attendues : « Date de fin ». | On stocke `date_fin` ; la durée est dérivée. |
| 5 | Exemples incohérents avec les référentiels : 43015 J. Mendes et 66425 T. Jourdan n'ont aucun sport déclaré mais courent ; 43542 (Judo) court ; 35731 L. Morvan (Rugby) randonne ; ligne 2 : 1,3 km en 1 h 56 (0,7 km/h). | La simulation respecte le sport déclaré (+ activités occasionnelles) et des vitesses réalistes. |
| 6 | Google Maps imposé, mais « liberté sur les outils ». | Base Adresse Nationale (géocodage) + OSRM (itinéraire) ; client interchangeable avec Google Maps. |
| 7 | Power BI demandé, environnement Linux. | Metabase (« PowerBI ou équivalent » autorisé par la consigne). |
| 8 | Transports en commun / véhicule : statut non précisé ; seuil 25 km pour « Autres » flou. | Non éligibles à la prime ; « Autres » traité comme vélo/trottinette. |
| 9 | Non précisé : CDD éligibles ? prorata d'embauche ? coût d'un jour bien-être ? | CDD éligibles ; prorata par mois conforme (hypothèse 1) ; coût jour = salaire brut / 218 j ouvrés (paramètre). |
| 10 | Fichier annoncé « Données+sportives.xlsx », reçu « Données+Sportive.xlsx ». | Sans impact. |
| 11 | Message Slack d'exemple « 10,8 km en 46 min » alors que la ligne correspondante indique 4 617 s (≈ 1 h 17). | La durée affichée est calculée à partir des dates de début et de fin. |
| 12 | Note : « stocker ces données dans une base de données afin de faciliter l'injection de résultats live ». | Recommandation, pas exigence : les activités sont publiées **directement dans Redpanda** (topic à rétention illimitée = journal de référence, rejouable), puis historisées dans Delta Lake (bronze / silver). C'est l'architecture cible avec la vraie API Strava, et l'injection « live » reste une simple commande. |
| 13 | Les congés réduisent les jours de trajet, mais leurs dates ne figurent pas dans les fichiers RH. | Les jours ouvrés ne déduisent pas les congés ; le seuil de 50 % et le prorata mensuel absorbent une absence ponctuelle. La simulation tient compte des congés (`nb_jours_cp`). |
| 14 | Strava peut contenir des saisies manuelles (sans GPS). | Une activité `manual` de Strava n'est jamais comptée comme trajet domicile-travail ; seule la saisie validée par le RH (hypothèse 3) l'est. |
| 15 | Un salarié disparaît du fichier RH (départ, ou suppression par erreur) : faut-il continuer à lui calculer des avantages ? | Il est conservé en base et dans son historique (rien n'est supprimé, avertissement Soda), mais **exclu de la couche gold** : ni prime ni jours bien-être tant qu'il n'est pas de retour dans le fichier (choix validé). |
| 16 | Le tableau de bord Metabase affichait le prénom et le nom des salariés, ce qui est contraire au principe de minimisation du RGPD pour un usage d'analyse. | **Pseudonymisation** : en aval de la base source, le salarié n'est identifié que par son ID (matricule) ; nom et prénom restent dans `sport_source.rh` et dans le message Slack de félicitations. Les RH font le lien avec le SIRH si nécessaire. |

## 3. Qualité des données reçues

- **RH** : 161 salariés, 11 colonnes, aucune valeur nulle, ID uniques et identiques dans les deux fichiers. Embauches de 2020-03 à 2025-03 → tous présents sur les 12 derniers mois.
- **Sport** : 66 salariés sans sport déclaré ; faute de frappe « Runing » (18 lignes) ; 15 sports distincts.
- **Moyens de déplacement** : casse hétérogène (« véhicule thermique/électrique », « Marche/running »).
- **Adresses** : 15 sans numéro, 1 sans code postal (« Av. de la Mer, Montpellier »), abréviations tronquées (« Rue du Ctre », « Rue du N »), codes postaux erronés (34000 Frontignan → 34110, 34970 Saint-Clément-de-Rivière → 34980, 34880 La Grande-Motte → 34280), 2 adresses partagées.
- **Ordre de grandeur** : 68 salariés déclarent marche/vélo → prime max ≈ 172 k€ avant contrôle des distances.

## 4. Contraintes issues de la note de cadrage

1. Base de données sécurisée (données RH sensibles).
2. Génération automatique d'un historique de 12 mois, plusieurs milliers de lignes, métadonnées :
   `ID ; ID salarié ; date de début ; type ; distance (m, vide si non pertinent) ; date de fin ; commentaire`.
3. Tests de cohérence documentés (Great Expectations ou Soda) : distances ≥ 0, dates valides…
4. Pipeline ETL.
5. Monitoring : volumétrie et état d'exécution du pipeline.
6. Restitution BI : coût des solutions, jours supplémentaires, pratique sportive.
7. Contrôle domicile → 1362 Av. des Platanes, 34970 Lattes : marche/running ≤ 15 km, vélo/trottinette/autres ≤ 25 km ; remonter les anomalies.
8. Paramètres non figés (taux, seuils…).
9. Code sur GitHub avec un README détaillé.

## 5. Constats issus du POC

- **Aucune déclaration de trajet incohérente** avec les seuils de la note (15 / 25 km) : la distance réelle (itinéraire OSRM) va de 0,1 à 4,3 km pour la marche et de 2,3 à 18,6 km pour le vélo. Le contrôle fonctionne : avec un seuil vélo à 15 km, 6 salariés seraient signalés.
- **13 adresses géocodées avec un score faible** (adresses tronquées ou sans numéro) : avertissement qualité, à faire vérifier par les RH.
- **Coût annuel estimé** : voir README §7 (la prime dépend désormais des trajets réellement enregistrés : prorata des mois conformes).
- **Synchronisation RH** : la version précédente ajoutait une ligne de contrôle de trajet à chaque chargement (748 lignes identiques consécutives) ; la synchronisation n'en ajoute plus que si le résultat change. Le contrôle Soda correspondant (lignes identiques consécutives) est aujourd'hui à 0.
- **Audit de robustesse** (failles pouvant fausser les chiffres des RH ou empêcher une reprise) :
  - la couche gold était réécrite table par table, si bien que Metabase pouvait afficher une table vide ou mélanger deux versions. Elle est désormais contrôlée dans `gold_staging`, puis publiée en une seule transaction ;
  - des données RH refusées par les contrôles pouvaient atteindre la gold : les référentiels ne sont plus publiés qu'après `test_rh` ;
  - une panne d'une nuit du calcul d'itinéraire faisait perdre la prime : la dernière distance valide est conservée ;
  - le provisioning Metabase supprimait les questions ajoutées par les RH : il met maintenant à jour sur place ;
  - Redpanda pouvait perdre des activités déjà acquittées en cas de coupure : `write.caching=false` ;
  - **aucune sauvegarde** de PostgreSQL : paramètres modifiés, historique RH, consentements Strava, historique des KPI et comptes Metabase auraient été perdus. Une sauvegarde est désormais faite chaque nuit, relue et vérifiée, et la restauration a été testée. Un piège a été découvert à cette occasion : un `pg_dump` plus récent que le serveur produit des fichiers que le serveur ne sait pas relire.
