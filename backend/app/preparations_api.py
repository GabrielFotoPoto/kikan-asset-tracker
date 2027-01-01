# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""API /v1 de preparation d'echange et de restitution a signer (#745)."""
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from . import integration, preparations_service
from .arrivees import Refus, salarie_lie
from .confirmation_regles import empreinte_etat
from .models import Entite, ExternalLink, PreparationMouvement, User, utcnow
from .remise_regles import PROFILS_REMISE
from .resultats import CREE, INCHANGE
from .scope import Scope

OBJET = "preparation_mouvement"
INTROUVABLE = "Préparation introuvable"
ID_EXTERNE_PRIS = "Identifiant externe déjà utilisé"


def _vue(session: Session, systeme: str, prep: PreparationMouvement, user: User | None = None,
         entite_code: str | None = None, id_externe: str | None = None, salarie_id_externe: str | None = None) -> dict:
    if user is None:
        user = session.get(User, prep.user_id)
    if entite_code is None and user and user.entite_id:
        entite = session.get(Entite, user.entite_id)
        entite_code = entite.code if entite else None
    if id_externe is None:
        lien = session.exec(
            select(ExternalLink).where(
                ExternalLink.systeme == systeme, ExternalLink.objet == OBJET, ExternalLink.kikan_id == prep.id
            )
        ).first()
        id_externe = lien.externe_id if lien else None
    if salarie_id_externe is None:
        lien_u = session.exec(
            select(ExternalLink).where(
                ExternalLink.systeme == systeme, ExternalLink.objet == "user", ExternalLink.kikan_id == prep.user_id
            )
        ).first()
        salarie_id_externe = lien_u.externe_id if lien_u else None
    statut = prep.statut
    if statut == "a_signer" and prep.expire_le <= utcnow():
        statut = "expiree"
    return {
        "id": prep.id,
        "id_externe": id_externe,
        "salarie_id_externe": salarie_id_externe,
        "entite_code": entite_code,
        "type": prep.type,
        "statut": statut,
        "nouveaux_ids": list(prep.nouveaux_ids_json or []),
        "anciens": list(prep.anciens_json or []),
        "besoin_ids": list(prep.besoin_ids_json or []),
        "charte_jointe": prep.policy_id is not None,
        "cree_le": prep.cree_le,
        "expire_le": prep.expire_le,
        "assignment_id": prep.assignment_id,
    }


def _reprise_idempotente(session: Session, systeme: str, scope: Scope, id_externe: str) -> dict | None:
    lien = integration.get_link(session, systeme, OBJET, id_externe)
    if lien is None:
        return None
    prep = session.get(PreparationMouvement, lien.kikan_id)
    user = session.get(User, prep.user_id) if prep else None
    if prep is None or user is None or not scope.allows(user.entite_id):
        raise Refus(409, ID_EXTERNE_PRIS)
    return {"resultat": INCHANGE, **_vue(session, systeme, prep, user=user, id_externe=id_externe), "entite_id": user.entite_id}


def creer_preparation_echange(session: Session, systeme: str, scope: Scope, item: dict, *, profil: str, acteur: str) -> dict:
    try:
        with session.begin_nested():
            return _creer_preparation_echange(session, systeme, scope, item, profil=profil, acteur=acteur)
    except IntegrityError:
        return _creer_preparation_echange(session, systeme, scope, item, profil=profil, acteur=acteur)


def _creer_preparation_echange(session: Session, systeme: str, scope: Scope, item: dict, *, profil: str, acteur: str) -> dict:
    if profil not in PROFILS_REMISE:
        raise Refus(403, "Opération réservée au service informatique")
    existante = _reprise_idempotente(session, systeme, scope, item["id_externe"])
    if existante is not None:
        return existante
    user = salarie_lie(session, systeme, scope, item["salarie_id_externe"])
    prep = preparations_service.creer_preparation_echange(
        session, scope, user,
        nouveaux_ids=list(item.get("nouveaux_ids") or []),
        anciens=list(item.get("anciens") or []),
        besoin_ids=list(item.get("besoin_ids") or []),
        joindre_charte=bool(item.get("joindre_charte", False)),
        policy_id=item.get("policy_id"),
        note=item.get("note"),
        cree_par=acteur,
        profil=profil,
    )
    session.add(ExternalLink(systeme=systeme, objet=OBJET, kikan_id=prep.id, externe_id=item["id_externe"]))
    session.flush()
    return {
        "resultat": CREE,
        **_vue(session, systeme, prep, user=user, id_externe=item["id_externe"], salarie_id_externe=item["salarie_id_externe"]),
        "entite_id": user.entite_id,
        "etat": empreinte_etat({"preparation": prep.empreinte_etat}),
    }


def creer_preparation_restitution(session: Session, systeme: str, scope: Scope, item: dict, *, profil: str, acteur: str) -> dict:
    try:
        with session.begin_nested():
            return _creer_preparation_restitution(session, systeme, scope, item, profil=profil, acteur=acteur)
    except IntegrityError:
        return _creer_preparation_restitution(session, systeme, scope, item, profil=profil, acteur=acteur)


def _creer_preparation_restitution(session: Session, systeme: str, scope: Scope, item: dict, *, profil: str, acteur: str) -> dict:
    if profil not in PROFILS_REMISE:
        raise Refus(403, "Opération réservée au service informatique")
    existante = _reprise_idempotente(session, systeme, scope, item["id_externe"])
    if existante is not None:
        return existante
    user = salarie_lie(session, systeme, scope, item["salarie_id_externe"])
    prep = preparations_service.creer_preparation_restitution(
        session, scope, user,
        asset_ids=item.get("asset_ids"),
        note=item.get("note"),
        cree_par=acteur,
        profil=profil,
    )
    session.add(ExternalLink(systeme=systeme, objet=OBJET, kikan_id=prep.id, externe_id=item["id_externe"]))
    session.flush()
    return {
        "resultat": CREE,
        **_vue(session, systeme, prep, user=user, id_externe=item["id_externe"], salarie_id_externe=item["salarie_id_externe"]),
        "entite_id": user.entite_id,
        "etat": empreinte_etat({"preparation": prep.empreinte_etat}),
    }


def preparation_visible(session: Session, scope: Scope, preparation_id: int) -> tuple[PreparationMouvement, User]:
    prep = session.get(PreparationMouvement, preparation_id)
    user = session.get(User, prep.user_id) if prep else None
    if prep is None or user is None or not scope.allows(user.entite_id):
        raise Refus(404, INTROUVABLE)
    return prep, user


def vues(session: Session, systeme: str, preps: list[PreparationMouvement]) -> list[dict]:
    if not preps:
        return []
    users = {u.id: u for u in session.exec(select(User).where(User.id.in_({p.user_id for p in preps}))).all()}
    entites = {e.id: e.code for e in session.exec(select(Entite)).all()}
    liens_prep = {
        l.kikan_id: l.externe_id
        for l in session.exec(
            select(ExternalLink).where(
                ExternalLink.systeme == systeme, ExternalLink.objet == OBJET, ExternalLink.kikan_id.in_({p.id for p in preps})
            )
        ).all()
    }
    liens_users = {
        l.kikan_id: l.externe_id
        for l in session.exec(
            select(ExternalLink).where(
                ExternalLink.systeme == systeme, ExternalLink.objet == "user", ExternalLink.kikan_id.in_({p.user_id for p in preps})
            )
        ).all()
    }
    out = []
    for p in preps:
        u = users.get(p.user_id)
        out.append(
            _vue(
                session,
                systeme,
                p,
                user=u,
                entite_code=entites.get(u.entite_id) if u else None,
                id_externe=liens_prep.get(p.id),
                salarie_id_externe=liens_users.get(p.user_id),
            )
        )
    return out
