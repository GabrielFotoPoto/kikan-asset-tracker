# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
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

"""Langue de l'instance (issue #539, lot L2) : une seule langue pour toute l'instance, reglage d'administration.

Valeur technique (fr ou en), aucune donnee personnelle. Liste blanche : la valeur lue en base est revalidee, et un contenu
inattendu retombe sur le francais plutot que de se propager dans une cle de dictionnaire ou un attribut lang."""
from typing import Literal, get_args

from pydantic import BaseModel
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session

from . import appsettings
from .models import Setting

CLE_LANGUE = "langue_instance"
Langue = Literal["fr", "en"]
LANGUES = get_args(Langue)
LANGUE_DEFAUT: Langue = "fr"


class LangueIn(BaseModel):
    langue: Langue


def requete_ecrire_langue(valeur: str):
    """INSERT ... ON CONFLICT DO UPDATE : deux premieres ecritures simultanees (ligne encore absente) ne se heurtent pas sur
    la cle primaire (erreur 500) ; la derniere ecrit gagne. Ligne de rang 7 dans ordre_verrous.py."""
    return insert(Setting).values(key=CLE_LANGUE, value=valeur).on_conflict_do_update(
        index_elements=[Setting.key], set_={"value": valeur})


def ecrire_langue(session: Session, valeur: str) -> None:
    """Ecrit la langue sans lecture prealable de la ligne, puis oublie l'objet Setting deja charge dans la session."""
    session.execute(requete_ecrire_langue(valeur))
    for objet in list(session.identity_map.values()):
        if isinstance(objet, Setting) and objet.key == CLE_LANGUE:
            session.expire(objet)


def langue_instance(session: Session) -> str:
    valeur = appsettings.get(session, CLE_LANGUE, LANGUE_DEFAUT)
    return valeur if valeur in LANGUES else LANGUE_DEFAUT
