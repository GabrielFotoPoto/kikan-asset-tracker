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

"""Depart d'un salarie : ecritures communes a l'interface (routers/lifecycle.py) et a l'API /v1 (depart_api.py, clic d'une
confirmation).

Les regles sont celles de depart_regles ; un refus est une exception arrivees.Refus (ou RefusDeRole pour un refus lie au
role). Le salarie est verrouille par l'appelant (verrouiller, ou arrivees.salarie_lie(verrou=True)) : une cloture, une
restitution ou une declaration simultanees se suivent. Aucun commit ici : l'appelant ecrit, ou annule une simulation.
"""
from datetime import date, datetime

from sqlmodel import Session, select

from .arrivees import lever
from .auth import desactiver_compte_salarie
from .depart_regles import refus_cloture, refus_declaration
from .models import Asset, AssetStatus, Assignment, AssignmentAsset, EmployeeStatus, User


def statut_de(user: User) -> str:
    return getattr(user.statut, "value", user.statut)


def verrouiller(session: Session, user: User) -> User:
    """Ligne du salarie verrouillee et relue en base (jamais l'etat garde en memoire depuis le debut de la requete)."""
    stmt = select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)
    return session.exec(stmt).first()


def detenus(session: Session, user_id: int) -> list[tuple[Asset, int]]:
    """Materiel encore affecte a ce salarie, avec l'identifiant de l'affectation."""
    aids = [a.id for a in session.exec(select(Assignment).where(Assignment.user_id == user_id)).all()]
    if not aids:
        return []
    liens = session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id.in_(aids))).all()
    resultat = []
    for lien in liens:
        asset = session.get(Asset, lien.asset_id)
        if asset and asset.statut == AssetStatus.affecte:
            resultat.append((asset, lien.assignment_id))
    return resultat


def _passer_sorti(session: Session, user: User) -> None:
    user.statut = EmployeeStatus.sorti
    user.maj_le = datetime.utcnow()
    session.add(user)
    desactiver_compte_salarie(session, user.id)


def cloturer_si_vide(session: Session, user: User) -> bool:
    """Cloture automatique apres une restitution ou un constat : un salarie en depart qui ne detient plus rien passe sorti."""
    if user.statut == EmployeeStatus.en_depart and not detenus(session, user.id):
        _passer_sorti(session, user)
        return True
    return False


def declarer(session: Session, user: User, date_sortie: date, profil: str | None) -> str:
    """Depart declare (ou date de sortie corrigee) : "modifie", ou "inchange" si ce depart est deja declare a cette date."""
    lever(refus_declaration(statut_de(user), profil))
    if user.statut == EmployeeStatus.en_depart and user.date_sortie == date_sortie:
        return "inchange"
    user.statut = EmployeeStatus.en_depart
    user.date_sortie = date_sortie
    user.maj_le = datetime.utcnow()
    session.add(user)
    return "modifie"


def cloturer(session: Session, user: User, profil: str | None) -> None:
    """Cloture demandee d'un depart sans materiel (ou dont tout le materiel a ete traite) : le salarie passe sorti."""
    lever(refus_cloture(statut_de(user), len(detenus(session, user.id)), profil))
    _passer_sorti(session, user)
