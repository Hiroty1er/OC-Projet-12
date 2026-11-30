"""Synchronisation nocturne des fichiers RH / Sport : ajout seul (append), sans doublon, rien n'est supprimé."""
from datetime import date

import pytest

from sportdata.rh.loader import decide_trajet, empreinte, merge_sport, plan_sync


def rec(id_, **kw):
    r = {"id_salarie": id_, "nom": "Dupont", "prenom": "Ana", "date_naissance": date(1990, 1, 2),
         "business_unit": "R&D", "date_embauche": date(2020, 3, 1), "salaire_brut": 40000, "type_contrat": "CDI",
         "nb_jours_cp": 25, "adresse_domicile": "1 rue X, 34000 Montpellier", "moyen_deplacement": "Marche/running",
         "sport_declare": "Tennis"}
    r.update(kw)
    return r


# ------------------------------------------------------------------ empreinte
def test_empreinte_stable_et_sensible_a_chaque_valeur_metier():
    assert empreinte(rec(1)) == empreinte(rec(1))
    for change in ({"adresse_domicile": "2 rue Y"}, {"moyen_deplacement": "Transports en commun"},
                   {"sport_declare": None}, {"salaire_brut": 41000}, {"date_embauche": date(2021, 3, 1)}):
        assert empreinte(rec(1, **change)) != empreinte(rec(1)), change


def test_empreinte_ignore_les_colonnes_techniques():
    assert empreinte(rec(1)) == empreinte(dict(rec(1), vu_le="2026-11-14", present_dans_fichier=True))


# ------------------------------------------------------------- fichier Sport
def test_salarie_absent_du_fichier_sport_garde_son_sport():
    records = [rec(1, sport_declare=None), rec(2, sport_declare=None), rec(3, sport_declare=None)]
    out = merge_sport(records, ids_sport={2, 3}, current_sport={1: "Escalade", 2: "Tennis"})
    sports = {r["id_salarie"]: r["sport_declare"] for r in out}
    assert sports[1] == "Escalade"     # ligne supprimée du fichier Sport : sport conservé
    assert sports[2] is None           # ligne présente avec une cellule vide : plus de sport déclaré
    assert sports[3] is None


# ------------------------------------------------------------------ plan
def test_plan_sync_nouveaux_modifies_inchanges_absents():
    current = {1: empreinte(rec(1)), 2: empreinte(rec(2)), 4: "ancienne"}
    plan = plan_sync([rec(1), rec(2, moyen_deplacement="Vélo/Trottinette/Autres"), rec(3)], current,
                     existing_ids={1, 2, 4, 5})
    assert [r["id_salarie"] for r in plan["nouveaux"]] == [3]
    assert [r["id_salarie"] for r in plan["modifies"]] == [2]
    assert plan["inchanges"] == [1]
    assert plan["absents"] == [4, 5]          # conservés en base, signalés


def test_plan_sync_rejoue_ne_produit_rien():
    records = [rec(1), rec(2)]
    current = {r["id_salarie"]: empreinte(r) for r in records}
    plan = plan_sync(records, current, existing_ids={1, 2})
    assert plan["nouveaux"] == plan["modifies"] == plan["absents"] == []
    assert plan["inchanges"] == [1, 2]


def test_plan_sync_salarie_sans_historique_est_versionne():
    # base existante créée avant l'historique : la première synchronisation crée la version initiale
    plan = plan_sync([rec(1)], {}, existing_ids={1})
    assert [r["id_salarie"] for r in plan["modifies"]] == [1] and plan["nouveaux"] == []


# ----------------------------------------------------- contrôle des trajets
PREV_OK = ("osrm", 3.0, "1 rue X", 15.0, "conforme")


def test_trajet_inchange_aucune_nouvelle_ligne(params):
    assert decide_trajet("Marche/running", "1 rue X", PREV_OK, params, "osrm") == ("aucune", "conforme")


def test_trajet_reevalue_si_le_seuil_change(params):
    p = params.__class__.from_mapping({**params.as_mapping(), "max_km_marche": "2"})
    assert decide_trajet("Marche/running", "1 rue X", PREV_OK, p, "osrm") == ("reutiliser", "anomalie")


@pytest.mark.parametrize("address, provider, prev", [
    ("2 rue Y", "osrm", PREV_OK),                                    # déménagement
    ("1 rue X", "google", PREV_OK),                                  # changement de fournisseur
    ("1 rue X", "osrm", None),                                       # premier contrôle
    ("1 rue X", "osrm", ("osrm", None, "1 rue X", 15.0, "erreur")),   # nouvel essai après une erreur
])
def test_trajet_a_calculer(params, address, provider, prev):
    assert decide_trajet("Marche/running", address, prev, params, provider) == ("calculer", None)


def test_non_concerne_une_seule_fois(params):
    car = "Véhicule thermique/électrique"
    assert decide_trajet(car, "1 rue X", None, params, "osrm") == ("inserer_non_concerne", "non_concerne")
    assert decide_trajet(car, "1 rue X", ("aucun", None, None, None, "non_concerne"), params, "osrm") == \
        ("aucune", "non_concerne")
    # passage du vélo à la voiture : le dernier statut ne doit pas rester « conforme »
    assert decide_trajet(car, "1 rue X", PREV_OK, params, "osrm") == ("inserer_non_concerne", "non_concerne")


def test_salaries_absents_du_fichier_exclus_du_referentiel_publie():
    # un salarié retiré du fichier RH (parti) reste en base mais ne touche plus de prime
    from sportdata.rh.loader import REFERENTIEL_SALARIES_SQL
    assert "WHERE s.present_dans_fichier" in REFERENTIEL_SALARIES_SQL


def test_chargement_rh_ne_publie_pas_les_referentiels():
    # write-audit-publish : rh_loader écrit en base ; la publication MinIO est une étape distincte, après test_rh
    import inspect
    from sportdata.rh import loader
    assert "put_parquet" not in inspect.getsource(loader._load)
    assert "put_parquet" in inspect.getsource(loader.publish_referentiels)


# ------------------------------------- panne passagère du calcul de distance (BAN / OSRM)
class TrajetConn:
    """Connexion simulée : dernier contrôle connu de chaque salarié, journal des insertions."""

    def __init__(self, last_rows):
        self.last_rows, self.inserts = last_rows, []

    def execute(self, sql, params=None):
        if sql.startswith("SELECT DISTINCT ON"):
            rows = self.last_rows

            class Cur:
                def fetchall(self):
                    return rows
            return Cur()
        self.inserts.append((sql, params))


class Provider:
    def __init__(self, result=None):
        self.result = result

    def route(self, *args):
        from sportdata.geo.providers import RoutingError
        if self.result is None:
            raise RoutingError("BAN / OSRM indisponibles")
        return self.result


def _df(address="1 rue X"):
    import pandas as pd
    return pd.DataFrame([{"id_salarie": 1, "moyen_deplacement": "Marche/running", "adresse_domicile": address}])


def test_panne_du_fournisseur_conserve_la_derniere_distance_valide(params, monkeypatch):
    # une indisponibilité d'une nuit ne doit pas faire perdre la prime (statut « erreur »)
    from sportdata.rh import loader
    monkeypatch.setattr(loader.time, "sleep", lambda s: None)
    conn = TrajetConn([(1, "haversine", 3.0, "1 rue X", 15.0, "conforme")])   # repli de la veille
    stats = loader.validate_trajets(conn, _df(), params, Provider(), "osrm")
    assert conn.inserts == [] and stats["erreur"] == 0
    assert stats["conserves"] == 1 and stats["conforme"] == 1


def test_panne_apres_demenagement_reste_une_erreur(params, monkeypatch):
    from sportdata.rh import loader
    monkeypatch.setattr(loader.time, "sleep", lambda s: None)
    conn = TrajetConn([(1, "osrm", 3.0, "ancienne adresse", 15.0, "conforme")])
    stats = loader.validate_trajets(conn, _df("2 rue Y"), params, Provider(), "osrm")
    assert stats["erreur"] == 1 and "'erreur'" in conn.inserts[0][0]


def test_repli_a_vol_d_oiseau_est_trace(params, monkeypatch):
    from sportdata.geo.providers import RouteResult
    from sportdata.rh import loader
    monkeypatch.setattr(loader.time, "sleep", lambda s: None)
    conn = TrajetConn([])
    stats = loader.validate_trajets(conn, _df(), params, Provider(RouteResult(4.0, None, "haversine")), "osrm")
    assert stats["repli"] == 1 and conn.inserts[0][1][6] == "haversine"


def test_referentiel_publie_pseudonymise():
    from sportdata.rh.loader import REFERENTIEL_SALARIES_SQL
    assert "s.nom" not in REFERENTIEL_SALARIES_SQL and "s.prenom" not in REFERENTIEL_SALARIES_SQL
    assert "s.id_salarie" in REFERENTIEL_SALARIES_SQL
