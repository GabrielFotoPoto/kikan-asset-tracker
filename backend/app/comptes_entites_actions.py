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

"""Creation d'une entite par /v1 sous confirmation prouvee (lot 1e, partie 1).

preparer() : simulation sans aucune ecriture, avec les controles de l'ecran (portee globale, code libre, parente existante
et sans boucle), qui decrit la situation et en calcule l'empreinte. executer() : au clic, sous verrou, relit la situation et
la compare AVANT toute ecriture (409 sinon) ; puis cree l'entite comme l'ecran (entites.valeurs_creation) et trace dans le
MEME point de sauvegarde (la trace disparait si la confirmation est annulee).
"""
from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session, select

from . import arrivees
from . import comptes_entites_regles as regles
from .confirmation_regles import empreinte_etat
from .models import Account, AuditLog, Entite, EntiteBase
from .parametrage_regles import refus_admin
from .resultats import CREE
from .routers import entites as entites_ui

VERROU = 4_100_831


def _verifier(profil: str, scope) -> None:
    refus = refus_admin(profil, portee_globale=bool(scope.globale))
    if refus:
        raise arrivees.RefusDeRole(*refus)


def _valeurs(session: Session, scope, item: dict) -> dict:
    """Controles de l'ecran ; un refus devient la reponse correspondante (409 code pris, 422 parente invalide)."""
    try:
        return entites_ui.valeurs_creation(session, scope, EntiteBase(**{c: item.get(c) for c in ("code", "nom",
                                                                                                    "code_parent", "actif")}))
    except HTTPException as exc:
        code = 422 if exc.status_code == 400 else exc.status_code
        raise arrivees.Refus(code, str(exc.detail)) from exc


def _situation(session: Session, valeurs: dict) -> dict:
    """Ce que la personne valide : code encore libre (verifie par _valeurs) et parente designee par son identifiant (une
    parente supprimee puis recreee sous le meme code n'est plus la meme)."""
    parent = (session.exec(select(Entite).where(Entite.code == valeurs["code_parent"])).first()
              if valeurs["code_parent"] else None)
    return {"code": valeurs["code"], "parent_id": parent.id if parent else None}


def preparer(session: Session, item: dict, scope, *, profil: str) -> dict:
    """Simulation : aucune ecriture. Resultat, contenu de la carte (avec l'empreinte de la situation) et apercu."""
    _verifier(profil, scope)
    valeurs = _valeurs(session, scope, item)
    contenu = {c: valeurs[c] for c in ("code", "nom", "code_parent", "actif")}
    return {"resultat": CREE, "id": None, "etat": empreinte_etat(_situation(session, valeurs)), "apercu": dict(contenu),
            "contenu": contenu}


def executer(session: Session, contenu: dict, scope, *, profil: str, account: Account, acteur: str,
             etat_attendu: str | None) -> dict:
    """Au clic : verrou, situation relue et comparee avant toute ecriture, creation comme a l'ecran, trace dans la meme
    transaction."""
    _verifier(profil, scope)
    session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU})
    try:
        valeurs = _valeurs(session, scope, contenu)
    except arrivees.Refus as exc:   # code pris ou parente supprimee depuis la simulation : rien n'est ecrit
        raise arrivees.Refus(409, "situation modifiee") from exc
    etat = empreinte_etat(_situation(session, valeurs))
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    obj = Entite(**valeurs)
    session.add(obj)
    session.flush()
    session.add(AuditLog(actor=acteur, action=regles.ACTION_METIER, target=f"entites/{obj.id}",
                         detail=f"code {obj.code}", confirme_par=account.username))
    return {"resultat": CREE, "id": obj.id, "etat": etat}
