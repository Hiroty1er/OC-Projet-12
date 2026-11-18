"""Paramètres métier (table param.parametre) : typage, validation, version.

Les paramètres ne sont pas figés (note de cadrage §2) : ils sont stockés en
base et relus à chaque recalcul. Leur empreinte (`version`) est enregistrée
avec les indicateurs pour tracer l'historique.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

TRUE_VALUES = {"true", "1", "oui", "yes"}


@dataclass(frozen=True)
class Params:
    taux_prime: float
    nb_jours_bien_etre: int
    min_activites_bien_etre: int
    max_km_marche: float
    max_km_velo: float
    jours_ouvres_annuels: int
    exclure_anomalies_prime: bool
    adresse_entreprise: str
    taux_min_jours_trajet: float

    @classmethod
    def from_mapping(cls, m: dict[str, str]) -> "Params":
        p = cls(
            taux_prime=float(m["taux_prime"]),
            nb_jours_bien_etre=int(m["nb_jours_bien_etre"]),
            min_activites_bien_etre=int(m["min_activites_bien_etre"]),
            max_km_marche=float(m["max_km_marche"]),
            max_km_velo=float(m["max_km_velo"]),
            jours_ouvres_annuels=int(m["jours_ouvres_annuels"]),
            exclure_anomalies_prime=str(m["exclure_anomalies_prime"]).strip().lower() in TRUE_VALUES,
            adresse_entreprise=str(m["adresse_entreprise"]),
            taux_min_jours_trajet=float(m["taux_min_jours_trajet"]),
        )
        p._validate()
        return p

    def _validate(self) -> None:
        if not 0 <= self.taux_prime <= 1:
            raise ValueError("taux_prime doit être compris entre 0 et 1")
        if self.nb_jours_bien_etre < 0 or self.min_activites_bien_etre < 0:
            raise ValueError("les nombres de jours / d'activités doivent être positifs")
        if self.max_km_marche <= 0 or self.max_km_velo <= 0:
            raise ValueError("les distances maximales doivent être > 0")
        if self.jours_ouvres_annuels <= 0:
            raise ValueError("jours_ouvres_annuels doit être > 0")
        if not 0 <= self.taux_min_jours_trajet <= 1:
            raise ValueError("taux_min_jours_trajet doit être compris entre 0 et 1")

    def as_mapping(self) -> dict[str, str]:
        return {k: (str(v).lower() if isinstance(v, bool) else str(v)) for k, v in asdict(self).items()}

    @property
    def version(self) -> str:
        payload = json.dumps(self.as_mapping(), sort_keys=True).encode()
        return hashlib.sha256(payload).hexdigest()[:12]


def load_params(conn) -> Params:
    """Charge les valeurs en vigueur depuis la vue param.parametre_courant."""
    rows = conn.execute("SELECT cle, valeur FROM param.parametre_courant").fetchall()
    return Params.from_mapping(dict(rows))
