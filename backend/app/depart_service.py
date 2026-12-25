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
from .audit import audit_en_file
from .auth import desactiver_compte_salarie
from .depart_regles import refus_cloture, refus_declaration
from .detentions import lignes_detenues
from .models import Asset, EmployeeStatus, User
from .resultats import INCHANGE, MODIFIE
from . import webhooks


def statut_de(user: User) -> str:
    return getattr(user.statut, "value", user.statut)


def verrouiller(session: Session, user: User) -> User:
    """Ligne du salarie verrouillee et relue en base (jamais l'etat garde en memoire depuis le debut de la requete)."""
    stmt = select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)
    return session.exec(stmt).first()


def detenus(session: Session, user_id: int) -> list[tuple[Asset, int]]:
    """Materiel encore detenu par ce salarie, avec l'identifiant de l'affectation : jamais une ancienne ligne rendue ou
    constatee, meme si l'actif a depuis ete remis a quelqu'un d'autre (detentions.conditions_detention)."""
    return lignes_detenues(session, user_id)


def _passer_sorti(session: Session, user: User) -> None:
    user.statut = EmployeeStatus.sorti
    user.maj_le = datetime.utcnow()
    session.add(user)
    # En file, dans la transaction : un depart aboutit meme journal occupe.
    if desactiver_compte_salarie(session, user.id):
        audit_en_file(session, "systeme", "compte_portail_desactive", target=f"user:{user.id}", detail="depart")


def cloturer_si_vide(session: Session, user: User) -> bool:
    """Cloture automatique apres une restitution ou un constat : un salarie en depart qui ne detient plus rien passe sorti."""
    if user.statut == EmployeeStatus.en_depart and not detenus(session, user.id):
        _passer_sorti(session, user)
        audit_en_file(session, "systeme", "depart_cloture", target=f"user:{user.id}", detail="automatique")
        webhooks.declarer(session, "depart.cloture", webhooks.alias_depart(user.id))
        return True
    return False


def declarer(session: Session, user: User, date_sortie: date, profil: str | None) -> str:
    """Depart declare (ou date de sortie corrigee) : "modifie", ou "inchange" si ce depart est deja declare a cette date."""
    lever(refus_declaration(statut_de(user), profil))
    if user.statut == EmployeeStatus.en_depart and user.date_sortie == date_sortie:
        return INCHANGE
    user.statut = EmployeeStatus.en_depart
    user.date_sortie = date_sortie
    user.premiere_liaison_jusqu_au, user.premiere_liaison_autorisee = None, False
    user.maj_le = datetime.utcnow()
    session.add(user)
    # Evenement sortant seulement si le depart est reellement modifie (jamais "inchange", jamais en simulation :
    # le dry_run de /v1 annule toute la transaction, la declaration ne survit pas au rollback).
    webhooks.declarer(session, "depart.declare", webhooks.alias_depart(user.id))
    return MODIFIE


def cloturer(session: Session, user: User, profil: str | None) -> None:
    """Cloture demandee d'un depart sans materiel (ou dont tout le materiel a ete traite) : le salarie passe sorti."""
    lever(refus_cloture(statut_de(user), len(detenus(session, user.id)), profil))
    _passer_sorti(session, user)
    webhooks.declarer(session, "depart.cloture", webhooks.alias_depart(user.id))
