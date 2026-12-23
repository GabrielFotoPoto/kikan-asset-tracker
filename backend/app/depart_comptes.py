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

"""Comptes a role (informatique, rh, lecture) encore actifs d'un salarie qui part ou qui est sorti.

Un depart ne desactive aucun de ces comptes : l'informatique est avertie et decide. Un tel compte n'est jamais rattache a
une fiche, il se retrouve par l'adresse de la fiche (e-mail ou nom d'utilisateur Microsoft 365, sans casse). Calcule a
l'affichage : aucune ecriture, et la ligne disparait quand le compte est desactive.
"""
from sqlalchemy import func
from sqlmodel import Session, select

from .docname import jour_local
from .models import Account, EmployeeStatus, Role, User
from .scope import Scope

ROLES = (Role.informatique, Role.rh, Role.lecture)
INFORMATION = "information"       # le depart est a venir
AVERTISSEMENT = "avertissement"   # date de sortie atteinte ou inconnue, ou salarie sorti


def _adresse(valeur: str | None) -> str:
    return (valeur or "").strip().lower()


def comptes_a_desactiver(session: Session, scope: Scope) -> list[dict]:
    """Une ligne par compte et par fiche, les avertissements d'abord puis par date de sortie."""
    portes: dict[str, list[Account]] = {}
    for compte in session.exec(select(Account).where(Account.role.in_(ROLES),
                                                     Account.actif == True)  # noqa: E712
                               .order_by(Account.id)).all():
        for adresse in {_adresse(compte.email), _adresse(compte.sso_upn)} - {""}:
            portes.setdefault(adresse, []).append(compte)
    if not portes:
        return []
    fiches = session.exec(scope.users(select(User).where(
        User.statut.in_((EmployeeStatus.en_depart, EmployeeStatus.sorti)), func.lower(func.trim(User.email)).in_(portes)))
        .order_by(User.date_sortie.asc().nulls_last(), User.nom, User.prenom, User.id)).all()
    aujourd_hui = jour_local()
    lignes = []
    for fiche in fiches:
        a_venir = fiche.statut == EmployeeStatus.en_depart and fiche.date_sortie and fiche.date_sortie > aujourd_hui
        for compte in portes[_adresse(fiche.email)]:
            lignes.append({"compte_id": compte.id, "username": compte.username, "role": compte.role.value,
                           "user_id": fiche.id, "prenom": fiche.prenom, "nom": fiche.nom,
                           "date_sortie": fiche.date_sortie, "niveau": INFORMATION if a_venir else AVERTISSEMENT})
    return sorted(lignes, key=lambda ligne: ligne["niveau"] != AVERTISSEMENT)
