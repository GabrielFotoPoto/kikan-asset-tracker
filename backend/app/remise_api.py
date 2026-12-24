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

"""Remise de materiel (hors signature) et constat de non-restitution par l'API /v1 (lot 0d-4).

Partage par les routes /v1 et par le clic de confirmation (jeton assistant : Kikan ecrit au moment du clic, confirmations.py).
Les ecritures sont celles de l'interface (remise_service), avec le profil de qui agit : role de la personne qui delegue ; un
jeton outil agit avec le profil remise_regles.PROFIL_OUTIL, a qui ces deux ecritures sont refusees (403). Comme
depart_api.py, chaque ecriture porte "etat" : l'empreinte de la situation lue sous verrou (salarie, materiel, besoins, charte ;
materiel detenu pour un constat), memorisee par la confirmation et comparee au clic (409 situation_modifiee).
Une remise est designee par son identifiant Kikan ; son id_externe (cle d'idempotence de la creation) est propre au jeton.
"""
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from . import integration, remise_service
from .arrivees import Refus, lever, salarie_lie
from .confirmation_regles import empreinte_etat
from .models import Asset, AssetStatus, Assignment, AssignmentAsset, Besoin, Entite, ExternalLink, Signature, User
from .remise_regles import etat_ligne, refus_non_restitution, refus_remise, type_document
from .resultats import CREE, INCHANGE, MODIFIE
from .scope import Scope

OBJET = "remise"   # espace des identifiants externes des remises (external_links.objet)
INTROUVABLE = "Remise introuvable"
ID_EXTERNE_PRIS = "Identifiant externe déjà utilisé"


def _contrat_v1(exc: Refus) -> Refus:
    """Donnees invalides : 400 a l'ecran, 422 dans le contrat /v1 (meme message)."""
    if exc.code != remise_service.DONNEE_INVALIDE:
        return exc
    if exc.message == remise_service.BESOIN_INVALIDE:
        return Refus(422, remise_service.BESOIN_INVALIDE)
    if exc.message == remise_service.CHARTE_INVALIDE:
        return Refus(422, remise_service.CHARTE_INVALIDE)
    if exc.message == remise_service.MATERIEL_REQUIS:
        return Refus(422, remise_service.MATERIEL_REQUIS)
    if exc.message == remise_service.MOTIF_INVALIDE:
        return Refus(422, remise_service.MOTIF_INVALIDE)
    return exc


def remise_visible(session: Session, scope: Scope, remise_id: int) -> tuple[Assignment, User]:
    """Remise (ou echange) d'un salarie du perimetre ; sinon 404 identique (inexistante ou hors perimetre)."""
    remise = session.get(Assignment, remise_id)
    user = session.get(User, remise.user_id) if remise else None
    if remise is None or user is None or not scope.allows(user.entite_id):
        raise Refus(404, INTROUVABLE)
    return remise, user


def _materiel_de(session: Session, remise_id: int) -> list[int]:
    return sorted(l.asset_id for l in session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == remise_id)))


def _besoins_soldes(session: Session, remise_ids: list[int]) -> dict[int, list[int]]:
    soldes: dict[int, list[int]] = {}
    if remise_ids:
        for b in session.exec(select(Besoin).where(Besoin.assignment_id.in_(remise_ids)).order_by(Besoin.id)):
            soldes.setdefault(b.assignment_id, []).append(b.id)
    return soldes


def creer_remise(session: Session, systeme: str, scope: Scope, item: dict, *, profil: str, acteur: str) -> dict:
    """Voir _creer_remise. Meme id_externe ecrit au meme instant par une autre requete (index unique des liens) : la reprise
    relit le lien et repond inchange, comme un renvoi."""
    try:
        with session.begin_nested():
            return _creer_remise(session, systeme, scope, item, profil=profil, acteur=acteur)
    except IntegrityError:
        return _creer_remise(session, systeme, scope, item, profil=profil, acteur=acteur)


def _creer_remise(session: Session, systeme: str, scope: Scope, item: dict, *, profil: str, acteur: str) -> dict:
    """Remise a signer pour un salarie du perimetre designe par son id_externe (404 sinon), du materiel du perimetre designe
    par ses identifiants Kikan (404 sinon), avec la charte qui s'applique a son entite ; besoins designes soldes.

    Le profil est controle d'abord (jeton outil : 403, meme pour un renvoi). Meme id_externe de remise deja enregistre dans le
    perimetre : inchange, rien n'est ecrit (reprise apres coupure) ; hors du perimetre : 409 sans detail."""
    lever(refus_remise(None, profil))
    lien = integration.get_link(session, systeme, OBJET, item["id_externe"])
    if lien is not None:
        existante = session.get(Assignment, lien.kikan_id)
        proprietaire = session.get(User, existante.user_id) if existante else None
        if proprietaire is None or not scope.allows(proprietaire.entite_id):
            raise Refus(409, ID_EXTERNE_PRIS)
        return {"resultat": INCHANGE, "id": existante.id, "entite_id": proprietaire.entite_id,
                "signee": bool(remise_service.dates_signature(session, [existante.id])),
                "materiel_ids": _materiel_de(session, existante.id),
                "besoins_soldes": _besoins_soldes(session, [existante.id]).get(existante.id, []),
                "charte_jointe": existante.policy_id is not None}
    user = salarie_lie(session, systeme, scope, item["salarie_id_externe"])
    besoin_ids = list(item.get("besoin_ids") or [])
    try:
        cree = remise_service.creer_remise(session, scope, user, list(item["materiel_ids"]), besoin_ids, profil=profil,
                                           cree_par=acteur, acteur=acteur)
    except Refus as exc:
        raise _contrat_v1(exc) from exc
    session.add(ExternalLink(systeme=systeme, objet=OBJET, kikan_id=cree.assignment.id, externe_id=item["id_externe"]))
    session.flush()
    return {"resultat": CREE, "id": cree.assignment.id, "entite_id": user.entite_id, "signee": False,
            "materiel_ids": sorted(set(item["materiel_ids"])), "besoins_soldes": sorted(set(besoin_ids)),
            "charte_jointe": cree.assignment.policy_id is not None, "etat": empreinte_etat(cree.situation)}


def constater(session: Session, scope: Scope, remise_id: int, item: dict, *, profil: str) -> dict:
    """Constat de non-restitution de materiel de cette remise, detenu par un salarie en depart : 403 au profil d'un jeton
    outil ou d'une personne qui n'est pas de l'informatique, 404 hors perimetre, 409 salarie pas en depart ou materiel non
    detenu au titre de cette remise. Le depart se cloture si le salarie ne detient plus rien (cloture_du_depart)."""
    lever(refus_non_restitution(None, profil))
    remise, user = remise_visible(session, scope, remise_id)
    try:
        constat = remise_service.constater_non_restitution(session, scope, user, list(item["materiel_ids"]), item["motif"],
                                                           profil=profil, remise_id=remise.id)
    except Refus as exc:
        raise _contrat_v1(exc) from exc
    return {"resultat": MODIFIE, "id": remise.id, "entite_id": user.entite_id, "materiel_ids": constat["actifs"],
            "statut_salarie": constat["statut"], "statut_salarie_precedent": constat["statut_precedent"],
            "cloture_du_depart": constat["cloture"], "etat": empreinte_etat(constat["situation"])}


# --- Lectures ---

def _liens(session: Session, systeme: str, objet: str, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {l.kikan_id: l.externe_id for l in session.exec(select(ExternalLink).where(
        ExternalLink.systeme == systeme, ExternalLink.objet == objet, ExternalLink.kikan_id.in_(ids))).all()}


def _documents(session: Session, remise_ids: list[int]) -> dict[int, list[str]]:
    types: dict[int, set[str]] = {}
    if remise_ids:
        for sig in session.exec(select(Signature).where(Signature.assignment_id.in_(remise_ids))):
            if sig.ged_reference:
                types.setdefault(sig.assignment_id, set()).add(type_document((sig.audit_json or {}).get("type"),
                                                                             sig.ged_reference))
    return {rid: sorted(t) for rid, t in types.items()}


def vues(session: Session, systeme: str, remises: list[Assignment]) -> list[dict]:
    """Remises telles que /v1 les montre : identifiants (jamais le nom du salarie), materiel et son etat au titre de la
    remise, besoins soldes, signature et documents scelles disponibles. Ni motif de non-restitution, ni notes du materiel."""
    ids = [r.id for r in remises]
    users = {u.id: u for u in session.exec(select(User).where(User.id.in_({r.user_id for r in remises})))} if remises else {}
    entites = {e.id: e.code for e in session.exec(select(Entite)).all()} if remises else {}
    lignes: dict[int, list[tuple[AssignmentAsset, Asset]]] = {}
    if ids:
        for lien, asset in session.exec(select(AssignmentAsset, Asset).join(Asset, Asset.id == AssignmentAsset.asset_id)
                                        .where(AssignmentAsset.assignment_id.in_(ids)).order_by(Asset.id)):
            lignes.setdefault(lien.assignment_id, []).append((lien, asset))
    liens_remises = _liens(session, systeme, OBJET, set(ids))
    liens_salaries = _liens(session, systeme, "user", {r.user_id for r in remises})
    liens_materiel = _liens(session, systeme, "asset", {a.id for l in lignes.values() for _, a in l})
    signees = remise_service.dates_signature(session, ids)
    soldes = _besoins_soldes(session, ids)
    documents = _documents(session, ids)
    resultat = []
    for r in remises:
        user = users.get(r.user_id)
        resultat.append({
            "id": r.id, "id_externe": liens_remises.get(r.id), "salarie_id_externe": liens_salaries.get(r.user_id),
            "entite_code": entites.get(user.entite_id) if user else None, "type": r.type or "remise", "statut": r.statut,
            "signee": r.id in signees, "date_remise": r.date_remise, "date_signature": signees.get(r.id),
            "date_restitution": r.date_restitution, "charte_jointe": r.policy_id is not None,
            "materiels": [{"id": a.id, "id_externe": liens_materiel.get(a.id), "type": a.type, "marque": a.marque,
                           "modele": a.modele, "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne,
                           "etat": etat_ligne(non_restitue=lien.non_restitue_le is not None,
                                              rendu=lien.date_retour is not None, remise_en_cours=r.statut == "en_cours",
                                              materiel_affecte=a.statut == AssetStatus.affecte)}
                          for lien, a in lignes.get(r.id, [])],
            "besoins_soldes": soldes.get(r.id, []), "documents": documents.get(r.id, []),
        })
    return resultat
