"""Calendrier des jours ouvrés (règle des 50 % de trajets sportifs dans le mois)."""
from datetime import date

from sportdata.calendrier import est_jour_ouvre, jours_feries, jours_ouvres, mois_complets


def test_onze_jours_feries_2026():
    assert jours_feries(2026) == {
        date(2026, 1, 1), date(2026, 4, 6), date(2026, 5, 1), date(2026, 5, 8), date(2026, 5, 14),
        date(2026, 5, 25), date(2026, 7, 14), date(2026, 8, 15), date(2026, 11, 1), date(2026, 11, 11),
        date(2026, 12, 25)}


def test_feries_mobiles_2025():
    feries = jours_feries(2025)
    assert {date(2025, 4, 21), date(2025, 5, 29), date(2025, 6, 9)} <= feries     # Pâques, Ascension, Pentecôte
    assert len(feries) == 11


def test_jours_ouvres_mai_2026_hors_weekends_et_feries():
    jours = jours_ouvres(2026, 5)
    assert len(jours) == 17                       # 21 jours de semaine - 4 fériés (1, 8, 14, 25 mai)
    assert date(2026, 5, 1) not in jours and date(2026, 5, 4) in jours
    assert all(d.weekday() < 5 for d in jours)


def test_est_jour_ouvre():
    assert est_jour_ouvre(date(2026, 11, 12))     # jeudi
    assert not est_jour_ouvre(date(2026, 11, 11))  # Armistice
    assert not est_jour_ouvre(date(2026, 11, 14))  # samedi


def test_mois_complets_precedant_la_date_de_reference():
    mois = mois_complets(date(2026, 11, 4))
    assert len(mois) == 12
    assert mois[0] == date(2025, 11, 1) and mois[-1] == date(2026, 10, 1)


def test_mois_complets_en_janvier():
    assert mois_complets(date(2026, 1, 31), 2) == [date(2025, 11, 1), date(2025, 12, 1)]
