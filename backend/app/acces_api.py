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

"""Acces applicatifs d'un salarie par l'API /v1 (lot 0d-5) : lecture, attribution ou modification, retrait.

Partage par les routes /v1 et par le clic de confirmation (jeton assistant : Kikan ecrit au moment du clic, confirmations.py).
Les ecritures sont celles de l'interface (acces_service), avec le profil de qui agit : role de la personne qui delegue ; un
jeton outil agit avec le profil acces_regles.PROFIL_OUTIL, a qui elles sont refusees (403). Comme remise_api.py, chaque
ecriture porte "etat" : l'empreinte de la situation lue sous verrou (salarie, application, acces actuel), memorisee par la
confirmation et comparee au clic (409 situation_modifiee). Un acces est designe par son identifiant Kikan.
"""
from sqlmodel import Session

from . import acces_service, integration
from .acces_regles import detail_journal, refus_acces
from .arrivees import Refus, lever, salarie_lie
from .confirmation_regles import empreinte_etat
from .resultats import SUPPRIME
from .models import Application, UserApplication
from .scope import Scope


def vue(ligne: UserApplication, application: Application | None) -> dict:
    """Acces tel que /v1 le montre : ni le compte qui l'a attribue, ni le salarie (designe par l'adresse)."""
    return {"id": ligne.id, "application_id": ligne.application_id, "application_nom": application.nom if application else None,
            "application_active": bool(application and application.actif), "acces": ligne.acces, "note": ligne.note,
            "date_maj": ligne.date_maj}


def lister(session: Session, user_id: int) -> list[dict]:
    return [vue(ligne, app) for ligne, app in acces_service.acces_du_salarie(session, user_id)]


def attribuer(session: Session, systeme: str, scope: Scope, ext: str, item: dict, *, profil: str, acteur: str) -> dict:
    """Acces du salarie designe par son id_externe (404 hors perimetre ou inconnu) a une application du perimetre. Le profil est
    controle d'abord (jeton outil : 403, avant toute recherche)."""
    lever(refus_acces(profil))
    user = salarie_lie(session, systeme, scope, ext)
    ecrit = acces_service.attribuer(session, scope, user, item["application_id"], item["acces"], item.get("note"),
                                    profil=profil, par=acteur)
    precedent = ecrit.precedent
    return {"resultat": ecrit.resultat, "id": ecrit.ligne.id if ecrit.ligne is not None else None, "entite_id": user.entite_id,
            "acces_precedent": precedent[0] if precedent else None, "note_precedente": precedent[1] if precedent else None,
            "etat": empreinte_etat(ecrit.situation),
            "journal": detail_journal(ecrit.resultat, user_id=user.id, application_id=item["application_id"], avant=precedent,
                                      apres=(item["acces"], item.get("note")))}


def retirer(session: Session, systeme: str, scope: Scope, acces_id: int, *, profil: str) -> dict:
    """Retrait d'un acces d'un salarie du perimetre (404 sinon) ; salarie_id_externe : son id_externe pour ce jeton."""
    retire = acces_service.retirer(session, scope, acces_id, profil=profil)
    user = retire["user"]
    lien = integration.link_of(session, systeme, "user", user.id)
    return {"resultat": SUPPRIME, "id": retire["id"], "entite_id": user.entite_id,
            "salarie_id_externe": lien.externe_id if lien else None, "application_id": retire["application_id"],
            "acces": retire["acces"], "note": retire["note"], "etat": empreinte_etat(retire["situation"]),
            "journal": detail_journal(SUPPRIME, user_id=user.id, application_id=retire["application_id"],
                                      avant=(retire["acces"], retire["note"]), apres=None)}
