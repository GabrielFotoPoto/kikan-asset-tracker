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

"""Acces applicatifs d'un salarie : lectures et ecritures communes a l'interface (routers/user_apps.py) et a l'API /v1
(acces_api.py, clic d'une confirmation), lot 0d-5.

Les regles sont celles d'acces_regles ; un refus est une exception arrivees.Refus (RefusDeRole pour un refus lie au role), avec
le message de l'ecran. Ordre des verrous : salarie (depart_service.verrouiller), application (verrou partage), puis la ligne
d'acces ; chaque ligne est relue en base (populate_existing) avant de lire la situation. Deux attributions simultanees de la
meme application au meme salarie se suivent : la seconde voit la ligne de la premiere (pas de doublon). Aucun commit ici :
l'appelant ecrit, ou annule une simulation. Chaque ecriture rend aussi la "situation" lue sous verrou (salarie, application,
acces actuel) : l'API /v1 en fait l'empreinte comparee au clic d'une confirmation.
"""
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import Session, select

from .acces_regles import Changement, details_groupes, refus_acces, refus_etat, resultat_attribution
from .arrivees import INTROUVABLE, Refus, lever
from .audit import ecrire_lot_dans_session
from .depart_service import statut_de, verrouiller
from .models import Application, User, UserApplication
from .remise_service import salarie_vu
from .scope import Scope

APPLICATION_INTROUVABLE = "Application introuvable"
ACCES_INTROUVABLE = "Accès introuvable"


def tracer_en_masse(session: Session, acteur: str, action: str, resultat: str, changements: Iterable[Changement], *, target: str,
                    confirme_par: str | None = None) -> None:
    """Trace un changement en masse dans sa transaction, apres ses ecritures (le verrou du journal est le dernier pris)."""
    ecrire_lot_dans_session(session, acteur, action, details_groupes(resultat, changements), target=target, confirme_par=confirme_par)


def verrouiller_lignes(session: Session, acces_ids: list[int]) -> dict[int, UserApplication]:
    """Lignes d'acces encore presentes, verrouillees par identifiant croissant et relues en base."""
    stmt = select(UserApplication).where(UserApplication.id.in_(acces_ids)).order_by(UserApplication.id)
    lignes = session.exec(stmt.with_for_update().execution_options(populate_existing=True)).all() if acces_ids else []
    return {ligne.id: ligne for ligne in lignes}


def application_visible(scope: Scope, application: Application | None) -> bool:
    """Catalogue commun (sans entite) ou application d'une entite du perimetre."""
    return application is not None and (application.entite_id is None or scope.allows(application.entite_id))


def catalogue_visible(stmt, scope: Scope):
    """Requete du catalogue limitee au perimetre (meme regle que application_visible)."""
    if scope.globale:
        return stmt
    return stmt.where(Application.entite_id.is_(None) | Application.entite_id.in_(scope.ids))


def application_lue(session: Session, scope: Scope, application_id: int, *, verrou: bool = False) -> Application:
    """Application du perimetre, relue en base (verrou partage : un renommage ou une desactivation simultanes passent avant ou
    apres, jamais entre la lecture de la situation et l'ecriture) ; sinon 404 identique (inconnue ou hors perimetre)."""
    stmt = select(Application).where(Application.id == application_id).execution_options(populate_existing=True)
    application = session.exec(stmt.with_for_update(read=True) if verrou else stmt).first()
    if not application_visible(scope, application):
        raise Refus(404, APPLICATION_INTROUVABLE)
    return application


def acces_du_salarie(session: Session, user_id: int) -> list[tuple[UserApplication, Application | None]]:
    """Acces enregistres du salarie (accordes, refuses ou retires), dans l'ordre de leur creation, avec leur application."""
    lignes = session.exec(select(UserApplication).where(UserApplication.user_id == user_id).order_by(UserApplication.id)).all()
    ids = {l.application_id for l in lignes}
    apps = {a.id: a for a in session.exec(select(Application).where(Application.id.in_(ids)))} if ids else {}
    return [(l, apps.get(l.application_id)) for l in lignes]


def _application_vue(application: Application) -> list:
    """Application telle que la carte de confirmation la montre (nom), avec ce qui decide de l'ecriture (active, entite)."""
    return [application.id, application.nom, application.actif, application.entite_id]


def _acces_vu(ligne: UserApplication | None) -> list | None:
    return [ligne.id, ligne.acces, ligne.note] if ligne is not None else None


@dataclass
class AccesEcrit:
    ligne: UserApplication
    resultat: str   # cree, modifie ou inchange
    precedent: tuple[bool, str | None] | None
    situation: dict = field(default_factory=dict)


def attribuer(session: Session, scope: Scope, user: User, application_id: int, accorde: bool, note: str | None, *,
              profil: str | None, par: str) -> AccesEcrit:
    """Accorde (ou enregistre comme refuse) l'acces du salarie (deja controle dans le perimetre par l'appelant) a une
    application du perimetre (404 sinon). Une ligne par salarie et par application : la ligne existante est modifiee ; meme
    acces et meme note : inchange, rien n'est ecrit. Salarie sorti (statut relu sous verrou) : rien n'est accorde (409)."""
    lever(refus_acces(profil))
    user = verrouiller(session, user)
    if user is None or not scope.allows(user.entite_id):   # supprime ou sorti de la portee pendant l'attente du verrou
        raise Refus(404, INTROUVABLE)
    lever(refus_etat(statut_de(user), accorde))
    application = application_lue(session, scope, application_id, verrou=True)
    existante = session.exec(select(UserApplication).where(UserApplication.user_id == user.id,
                                                           UserApplication.application_id == application.id)
                             .order_by(UserApplication.id).with_for_update().execution_options(populate_existing=True)).first()
    precedent = (existante.acces, existante.note) if existante is not None else None
    situation = {**salarie_vu(user), "application": _application_vue(application), "acces": _acces_vu(existante)}
    resultat = resultat_attribution(precedent, accorde, note)
    if resultat == "inchange":
        return AccesEcrit(existante, resultat, precedent, situation)
    ligne = existante or UserApplication(user_id=user.id, application_id=application.id)
    ligne.acces, ligne.note, ligne.attribue_par, ligne.date_maj = accorde, note, par, datetime.utcnow()
    session.add(ligne)
    session.flush()
    return AccesEcrit(ligne, resultat, precedent, situation)


def acces_visible(session: Session, scope: Scope, acces_id: int) -> tuple[UserApplication, User]:
    """Acces d'un salarie du perimetre ; sinon 404 identique (inexistant ou hors perimetre)."""
    ligne = session.get(UserApplication, acces_id)
    user = session.get(User, ligne.user_id) if ligne else None
    if ligne is None or user is None or not scope.allows(user.entite_id):
        raise Refus(404, ACCES_INTROUVABLE)
    return ligne, user


def retirer(session: Session, scope: Scope, acces_id: int, *, profil: str | None) -> dict:
    """Retire un acces (la ligne est supprimee), quel que soit le statut du salarie. Meme ordre de verrous et meme lecture
    que l'attribution : salarie, application (verrou partage, relue, 404 hors perimetre : une application d'une autre entite
    n'est jamais decrite, meme si un acces y pointe), puis la ligne relue (404 si elle a disparu entre-temps). Un retrait, une
    modification, un renommage ou une desactivation simultanes sont vus."""
    lever(refus_acces(profil))
    vue, user = acces_visible(session, scope, acces_id)
    user = verrouiller(session, user)
    if user is None:
        raise Refus(404, ACCES_INTROUVABLE)
    try:
        application = application_lue(session, scope, vue.application_id, verrou=True)
    except Refus as exc:   # meme 404 qu'un acces inexistant : ne pas reveler qu'un acces pointe vers cette application
        raise Refus(404, ACCES_INTROUVABLE) from exc
    ligne = session.exec(select(UserApplication).where(UserApplication.id == acces_id).with_for_update()
                         .execution_options(populate_existing=True)).first()
    if ligne is None or ligne.user_id != user.id or ligne.application_id != application.id or not scope.allows(user.entite_id):
        raise Refus(404, ACCES_INTROUVABLE)
    situation = {**salarie_vu(user), "application": _application_vue(application), "acces": _acces_vu(ligne)}
    retire = {"id": ligne.id, "user": user, "application_id": ligne.application_id, "acces": ligne.acces, "note": ligne.note,
              "situation": situation}
    session.delete(ligne)
    session.flush()
    return retire
