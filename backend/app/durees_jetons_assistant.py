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

"""Durees reglables des jetons d'API et de l'assistant (lot 1 : A1-A6), stockees dans `settings`.

En cas de valeur absente, illisible ou hors bornes en base, la lecture revient toujours au defaut (jamais plus long,
jamais d'erreur 500). La coherence A6 <= A5 (duree proposee <= duree maximale d'un jeton) est controlee apres le verrou
de lignes sur l'etat fusionne et garantie en lecture.
"""
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlmodel import Session

from . import appsettings

CLES = {
    "confirmation_validite_min": "assistant_confirmation_validite_min",
    "delegation_duree_max_min": "assistant_delegation_duree_max_min",
    "delegation_fin_visible_min": "assistant_delegation_fin_visible_min",
    "conservation_technique_heures": "assistant_conservation_technique_heures",
    "jeton_duree_max_jours": "jeton_duree_max_jours",
    "jeton_duree_defaut_jours": "jeton_duree_defaut_jours",
    "preparation_signature_validite_heures": "preparation_signature_validite_heures",
}

# (defaut, minimum, maximum)
BORNES = {
    "confirmation_validite_min": (5, 1, 60),
    "delegation_duree_max_min": (30, 5, 240),
    "delegation_fin_visible_min": (10, 1, 60),
    "conservation_technique_heures": (24, 1, 168),
    "jeton_duree_max_jours": (365, 1, 365),
    "jeton_duree_defaut_jours": (90, 1, 365),
    "preparation_signature_validite_heures": (72, 1, 720),
}

UNITES = {
    "confirmation_validite_min": "min",
    "delegation_duree_max_min": "min",
    "delegation_fin_visible_min": "min",
    "conservation_technique_heures": "h",
    "jeton_duree_max_jours": "j",
    "jeton_duree_defaut_jours": "j",
    "preparation_signature_validite_heures": "h",
}

COHERENCE_JETON_MSG = "La durée proposée par défaut ne peut pas dépasser la durée maximale d'un jeton."
CONFLIT_MODIFICATION_MSG = "Les durées des jetons et de l'assistant ont été modifiées entre-temps : réessayez."


def _lire_champ(session: Session, champ: str) -> int:
    defaut, mini, maxi = BORNES[champ]
    return appsettings.lire_entier(
        appsettings.get(session, CLES[champ]),
        defaut,
        mini,
        maxi,
        illisible=defaut,
    )


def confirmation_validite_min(session: Session) -> int:
    return _lire_champ(session, "confirmation_validite_min")


def delegation_duree_max_min(session: Session) -> int:
    return _lire_champ(session, "delegation_duree_max_min")


def delegation_fin_visible_min(session: Session) -> int:
    return _lire_champ(session, "delegation_fin_visible_min")


def conservation_technique_heures(session: Session) -> int:
    return _lire_champ(session, "conservation_technique_heures")


def jeton_duree_max_jours(session: Session) -> int:
    return _lire_champ(session, "jeton_duree_max_jours")


def jeton_duree_defaut_jours(session: Session) -> int:
    return min(_lire_champ(session, "jeton_duree_defaut_jours"), jeton_duree_max_jours(session))


def preparation_signature_validite_heures(session: Session) -> int:
    return _lire_champ(session, "preparation_signature_validite_heures")


def lire(session: Session) -> dict[str, int]:
    valeurs = {champ: _lire_champ(session, champ) for champ in BORNES}
    valeurs["jeton_duree_defaut_jours"] = min(valeurs["jeton_duree_defaut_jours"], valeurs["jeton_duree_max_jours"])
    return valeurs


class DureesJetonsAssistantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_validite_min: StrictInt | None = Field(
        default=None,
        ge=BORNES["confirmation_validite_min"][1],
        le=BORNES["confirmation_validite_min"][2],
    )
    delegation_duree_max_min: StrictInt | None = Field(
        default=None,
        ge=BORNES["delegation_duree_max_min"][1],
        le=BORNES["delegation_duree_max_min"][2],
    )
    delegation_fin_visible_min: StrictInt | None = Field(
        default=None,
        ge=BORNES["delegation_fin_visible_min"][1],
        le=BORNES["delegation_fin_visible_min"][2],
    )
    conservation_technique_heures: StrictInt | None = Field(
        default=None,
        ge=BORNES["conservation_technique_heures"][1],
        le=BORNES["conservation_technique_heures"][2],
    )
    jeton_duree_max_jours: StrictInt | None = Field(
        default=None,
        ge=BORNES["jeton_duree_max_jours"][1],
        le=BORNES["jeton_duree_max_jours"][2],
    )
    jeton_duree_defaut_jours: StrictInt | None = Field(
        default=None,
        ge=BORNES["jeton_duree_defaut_jours"][1],
        le=BORNES["jeton_duree_defaut_jours"][2],
    )
    preparation_signature_validite_heures: StrictInt | None = Field(
        default=None,
        ge=BORNES["preparation_signature_validite_heures"][1],
        le=BORNES["preparation_signature_validite_heures"][2],
    )


def appliquer(session: Session, data: DureesJetonsAssistantIn) -> tuple[dict[str, int], dict[str, int], str]:
    """Verrouille les cles, controle A6 <= A5 sur l'etat fusionne, enregistre les durees fournies et renvoie (avant, apres, detail_audit)."""
    appsettings.verrouiller(session, tuple(sorted(CLES.values())))
    avant = lire(session)
    modifications = data.model_dump(exclude_none=True)
    apres = {**avant, **modifications}
    if apres["jeton_duree_defaut_jours"] > apres["jeton_duree_max_jours"]:
        raise HTTPException(422, COHERENCE_JETON_MSG)
    for champ, valeur in modifications.items():
        appsettings.put(session, CLES[champ], str(valeur))
    changements = [
        f"{champ} {avant[champ]} -> {apres[champ]} {UNITES[champ]}"
        for champ in BORNES
        if avant[champ] != apres[champ]
    ]
    return avant, apres, ", ".join(changements)
