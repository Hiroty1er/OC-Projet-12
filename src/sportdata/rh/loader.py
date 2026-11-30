"""Chargement / synchronisation des référentiels RH / Sport et contrôle des trajets domicile-travail.

Exécuté à l'initialisation puis chaque nuit (SYNC_TIME, 4 h 00) par sportdata-init,
pour prendre en compte les modifications des fichiers Excel faites par le service RH.

1. lecture + nettoyage des fichiers Excel (sportdata.rh.cleaning) ; un fichier
   invalide (ID dupliqué, sport inconnu…) fait échouer l'étape sans rien écrire ;
2. synchronisation en ajout seul (aucune suppression, aucun doublon) :
   - rh.salarie_historique reçoit une nouvelle version d'un salarié seulement si
     son contenu (empreinte) a changé ; rh.salarie porte la version courante ;
   - un salarié absent du fichier RH est conservé (present_dans_fichier = false,
     signalé par Soda) ; un salarié absent du fichier Sport garde son sport ;
   - verrou consultatif PostgreSQL : deux synchronisations ne peuvent pas se chevaucher ;
3. calcul de la distance domicile -> entreprise pour les moyens de transport
   sportifs (BAN + OSRM ; résultat historisé dans rh.validation_trajet, recalculé
   seulement si l'adresse ou le fournisseur change, nouvelle ligne seulement si
   le résultat change) ;
4. étape distincte publication_referentiels, APRÈS test_rh : référentiels « entreprise »
   et « sportif » en Parquet sur MinIO (sans adresse ni date de naissance), limités aux
   salariés présents dans le dernier fichier RH.

Usage : python -m sportdata.rh.loader
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Iterable, Optional

import pandas as pd

from sportdata.geo.providers import RoutingError, get_provider, mode_for_moyen
from sportdata.geo.validation import evaluate_trajet, seuil_km
from sportdata.params import load_params
from sportdata.rh.cleaning import CLEAN_COLUMNS, MOYENS, SPORTS, address_quality_issues, clean_rh

log = logging.getLogger(__name__)
SYNC_LOCK_KEY = 1204_2026          # pg_advisory_lock : une seule synchronisation RH à la fois


def read_sources(raw_dir: Path) -> tuple[pd.DataFrame, set]:
    """Fichiers RH + Sport nettoyés, et identifiants présents dans le fichier Sport."""
    sport = pd.read_excel(raw_dir / "donnees_sportives.xlsx")
    df = clean_rh(pd.read_excel(raw_dir / "donnees_rh.xlsx"), sport)
    return df, {int(i) for i in sport["ID salarié"]}


# ------------------------------------------------------------- synchronisation
def _norm(value):
    if value is None or (isinstance(value, float) and value != value):
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "item"):           # numpy -> python
        return value.item()
    return value


def empreinte(record: dict) -> str:
    """Empreinte des seules valeurs métier d'un salarié (sert à détecter une modification)."""
    payload = {c: _norm(record.get(c)) for c in CLEAN_COLUMNS}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def merge_sport(records: list[dict], ids_sport: set, current_sport: dict) -> list[dict]:
    """Un salarié absent du fichier Sport (ligne supprimée) garde le sport connu en base ;
    seule une cellule vide dans le fichier signifie « aucun sport »."""
    out = []
    for r in records:
        r = dict(r)
        if r["id_salarie"] not in ids_sport:
            r["sport_declare"] = current_sport.get(r["id_salarie"])
        out.append(r)
    return out


def plan_sync(records: list[dict], current: dict, existing_ids: Iterable[int]) -> dict:
    """Classe les lignes du fichier : nouveaux salariés, modifiés (nouvelle version), inchangés,
    et salariés en base absents du fichier (conservés, signalés)."""
    existing = set(existing_ids)
    plan = {"nouveaux": [], "modifies": [], "inchanges": [], "absents": []}
    seen = set()
    for r in records:
        i = r["id_salarie"]
        seen.add(i)
        if i not in existing:
            plan["nouveaux"].append(r)
        elif current.get(i) != empreinte(r):
            plan["modifies"].append(r)
        else:
            plan["inchanges"].append(i)
    plan["absents"] = sorted(existing - seen)
    return plan


def upsert_referentials(conn, df: pd.DataFrame) -> None:
    with conn.cursor() as cur:
        for bu in sorted(df["business_unit"].unique()):
            cur.execute("INSERT INTO ref.business_unit (libelle) VALUES (%s) ON CONFLICT (libelle) DO NOTHING", (bu,))
        for ct in sorted(df["type_contrat"].unique()):
            cur.execute("INSERT INTO ref.type_contrat (libelle) VALUES (%s) ON CONFLICT (libelle) DO NOTHING", (ct,))
        for moyen, (sportif, cat) in MOYENS.items():
            cur.execute("INSERT INTO ref.moyen_deplacement (libelle, est_sportif, categorie_distance) "
                        "VALUES (%s, %s, %s) ON CONFLICT (libelle) DO UPDATE SET est_sportif = EXCLUDED.est_sportif, "
                        "categorie_distance = EXCLUDED.categorie_distance", (moyen, sportif, cat))
        for sport, avec_distance in SPORTS.items():
            cur.execute("INSERT INTO ref.sport (libelle, avec_distance) VALUES (%s, %s) ON CONFLICT (libelle) "
                        "DO UPDATE SET avec_distance = EXCLUDED.avec_distance", (sport, avec_distance))


def _records(df: pd.DataFrame) -> list[dict]:
    records = df.astype(object).where(df.notna(), None).to_dict("records")
    for r in records:
        r["id_salarie"] = int(r["id_salarie"])
    return records


def sync_salaries(conn, df: pd.DataFrame, ids_sport: set) -> dict:
    """Synchronisation append-only de rh.salarie / rh.salarie_historique. Renvoie les compteurs."""
    ids = {t: dict(conn.execute(f"SELECT libelle, {pk} FROM ref.{t}").fetchall()) for t, pk in (
        ("business_unit", "id_bu"), ("type_contrat", "id_contrat"), ("moyen_deplacement", "id_moyen"),
        ("sport", "id_sport"))}
    current_sport = dict(conn.execute(
        "SELECT s.id_salarie, sp.libelle FROM rh.salarie s JOIN ref.sport sp ON sp.id_sport = s.id_sport_declare"
    ).fetchall())
    existing_ids = [r[0] for r in conn.execute("SELECT id_salarie FROM rh.salarie").fetchall()]
    current = dict(conn.execute(
        "SELECT DISTINCT ON (id_salarie) id_salarie, empreinte FROM rh.salarie_historique "
        "ORDER BY id_salarie, id_version DESC").fetchall())
    records = merge_sport(_records(df), ids_sport, current_sport)
    plan = plan_sync(records, current, existing_ids)
    with conn.cursor() as cur:
        for r in plan["nouveaux"] + plan["modifies"]:
            cur.execute(
                """INSERT INTO rh.salarie (id_salarie, nom, prenom, date_naissance, date_embauche, salaire_brut,
                       nb_jours_cp, adresse_domicile, id_bu, id_contrat, id_moyen, id_sport_declare)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (id_salarie) DO UPDATE SET nom=EXCLUDED.nom, prenom=EXCLUDED.prenom,
                       date_naissance=EXCLUDED.date_naissance, date_embauche=EXCLUDED.date_embauche,
                       salaire_brut=EXCLUDED.salaire_brut, nb_jours_cp=EXCLUDED.nb_jours_cp,
                       adresse_domicile=EXCLUDED.adresse_domicile, id_bu=EXCLUDED.id_bu,
                       id_contrat=EXCLUDED.id_contrat, id_moyen=EXCLUDED.id_moyen,
                       id_sport_declare=EXCLUDED.id_sport_declare, updated_at=now()""",
                (r["id_salarie"], r["nom"], r["prenom"], r["date_naissance"], r["date_embauche"],
                 int(r["salaire_brut"]), int(r["nb_jours_cp"]), r["adresse_domicile"],
                 ids["business_unit"][r["business_unit"]], ids["type_contrat"][r["type_contrat"]],
                 ids["moyen_deplacement"][r["moyen_deplacement"]], ids["sport"].get(r["sport_declare"])))
            cur.execute(
                """INSERT INTO rh.salarie_historique (id_salarie, nom, prenom, date_naissance, date_embauche,
                       salaire_brut, nb_jours_cp, adresse_domicile, business_unit, type_contrat,
                       moyen_deplacement, sport_declare, empreinte)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (r["id_salarie"], r["nom"], r["prenom"], r["date_naissance"], r["date_embauche"],
                 int(r["salaire_brut"]), int(r["nb_jours_cp"]), r["adresse_domicile"], r["business_unit"],
                 r["type_contrat"], r["moyen_deplacement"], r["sport_declare"], empreinte(r)))
        present = [r["id_salarie"] for r in records]
        cur.execute("UPDATE rh.salarie SET present_dans_fichier = true, vu_le = now() WHERE id_salarie = ANY(%s)",
                    (present,))
        cur.execute("UPDATE rh.salarie SET present_dans_fichier = false WHERE id_salarie = ANY(%s)",
                    (plan["absents"],))
    if plan["absents"]:
        log.warning("%s salarié(s) absent(s) du fichier RH, conservé(s) en base : %s (à vérifier par les RH)",
                    len(plan["absents"]), plan["absents"])
    return {"nouveaux": len(plan["nouveaux"]), "modifies": len(plan["modifies"]),
            "inchanges": len(plan["inchanges"]), "absents": len(plan["absents"])}


def decide_trajet(moyen: str, address: str, prev: Optional[tuple], params, provider_name: str) -> tuple:
    """Action sur rh.validation_trajet pour un salarié. prev = dernier contrôle
    (provider, distance_km, adresse_source, seuil_km, statut) ou None.

    - « aucune » : résultat inchangé, aucune ligne ajoutée (pas de doublon chaque nuit) ;
    - « inserer_non_concerne » : moyen non sportif (et dernier statut différent) ;
    - « reutiliser » : distance connue, mais seuil ou statut changé -> nouvelle ligne ;
    - « calculer » : nouvelle adresse, nouveau fournisseur, premier contrôle ou erreur précédente."""
    seuil = seuil_km(moyen, params)
    if seuil is None:
        if prev is not None and prev[4] == "non_concerne":
            return "aucune", "non_concerne"
        return "inserer_non_concerne", "non_concerne"
    if prev and prev[0] == provider_name and prev[1] is not None and prev[2] == address:
        statut = evaluate_trajet(moyen, prev[1], params)
        if prev[3] == seuil and prev[4] == statut:
            return "aucune", statut
        return "reutiliser", statut
    return "calculer", None


def validate_trajets(conn, df: pd.DataFrame, params, provider, provider_name: str) -> dict:
    """Calcule (ou réutilise) la distance des salariés déclarant un trajet sportif ; n'ajoute une ligne
    à rh.validation_trajet que si le résultat change."""
    stats = {"calcules": 0, "reutilises": 0, "inchanges": 0, "anomalie": 0, "conforme": 0, "erreur": 0,
             "non_concerne": 0, "conserves": 0, "repli": 0}
    last = {r[0]: r[1:] for r in conn.execute(
        "SELECT DISTINCT ON (id_salarie) id_salarie, provider, distance_km, adresse_source, seuil_km, statut "
        "FROM rh.validation_trajet ORDER BY id_salarie, date_calcul DESC, id_validation DESC").fetchall()}
    for r in df.to_dict("records"):
        moyen, emp, address = r["moyen_deplacement"], int(r["id_salarie"]), r["adresse_domicile"]
        prev = last.get(emp)
        action, statut = decide_trajet(moyen, address, prev, params, provider_name)
        seuil = seuil_km(moyen, params)
        if action == "aucune":
            stats["inchanges"] += 1
        elif action == "inserer_non_concerne":
            conn.execute("INSERT INTO rh.validation_trajet (id_salarie, provider, statut) "
                         "VALUES (%s, 'aucun', 'non_concerne')", (emp,))
        elif action == "reutiliser":
            stats["reutilises"] += 1
            conn.execute("INSERT INTO rh.validation_trajet (id_salarie, adresse_source, distance_km, provider, "
                         "seuil_km, statut) VALUES (%s, %s, %s, %s, %s, %s)",
                         (emp, address, prev[1], provider_name, seuil, statut))
        else:
            try:
                res = provider.route(address, params.adresse_entreprise, mode_for_moyen(moyen))
                statut = evaluate_trajet(moyen, res.distance_km, params)
                conn.execute(
                    "INSERT INTO rh.validation_trajet (id_salarie, adresse_source, adresse_geocodee, score_geocodage, "
                    "distance_km, duree_s, provider, seuil_km, statut) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (emp, address, res.adresse_geocodee, res.score_geocodage, round(res.distance_km, 3), res.duree_s,
                     res.provider, seuil, statut))
                stats["calcules"] += 1
                if res.provider != provider_name:
                    # repli (ex. : distance à vol d'oiseau, plus courte) : tracé, recalculé la nuit suivante
                    stats["repli"] += 1
                    log.warning("salarié %s : distance obtenue par repli sur %s (%s indisponible)",
                                emp, res.provider, provider_name)
                time.sleep(0.3)   # usage raisonnable du serveur OSRM public
            except RoutingError as exc:
                if prev is not None and prev[1] is not None and prev[2] == address:
                    # panne passagère : la dernière distance valide pour la même adresse est conservée
                    # (sinon le statut « erreur » ferait perdre la prime jusqu'à la nuit suivante)
                    statut = evaluate_trajet(moyen, prev[1], params)
                    stats["conserves"] += 1
                    log.warning("salarié %s : distance non recalculable (%s), dernière distance conservée "
                                "(%.1f km, %s)", emp, exc, prev[1], prev[0])
                    if prev[3] != seuil or prev[4] != statut:
                        conn.execute("INSERT INTO rh.validation_trajet (id_salarie, adresse_source, distance_km, "
                                     "provider, seuil_km, statut) VALUES (%s, %s, %s, %s, %s, %s)",
                                     (emp, address, prev[1], prev[0], seuil, statut))
                    stats[statut] += 1
                    continue
                log.error("salarié %s : distance non calculable (%s)", emp, exc)
                statut = "erreur"
                same_error = prev is not None and prev[4] == "erreur" and prev[2] == address \
                    and prev[0] == provider_name
                if not same_error:      # pas de nouvelle ligne identique à chaque nuit
                    conn.execute("INSERT INTO rh.validation_trajet (id_salarie, adresse_source, provider, seuil_km, "
                                 "statut) VALUES (%s, %s, %s, %s, 'erreur')", (emp, address, provider_name, seuil))
        stats[statut] += 1
    return stats


# Salariés publiés pour Spark, pseudonymisés (identifiés par leur seul ID : ni nom ni prénom en aval de la
# base source) ; seuls ceux présents dans le dernier fichier RH (un salarié parti
# reste en base et dans l'historique, mais ne perçoit plus d'avantage dans la couche gold)
REFERENTIEL_SALARIES_SQL = """
    SELECT s.id_salarie, bu.libelle AS business_unit, c.libelle AS type_contrat,
           m.libelle AS moyen_deplacement, m.est_sportif, m.categorie_distance,
           sp.libelle AS sport_declare, s.salaire_brut, v.distance_km
    FROM rh.salarie s
    JOIN ref.business_unit bu USING (id_bu) JOIN ref.type_contrat c USING (id_contrat)
    JOIN ref.moyen_deplacement m USING (id_moyen)
    LEFT JOIN ref.sport sp ON sp.id_sport = s.id_sport_declare
    LEFT JOIN LATERAL (SELECT distance_km FROM rh.validation_trajet vt WHERE vt.id_salarie = s.id_salarie
                       ORDER BY date_calcul DESC, id_validation DESC LIMIT 1) v ON true
    WHERE s.present_dans_fichier
    ORDER BY s.id_salarie"""


def build_referentiels(conn) -> tuple[pd.DataFrame, pd.DataFrame]:
    salaries = pd.DataFrame(conn.execute(REFERENTIEL_SALARIES_SQL).fetchall(),
        columns=["id_salarie", "business_unit", "type_contrat", "moyen_deplacement",
                 "est_sportif", "categorie_distance", "sport_declare", "salaire_brut", "distance_km"])
    salaries = salaries.astype({"id_salarie": "int32", "salaire_brut": "int32", "distance_km": "float64"})
    sports = pd.DataFrame(conn.execute("SELECT id_sport, libelle, avec_distance FROM ref.sport ORDER BY 1").fetchall(),
                          columns=["id_sport", "libelle", "avec_distance"]).astype({"id_sport": "int32"})
    return salaries, sports


def load(ctx) -> dict:
    """Étape rh_loader : chargement RH, contrôle des trajets, publication des référentiels sur MinIO."""
    from sportdata.db import connect

    raw_dir = Path(os.environ.get("RAW_DATA_DIR", "data/raw"))
    provider_name = os.environ.get("DISTANCE_PROVIDER", "osrm")
    df, ids_sport = read_sources(raw_dir)        # fichier invalide : échec avant toute écriture
    with connect("sport_source") as conn:
        # verrou de session : une synchronisation manuelle (--sync) et celle de 4 h ne se chevauchent pas
        conn.execute("SELECT pg_advisory_lock(%s)", (SYNC_LOCK_KEY,))
        conn.commit()
        try:
            return _load(ctx, conn, df, ids_sport, provider_name)
        finally:
            conn.rollback()
            conn.execute("SELECT pg_advisory_unlock(%s)", (SYNC_LOCK_KEY,))
            conn.commit()


def _load(ctx, conn, df: pd.DataFrame, ids_sport: set, provider_name: str) -> dict:
    issues = {int(r["id_salarie"]): address_quality_issues(r["adresse_domicile"]) for r in df.to_dict("records")}
    issues = {k: v for k, v in issues.items() if v}
    upsert_referentials(conn, df)
    sync = sync_salaries(conn, df, ids_sport)
    conn.commit()
    params = load_params(conn)
    provider = get_provider(provider_name, os.environ.get("GOOGLE_MAPS_API_KEY"))
    stats = validate_trajets(conn, df, params, provider, provider_name)
    conn.commit()
    ctx.rows_in, ctx.rows_out = len(df), len(df)
    ctx.details = {"synchronisation": sync, "trajets": stats, "adresses_a_verifier": len(issues),
                   "provider": provider_name}
    log.info("RH synchronisés : %s lignes lues ; %s ; trajets %s ; %s adresses à vérifier",
             len(df), sync, stats, len(issues))
    return stats


def publish_referentiels(ctx) -> None:
    """Étape publication_referentiels (après test_rh) : référentiels « entreprise » et « sportif »
    en Parquet sur MinIO, lus par Spark. Des données RH refusées par test_rh ne sont donc jamais publiées."""
    from sportdata.db import connect
    from sportdata.storage import ensure_buckets, put_parquet
    with connect("sport_source") as conn:
        salaries, sports = build_referentiels(conn)
        absents = conn.execute("SELECT count(*) FROM rh.salarie WHERE NOT present_dans_fichier").fetchone()[0]
    ensure_buckets()
    put_parquet(salaries, "referentiels", "entreprise/salaries.parquet")
    put_parquet(sports, "referentiels", "sportif/sports.parquet")
    put_parquet(salaries[["id_salarie", "sport_declare"]].dropna(), "referentiels", "sportif/pratiques_declarees.parquet")
    ctx.rows_out = len(salaries)
    ctx.details = {"salaries_publies": len(salaries), "absents_exclus": absents, "sports": len(sports)}
    if absents:
        log.warning("%s salarié(s) absent(s) du fichier RH exclu(s) du référentiel (aucun avantage calculé)", absents)


def run() -> dict:
    from sportdata.monitoring.runs import PostgresRecorder, track_run
    with track_run(PostgresRecorder(), "rh_loader") as ctx:
        return load(ctx)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    run()
