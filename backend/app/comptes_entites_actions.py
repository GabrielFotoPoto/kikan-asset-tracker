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

"""Ecritures /v1 du lot 1e sous confirmation prouvee : creer une entite (partie 1) ; revoquer un jeton, desactiver un compte,
renommer ou (de)activer une entite (partie 2, actions qui retirent un acces ou n'en changent aucun).

preparer() et preparer_partie2() : simulation sans aucune ecriture, avec les controles de l'ecran, qui decrit la situation
et en calcule l'empreinte. executer() : au clic, sous verrou, relit la situation et la compare AVANT toute ecriture (409
sinon) ; puis ecrit par les fonctions de l'ecran (entites.valeurs_creation et modifier_entite, integrations.revoquer_jeton,
auth.refus_desactivation et desactiver_compte) et trace dans le MEME point de sauvegarde (la trace disparait si la
confirmation est annulee). Aucune action n'accorde ni n'elargit un acces : pas de reactivation, de role, de portee, de
droit de jeton, de code ni de parente d'entite.
"""
from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session, select

from . import arrivees
from . import comptes_entites_regles as regles
from .audit import ecrire_dans_session
from .confirmation_regles import empreinte_etat
from .models import Account, AccountScope, ApiDelegation, ApiToken, Entite, EntiteBase
from .parametrage_regles import refus_admin
from .resultats import CREE, INCHANGE, MODIFIE
from .routers import auth as comptes_ui, entites as entites_ui, integrations as jetons_ui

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


def executer(session: Session, genre: str, contenu: dict, scope, *, profil: str, account: Account,
             token: ApiToken | None, acteur: str, etat_attendu: str | None) -> dict:
    """Au clic : verrou, situation relue et comparee avant toute ecriture, ecriture par les fonctions de l'ecran, trace dans
    la meme transaction."""
    _verifier(profil, scope)
    if genre == regles.JETON_REVOCATION:
        _verrouiller(session)
        return _revoquer(session, contenu, account, token, acteur, etat_attendu)
    if genre == regles.COMPTE_DESACTIVATION:
        return _desactiver(session, contenu, account, acteur, etat_attendu)
    if genre == regles.ENTITE_MODIFICATION:
        _verrouiller(session)
        return _modifier(session, scope, contenu, account, acteur, etat_attendu)
    return _creer(session, contenu, scope, account=account, acteur=acteur, etat_attendu=etat_attendu)


def _creer(session: Session, contenu: dict, scope, *, account: Account, acteur: str, etat_attendu: str | None) -> dict:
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
    ecrire_dans_session(session, acteur, regles.ACTION_METIER, target=f"entites/{obj.id}",
                        detail=f"code {obj.code}", confirme_par=account.username)
    return {"resultat": CREE, "id": obj.id, "etat": etat}


# --- Partie 2 : actions qui retirent un acces ou n'en changent aucun ---

def _verrouiller(session: Session) -> None:
    """Un seul clic de ce lot a la fois : deux desactivations simultanees ne peuvent pas retirer chacune un des deux
    derniers comptes informatique."""
    session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU})


def verrouiller_avant_clic(session: Session, genre: str, contenu: dict | None, account: Account) -> None:
    """Prend les verrous du domaine avant celui de la ligne Confirmation : meme ordre strict (4_100_831 -> ApiToken ->
    Account par identifiants croissants -> Confirmation) que l'ecran et _fin_automatique_des_delegations."""
    _verrouiller(session)
    donnees = contenu or {}
    if genre == regles.COMPTE_DESACTIVATION:
        comptes_ui.compte_verrouille(session, int(donnees.get("account_id") or 0), acteur_id=account.id)
        return
    comptes_ids = {account.id}
    if genre == regles.JETON_REVOCATION:
        token_id = int(donnees.get("token_id") or 0)
        if token_id:
            session.exec(select(ApiToken).where(ApiToken.id == token_id).with_for_update()
                         .execution_options(populate_existing=True)).first()
            for deleg_account_id in session.exec(select(ApiDelegation.account_id).where(
                    ApiDelegation.token_id == token_id, ApiDelegation.terminee_le.is_(None))).all():
                comptes_ids.add(deleg_account_id)
    session.exec(select(Account).where(Account.id.in_(comptes_ids)).order_by(Account.id).with_for_update()
                 .execution_options(populate_existing=True)).all()


# Revocation d'un jeton (definitive)

def _jeton_vise(session: Session, item: dict, appelant_id: int | None, *, verrou: bool = False) -> ApiToken:
    requete = select(ApiToken).where(ApiToken.id == int(item.get("token_id") or 0))
    cible = session.exec(requete.with_for_update() if verrou else requete).first()
    if cible is None:
        raise arrivees.Refus(404, "Jeton introuvable")
    if cible.id == appelant_id:
        raise arrivees.Refus(409, regles.AUTO_REVOCATION)
    if not cible.actif:
        raise arrivees.Refus(409, regles.DEJA_REVOQUE)
    return cible


def _situation_jeton(cible: ApiToken) -> dict:
    return {"token_id": cible.id, "actif": cible.actif, "droits": cible.droits, "usage": cible.confirmation_requise,
            "expire_le": cible.expire_le.isoformat()}


def _contenu_jeton(cible: ApiToken) -> dict:
    return {"token_id": cible.id, "nom": cible.nom, "usage": "assistant" if cible.confirmation_requise else "outil",
            "droits": ", ".join(cible.droits.split(",")), "expire_le": cible.expire_le.isoformat()}


def _revoquer(session, contenu, account, token, acteur, etat_attendu) -> dict:
    try:
        cible = _jeton_vise(session, contenu, token.id if token else None, verrou=True)
    except arrivees.Refus as exc:   # revoque ou supprime depuis la simulation : rien n'est ecrit
        raise arrivees.Refus(409, "situation modifiee") from exc
    etat = empreinte_etat(_situation_jeton(cible))
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    jetons_ui.revoquer_jeton(session, cible)
    ecrire_dans_session(session, acteur, regles.ACTION_METIER_DU_GENRE[regles.JETON_REVOCATION],
                        target=str(cible.id), detail=cible.nom, confirme_par=account.username)
    return {"resultat": MODIFIE, "id": cible.id, "etat": etat}


# Desactivation d'un compte (sans reactivation par l'API)

def _compte_vise(session: Session, item: dict, delegant: Account | None, *, verrou: bool = False) -> Account:
    account_id = int(item.get("account_id") or 0)
    acteur_id = delegant.id if delegant else None
    # Au clic, meme verrou et meme ordre que l'ecran Comptes : le controle du dernier compte informatique tient.
    cible = comptes_ui.compte_verrouille(session, account_id, acteur_id=acteur_id) if verrou else session.get(Account, account_id)
    if cible is None:
        raise arrivees.Refus(404, "Compte introuvable")
    if getattr(cible.role, "value", cible.role) not in regles.ROLES_DESACTIVABLES:
        raise arrivees.Refus(422, regles.COMPTE_PORTAIL)
    if not cible.actif:
        raise arrivees.Refus(409, regles.DEJA_INACTIF)
    refus = comptes_ui.refus_desactivation(session, cible, delegant.id if delegant else None)
    if refus:
        raise arrivees.Refus(*refus)
    return cible


def _situation_compte(session: Session, cible: Account) -> dict:
    entites = sorted(r.entite_id for r in session.exec(select(AccountScope).where(AccountScope.account_id == cible.id)).all())
    return {"account_id": cible.id, "actif": cible.actif, "role": getattr(cible.role, "value", cible.role),
            "portee_globale": cible.portee_globale, "entites": entites}


def _delegations_en_cours(session: Session, cible: Account) -> int:
    return len(session.exec(select(ApiDelegation.id).where(ApiDelegation.account_id == cible.id,
                                                           ApiDelegation.terminee_le.is_(None))).all())


def _desactiver(session, contenu, account, acteur, etat_attendu) -> dict:
    _verrouiller(session)
    cible = _compte_vise(session, contenu, account, verrou=True)   # autodesactivation, dernier compte : refus metier
    etat = empreinte_etat(_situation_compte(session, cible))
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    comptes_ui.desactiver_compte(cible)
    session.add(cible)
    ecrire_dans_session(session, acteur, regles.ACTION_METIER_DU_GENRE[regles.COMPTE_DESACTIVATION],
                        target=f"comptes/{cible.id}", detail="actif", confirme_par=account.username)
    return {"resultat": MODIFIE, "id": cible.id, "etat": etat}


# Modification d'une entite sans effet sur les acces : nom et etat seulement (ni code, ni parente)

def _entite_visee(session: Session, scope, item: dict, *, verrou: bool = False) -> Entite:
    try:
        obj = entites_ui.entite_visible(session, scope, int(item.get("entite_id") or 0))
    except HTTPException as exc:
        raise arrivees.Refus(404, "Entité introuvable") from exc
    if verrou:
        session.refresh(obj, with_for_update=True)
    return obj


def _situation_entite(obj: Entite) -> dict:
    return {"entite_id": obj.id, "code": obj.code, "nom": obj.nom, "code_parent": obj.code_parent, "actif": obj.actif}


def _modifier(session, scope, contenu, account, acteur, etat_attendu) -> dict:
    obj = _entite_visee(session, scope, contenu, verrou=True)
    etat = empreinte_etat(_situation_entite(obj))
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    donnees = EntiteBase(code=obj.code, nom=contenu["nom"], code_parent=obj.code_parent, actif=contenu["actif"])
    try:
        champs = entites_ui.modifier_entite(session, scope, obj, donnees)
    except HTTPException as exc:
        raise arrivees.Refus(409, "situation modifiee") from exc
    ecrire_dans_session(session, acteur, regles.ACTION_METIER_DU_GENRE[regles.ENTITE_MODIFICATION],
                        target=f"entites/{obj.id}", detail="champs : " + ", ".join(champs), confirme_par=account.username)
    return {"resultat": MODIFIE, "id": obj.id, "etat": etat}


def preparer_partie2(session: Session, genre: str, item: dict, scope, *, profil: str, delegant: Account | None,
                     appelant: ApiToken | None) -> dict:
    """Simulation : aucune ecriture. Resultat, contenu de la carte (avec l'empreinte de la situation) et apercu."""
    _verifier(profil, scope)
    if genre == regles.JETON_REVOCATION:
        cible = _jeton_vise(session, item, appelant.id if appelant else None)
        contenu, etat, ident = _contenu_jeton(cible), empreinte_etat(_situation_jeton(cible)), cible.id
    elif genre == regles.COMPTE_DESACTIVATION:
        cible = _compte_vise(session, item, delegant)
        situation = _situation_compte(session, cible)
        contenu = {"account_id": cible.id, "role": situation["role"],
                   "portee": regles.portee_lisible(cible.portee_globale, situation["entites"]),
                   "delegations": _delegations_en_cours(session, cible)}
        etat, ident = empreinte_etat(situation), cible.id
    else:
        obj = _entite_visee(session, scope, item)
        nom = item.get("nom") if item.get("nom") is not None else obj.nom
        actif = item.get("actif") if item.get("actif") is not None else obj.actif
        contenu = {"entite_id": obj.id, "code": obj.code, "nom_actuel": obj.nom, "nom": nom, "actif_actuel": obj.actif,
                   "actif": actif}
        etat, ident = empreinte_etat(_situation_entite(obj)), obj.id
        if nom == obj.nom and actif == obj.actif:
            return {"resultat": INCHANGE, "id": ident, "etat": etat, "apercu": dict(contenu), "contenu": contenu}
    return {"resultat": MODIFIE, "id": ident, "etat": etat, "apercu": dict(contenu), "contenu": contenu}
