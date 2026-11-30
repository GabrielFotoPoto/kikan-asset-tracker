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

"""Depart d'un salarie par l'API /v1 (lot 0d-3) : declaration et cloture, le salarie etant designe par son id_externe.

Partage par les routes /v1 (jeton outil : ecriture directe) et par le clic de confirmation (jeton assistant : Kikan ecrit au
moment du clic, confirmations.py). Les ecritures sont celles de l'interface (depart_service), avec le profil de qui agit
(role de la personne qui delegue ; un jeton outil agit avec le profil depart_regles.PROFIL_OUTIL). Comme arrivees.py et
besoins_api.py, chaque ecriture porte "etat" : l'empreinte de la situation sur laquelle elle s'appuie (fiche designee, statut
et date de sortie montres sur la carte, materiel detenu), memorisee par la confirmation et comparee au clic (409
situation_modifiee).
"""
from datetime import date

from sqlmodel import Session

from . import depart_service
from .arrivees import salarie_lie
from .confirmation_regles import empreinte_etat
from .models import User
from .resultats import MODIFIE
from .scope import Scope


def etat_depart(session: Session, user: User) -> str:
    """Situation d'un depart : la fiche designee, son statut, sa date de sortie et le materiel qu'il detient. Un depart
    declare, corrige ou cloture par un collegue, ou du materiel remis ou rendu, entre la carte et le clic n'est pas la
    situation que la personne a validee (la carte annonce le nombre de materiels detenus)."""
    materiel = sorted(asset.id for asset, _ in depart_service.detenus(session, user.id))
    return empreinte_etat({"salarie_id": user.id, "statut": depart_service.statut_de(user), "date_sortie": user.date_sortie,
                           "materiel_detenu": materiel})


def declarer_depart(session: Session, systeme: str, scope: Scope, ext: str, date_sortie: date, *, profil: str) -> dict:
    """Declaration (ou correction de la date) du depart d'un salarie du perimetre ; 404 sinon, 409 s'il est deja sorti.
    "etat" est relu sous le verrou du salarie, avant l'ecriture."""
    user = salarie_lie(session, systeme, scope, ext, verrou=True)
    etat, precedent, date_precedente = etat_depart(session, user), depart_service.statut_de(user), user.date_sortie
    resultat = depart_service.declarer(session, user, date_sortie, profil)
    session.flush()
    return {"resultat": resultat, "id": user.id, "statut": depart_service.statut_de(user), "statut_precedent": precedent,
            "date_sortie": user.date_sortie, "date_sortie_precedente": date_precedente,
            "nb_materiels_detenus": len(depart_service.detenus(session, user.id)), "etat": etat}


def cloturer_depart(session: Session, systeme: str, scope: Scope, ext: str, *, profil: str) -> dict:
    """Cloture du depart d'un salarie du perimetre : 403 au profil d'un jeton outil, 409 s'il n'est pas en depart ou detient
    encore du materiel. "etat" est relu sous le verrou du salarie, avant l'ecriture."""
    user = salarie_lie(session, systeme, scope, ext, verrou=True)
    etat, precedent = etat_depart(session, user), depart_service.statut_de(user)
    depart_service.cloturer(session, user, profil)
    session.flush()
    return {"resultat": MODIFIE, "id": user.id, "statut": depart_service.statut_de(user), "statut_precedent": precedent,
            "date_sortie": user.date_sortie, "etat": etat}
