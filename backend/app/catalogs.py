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

"""Listes de parametrage "souples" (types d'actifs, services).

La liste alimente les menus ; une valeur nouvelle saisie (formulaire, import) est ajoutee a la liste, sans
jamais bloquer la saisie. Une valeur qui ne differe d'une entree existante que par la casse ou les accents
reprend la graphie de la liste, ce qui evite de recreer des doublons (« Telephonie » retrouve « Téléphonie »).
"""
from sqlalchemy import func
from sqlmodel import Session, select

from .accents import replier, sql_replier
from .models import AssetType, Service
from .referentiels import libelle_acceptable

MAX_NAME = 100


def _meme_nom(session: Session, model, value: str, *conditions):
    """Entree qui porte `value` : a la casse pres d'abord (comportement historique), sinon aux accents et a la casse pres.
    Entre des doublons anterieurs, la plus ancienne."""
    exact = session.exec(select(model).where(func.lower(model.nom) == value.lower(), *conditions).order_by(model.id)).first()
    if exact is not None:
        return exact
    return session.exec(select(model).where(sql_replier(model.nom) == replier(value), *conditions).order_by(model.id)).first()


def homonyme(session: Session, model, nom: str, item=None):
    """Entree qui empeche de nommer `item` (ou une nouvelle entree) `nom`, ou None.

    Meme nom a la casse pres, ou aux accents pres quand le nom change vraiment. Un doublon anterieur a cette regle
    (« Telephonie » et « Téléphonie » deja en base) reste modifiable tant que son nom garde la meme cle : l'unicite plus
    stricte ne bloque pas les donnees existantes, elle empeche d'en creer de nouvelles."""
    autres = (model.id != item.id,) if item is not None else ()
    exact = session.exec(select(model).where(func.lower(model.nom) == nom.lower(), *autres)).first()
    if exact is not None or (item is not None and replier(nom) == replier(item.nom)):
        return exact
    return session.exec(select(model).where(sql_replier(model.nom) == replier(nom), *autres).order_by(model.id)).first()


def ensure_entry(session: Session, model, nom: str | None) -> str | None:
    """Nom canonique de `nom` dans la liste (l'ajoute si absent). Renvoie None si `nom` est vide."""
    value = (nom or "").strip()
    if not value:
        return None
    value = value[:MAX_NAME]
    existing = _meme_nom(session, model, value)
    if existing:
        return existing.nom
    session.add(model(nom=value, actif=True))
    session.flush()
    return value


def nom_actif(session: Session, model, nom: str | None) -> str | None:
    """Graphie de la liste pour `nom` s'il designe une valeur ACTIVE (casse et accents ignores) ; None sinon. Ne cree rien."""
    if not libelle_acceptable(nom):
        return None
    entree = _meme_nom(session, model, nom.strip(), model.actif == True)  # noqa: E712
    return entree.nom if entree is not None else None


def valeur_active(session: Session, model, nom: str | None) -> bool:
    """Mode strict : `nom` est une valeur ACTIVE de la liste (casse et accents ignores) ; ne cree rien, ne reactive rien."""
    return nom_actif(session, model, nom) is not None


def canonical_type(session: Session, nom: str | None) -> str | None:
    return ensure_entry(session, AssetType, nom)


def canonical_service(session: Session, nom: str | None) -> str | None:
    return ensure_entry(session, Service, nom)
