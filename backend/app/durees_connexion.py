# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Durees reglables de connexion (lot 2 : A7-A10, A28), stockees dans la table `settings`.

Chaque borne haute est volontairement prudente pour la securite (un lien ou une fenetre trop longue elargit l'exposition).
En cas de valeur absente, illisible ou hors bornes en base, la lecture revient toujours au defaut (jamais plus long que le
defaut pour un lien ou un acces, jamais d'erreur 500).
"""
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import inspect as sa_inspect, select as sa_select
from sqlmodel import Session

from . import appsettings

CLES = {
    "reset_mdp_min": "auth_reset_ttl_min",
    "portail_activation_heures": "portail_activation_heures",
    "premiere_liaison_autorisation_jours": "premiere_liaison_autorisation_jours",
    "premiere_liaison_initiale_jours": "premiere_liaison_initiale_jours",
    "sso_secret_alerte_jours": "sso_secret_alerte_jours",
}

# (defaut, minimum, maximum)
BORNES = {
    "reset_mdp_min": (30, 5, 60),
    "portail_activation_heures": (72, 24, 168),
    "premiere_liaison_autorisation_jours": (7, 1, 30),
    "premiere_liaison_initiale_jours": (90, 7, 180),
    "sso_secret_alerte_jours": (30, 7, 90),
}

UNITES = {
    "reset_mdp_min": "min",
    "portail_activation_heures": "h",
    "premiere_liaison_autorisation_jours": "j",
    "premiere_liaison_initiale_jours": "j",
    "sso_secret_alerte_jours": "j",
}

def _lire_champ(session: Session, champ: str) -> int:
    defaut, mini, maxi = BORNES[champ]
    return appsettings.lire_entier(
        appsettings.get(session, CLES[champ]),
        defaut,
        mini,
        maxi,
        illisible=defaut,
    )


def reset_mdp_min(session: Session) -> int:
    return _lire_champ(session, "reset_mdp_min")


def portail_activation_heures(session: Session) -> int:
    return _lire_champ(session, "portail_activation_heures")


def premiere_liaison_autorisation_jours(session: Session) -> int:
    return _lire_champ(session, "premiere_liaison_autorisation_jours")


def premiere_liaison_initiale_jours(session: Session) -> int:
    return _lire_champ(session, "premiere_liaison_initiale_jours")


def sso_secret_alerte_jours(session: Session) -> int:
    return _lire_champ(session, "sso_secret_alerte_jours")


def premiere_liaison_initiale_jours_connexion(connexion) -> int:
    """Lecture depuis une connexion SQLAlchemy brute (default de colonne et hook before_update dans models.py)."""
    defaut, mini, maxi = BORNES["premiere_liaison_initiale_jours"]
    if connexion is None:
        return defaut
    from .models import Setting

    # Certains tests unitaires SQLite ne creent que les tables User/Account sans Setting : controle explicite sans
    # avaler aucune SQLAlchemyError (qui laisserait une transaction PostgreSQL abandonnee).
    if getattr(getattr(connexion, "dialect", None), "name", None) == "sqlite":
        if not sa_inspect(connexion).has_table(Setting.__tablename__):
            return defaut

    raw = connexion.execute(
        sa_select(Setting.value).where(Setting.key == CLES["premiere_liaison_initiale_jours"])
    ).scalar_one_or_none()
    return appsettings.lire_entier(raw, defaut, mini, maxi, illisible=defaut)


def lire(session: Session) -> dict[str, int]:
    return {champ: _lire_champ(session, champ) for champ in BORNES}


class DureesConnexionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reset_mdp_min: StrictInt | None = Field(
        default=None,
        ge=BORNES["reset_mdp_min"][1],
        le=BORNES["reset_mdp_min"][2],
    )
    portail_activation_heures: StrictInt | None = Field(
        default=None,
        ge=BORNES["portail_activation_heures"][1],
        le=BORNES["portail_activation_heures"][2],
    )
    premiere_liaison_autorisation_jours: StrictInt | None = Field(
        default=None,
        ge=BORNES["premiere_liaison_autorisation_jours"][1],
        le=BORNES["premiere_liaison_autorisation_jours"][2],
    )
    premiere_liaison_initiale_jours: StrictInt | None = Field(
        default=None,
        ge=BORNES["premiere_liaison_initiale_jours"][1],
        le=BORNES["premiere_liaison_initiale_jours"][2],
    )
    sso_secret_alerte_jours: StrictInt | None = Field(
        default=None,
        ge=BORNES["sso_secret_alerte_jours"][1],
        le=BORNES["sso_secret_alerte_jours"][2],
    )


def appliquer(session: Session, data: DureesConnexionIn) -> tuple[dict[str, int], dict[str, int], str]:
    """Enregistre uniquement les durees fournies et renvoie (avant, apres, detail_audit)."""
    appsettings.verrouiller(session, tuple(sorted(CLES.values())))
    avant = lire(session)
    modifications = data.model_dump(exclude_none=True)
    for champ, valeur in modifications.items():
        appsettings.put(session, CLES[champ], str(valeur))
    apres = {**avant, **modifications}
    changements = [
        f"{champ} {avant[champ]} -> {apres[champ]} {UNITES[champ]}"
        for champ in BORNES
        if avant[champ] != apres[champ]
    ]
    return avant, apres, ", ".join(changements)
