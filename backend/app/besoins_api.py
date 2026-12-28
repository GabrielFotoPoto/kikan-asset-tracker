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

"""Besoins de materiel par l'API /v1 (lot 0d-2) : creation d'un besoin seul et changement de statut.

Partage par les routes /v1 (jeton outil : ecriture directe) et par le clic de confirmation (jeton assistant : Kikan ecrit au
moment du clic, confirmations.py). Les regles sont celles de l'interface : categorie et gamme de la liste du Parametrage
(besoins_service), transitions de statut de besoins_regles.refus_statut selon le profil (role de la personne qui delegue ; un
jeton outil agit avec le profil informatique), avec les codes de l'ecran Besoins : 403 pour un refus lie au role
(arrivees.RefusDeRole), 409 pour un refus lie a l'etat du besoin. Un refus est une exception arrivees.Refus(code HTTP, message neutre) ; aucun commit
ici : l'appelant ecrit, ou annule une simulation.
Comme arrivees.py, chaque ecriture porte "etat" : l'empreinte de la situation sur laquelle elle s'appuie (salarie vise, besoin
montre sur la carte), memorisee par la confirmation et comparee au clic (confirmation_regles.verdict_execution : 409
situation_modifiee).
"""
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from . import besoins_service, integration
from .arrivees import Refus, lever, salarie_lie
from .besoins_regles import refus_correction, refus_statut
from .confirmation_regles import empreinte_etat
from .models import Besoin, ExternalLink, User
from .resultats import CREE, INCHANGE, MODIFIE
from .scope import Scope

OBJET = "besoin"   # espace des identifiants externes des besoins (external_links.objet)
INTROUVABLE = "Besoin introuvable"
ID_EXTERNE_PRIS = "Identifiant externe déjà utilisé"
PROFIL_OUTIL = "informatique"


def etat_creation(user: User) -> str:
    """Situation d'une declaration : la fiche que l'identifiant externe du salarie designe (un lien refait vers une autre fiche
    entre la carte et le clic ne doit pas attribuer le besoin a quelqu'un d'autre)."""
    return empreinte_etat({"salarie_id": user.id})


def etat_statut(besoin: Besoin) -> str:
    """Situation d'un changement de statut : le besoin tel que la carte le montre (salarie, categorie, gamme, quantite, date
    souhaitee, commentaire) et son statut de depart. Un besoin corrige a l'ecran entre la carte et le clic n'est pas celui que
    la personne a valide."""
    return empreinte_etat({"besoin_id": besoin.id, "statut": besoin.statut, "salarie_id": besoin.user_id,
                           "categorie": besoin.type, "gamme": besoin.gamme, "quantite": besoin.quantite,
                           "date_souhaitee": besoin.date_souhaitee, "commentaire": besoin.commentaire})


def besoin_visible(session: Session, scope: Scope, besoin_id: int, *, verrou: bool = False) -> tuple[Besoin, User]:
    """Besoin d'un salarie du perimetre ; sinon 404 identique (inexistant ou hors perimetre)."""
    stmt = select(Besoin).where(Besoin.id == besoin_id).execution_options(populate_existing=True)
    besoin = session.exec(stmt.with_for_update() if verrou else stmt).first()
    user = session.get(User, besoin.user_id) if besoin else None
    if besoin is None or user is None or not scope.allows(user.entite_id):
        raise Refus(404, INTROUVABLE)
    return besoin, user


def creer_besoin(session: Session, systeme: str, scope: Scope, item: dict, *, acteur: str) -> dict:
    """Voir _creer_besoin. Meme id_externe ecrit au meme instant par une autre requete (index unique des liens) : la reprise
    relit le lien et repond inchange, comme un renvoi."""
    try:
        with session.begin_nested():
            return _creer_besoin(session, systeme, scope, item, acteur=acteur)
    except IntegrityError:
        return _creer_besoin(session, systeme, scope, item, acteur=acteur)


def _creer_besoin(session: Session, systeme: str, scope: Scope, item: dict, *, acteur: str) -> dict:
    """Besoin en demande pour un salarie du perimetre, designe par son id_externe (404 sinon) ; date souhaitee par defaut :
    date d'arrivee du salarie (renvoyee : la carte d'un assistant montre la date que Kikan ecrira).

    Meme id_externe de besoin deja enregistre dans le perimetre : resultat inchange, rien n'est ecrit (reprise apres coupure) ;
    enregistre hors du perimetre, ou besoin disparu : 409 sans detail. Categorie ou gamme hors liste : 422."""
    lien = integration.get_link(session, systeme, OBJET, item["id_externe"])
    if lien is not None:
        existant = session.get(Besoin, lien.kikan_id)
        proprietaire = session.get(User, existant.user_id) if existant else None
        if proprietaire is None or not scope.allows(proprietaire.entite_id):
            raise Refus(409, ID_EXTERNE_PRIS)
        return {"resultat": INCHANGE, "id": existant.id, "statut": existant.statut,
                "date_souhaitee": existant.date_souhaitee, "entite_id": proprietaire.entite_id}
    # Verrou de rang 3, avant le besoin et son lien.
    user = salarie_lie(session, systeme, scope, item["salarie_id_externe"], partage=True)
    try:
        besoin = besoins_service.creer(session, user, categorie=item["categorie"], gamme=item.get("gamme"),
                                       quantite=item.get("quantite") or 1, commentaire=integration.clean(item.get("commentaire")),
                                       date_souhaitee=item.get("date_souhaitee"), cree_par=acteur)
    except besoins_service.BesoinInvalide as exc:
        if str(exc) == besoins_service.CATEGORIE_INCONNUE:
            raise Refus(422, besoins_service.CATEGORIE_INCONNUE) from exc
        raise Refus(422, besoins_service.GAMME_INCONNUE) from exc
    session.add(ExternalLink(systeme=systeme, objet=OBJET, kikan_id=besoin.id, externe_id=item["id_externe"]))
    session.flush()
    return {"resultat": CREE, "id": besoin.id, "statut": besoin.statut, "date_souhaitee": besoin.date_souhaitee,
            "entite_id": user.entite_id, "etat": etat_creation(user)}


def changer_statut(session: Session, scope: Scope, besoin_id: int, statut: str, *, profil: str, acteur: str) -> dict:
    """Transition permise au profil (besoins_regles.refus_statut), sous verrou de la ligne : refus lie au role 403
    (arrivees.RefusDeRole), refus lie a l'etat du besoin 409. "etat" est relu sous ce verrou, avant l'ecriture."""
    besoin, user = besoin_visible(session, scope, besoin_id, verrou=True)
    etat = etat_statut(besoin)
    lever(refus_statut(besoin.statut, statut, profil))
    precedent = besoin.statut
    besoins_service.changer_statut(session, besoin, statut, acteur)
    session.flush()
    return {"resultat": MODIFIE, "id": besoin.id, "statut": statut, "statut_precedent": precedent, "entite_id": user.entite_id,
            "etat": etat}


def corriger_besoin(session: Session, scope: Scope, besoin_id: int, item: dict, champs: set[str], *,
                    profil: str) -> dict:
    """Correction d'un besoin ouvert (meme regles que PUT /besoins/{id}) sous verrou ; etat couvre tous les champs."""
    besoin, user = besoin_visible(session, scope, besoin_id, verrou=True)
    etat = etat_statut(besoin)
    lever(refus_correction(besoin.statut, profil))
    if "categorie" in champs and item.get("categorie") is None:
        raise Refus(422, besoins_service.CATEGORIE_INCONNUE)
    try:
        changed = besoins_service.modifier(
            session, besoin, champs=champs, categorie=item.get("categorie"), gamme=item.get("gamme"),
            quantite=item.get("quantite"), commentaire=integration.clean(item.get("commentaire")),
            date_souhaitee=item.get("date_souhaitee"),
        )
    except besoins_service.BesoinInvalide as exc:
        if str(exc) == besoins_service.CATEGORIE_INCONNUE:
            raise Refus(422, besoins_service.CATEGORIE_INCONNUE) from exc
        raise Refus(422, besoins_service.GAMME_INCONNUE) from exc
    session.flush()
    return {"resultat": MODIFIE if changed else INCHANGE, "id": besoin.id, "statut": besoin.statut,
            "categorie": besoin.type, "gamme": besoin.gamme, "quantite": besoin.quantite,
            "commentaire": besoin.commentaire, "date_souhaitee": besoin.date_souhaitee,
            "champs": changed, "entite_id": user.entite_id, "etat": etat}
