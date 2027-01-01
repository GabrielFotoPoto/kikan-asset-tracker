# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Suppressions et reforme par l'API /v1 sous confirmation prouvee (lot 1b).

preparer() : simulation sans effet, strictement dans le perimetre de l'appelant. Pour un lot, un seul identifiant
inexistant ou hors perimetre refuse tout le lot avec le meme 404 uniforme (ne revele jamais l'existence hors perimetre).
executer() : au clic, les lignes sont verrouillees (FOR UPDATE, ordre croissant des identifiants), la situation est relue et
comparee a l'empreinte d'etat avant toute ecriture (409 situation_modifiee sinon). Sans empreinte attendue (None), rien
n'est ecrit : la comparaison echoue fermee. Les traces d'audit et les operations sur
fichiers (suppression PJ, mise en quarantaine) ne s'executent qu'apres le commit dans confirmations.valider().
"""
from sqlalchemy import func
from sqlmodel import Session, select

from . import arrivees, correctifs_appareils, ordre_verrous, preparations_service, suppressions_regles as regles, tickets as tickets_svc
from .confirmation_regles import empreinte_etat
from .lectures_regles import TICKET_SENSIBLE
from .models import Asset, AssetStatus, AssignmentAsset, Attachment, Entite, Ticket, User
from .resultats import INCHANGE, MODIFIE, SUPPRIME
from .routers import assets as assets_ui, users as users_ui
from .rules import count


def _verifier_role(profil: str) -> None:
    refus = regles.refus_role(profil)
    if refus:
        raise arrivees.RefusDeRole(*refus)


def _entites(session: Session) -> dict[int, str]:
    return {e.id: e.code for e in session.exec(select(Entite)).all()}


def _tickets_salarie_stats(session: Session, user_id: int) -> tuple[int, int]:
    """(nombre de tickets non anonymises, nombre de pieces jointes de ces tickets) pour un salarie."""
    tkt_ids = list(session.exec(
        select(Ticket.id).where(Ticket.user_id == user_id, Ticket.anonymise_le.is_(None)).order_by(Ticket.id)
    ).all())
    if not tkt_ids:
        return 0, 0
    nb_pj = session.exec(
        select(func.count()).select_from(Attachment).where(
            Attachment.entity_type == "ticket", Attachment.entity_id.in_(tkt_ids)
        )
    ).one()
    return len(tkt_ids), int(nb_pj)


def _raison_refus_salarie(session: Session, user_id: int) -> tuple[dict[str, int], str | None]:
    usages = users_ui._usages_user(session, user_id)
    used = [f"{n} {label}" for label, n in usages.items() if n]
    if not used:
        return usages, None
    raison = (
        f"Suppression impossible : ce salarié est utilisé(e) par {', '.join(used)}. "
        "Un salarié avec historique se conserve (statut sorti via la page Sorties) ; "
        "son effacement définitif relève de la purge RGPD."
    )
    return usages, raison


_REFUS_MATERIEL_NON_RESTITUE = "Non restitué : conservé dans l'inventaire"
_REFUS_MATERIEL_DEJA_REMIS = "Déjà remis : passez-le au statut réformé"


def _raison_refus_suppression_materiel(session: Session, obj: Asset) -> tuple[int, str | None]:
    nb_aff = count(session, AssignmentAsset, AssignmentAsset.asset_id == obj.id)
    if nb_aff:
        if obj.statut == AssetStatus.non_restitue:
            return nb_aff, _REFUS_MATERIEL_NON_RESTITUE
        return nb_aff, _REFUS_MATERIEL_DEJA_REMIS
    if preparations_service.actif_dans_preparation_active(session, obj.id):
        return 0, "Visé par une préparation à signer"
    return 0, None


def _raison_refus_reforme_materiel(obj: Asset) -> str | None:
    if obj.statut == AssetStatus.affecte:
        return "Affecté : il se libère par la restitution du salarié"
    if obj.statut == AssetStatus.reforme:
        return "Déjà réformé"
    if obj.statut == AssetStatus.non_restitue:
        return "Non restitué : son statut est figé"
    return None


def _tenir_lignes_revue(session: Session, salaries_ids: list[int]) -> None:
    """Au clic (ligne Confirmation tenue) : les lignes de revue se prennent toutes, sans attendre, avant les suppressions."""
    if ordre_verrous.verrouiller_lignes_revue_salaries(session, salaries_ids, sans_attente=True) is None:
        raise arrivees.Refus(409, "situation modifiee")


# --- Salarie unitaire ---

def _etat_salarie(obj: User, usages: dict[str, int], nb_tkt: int, nb_pj: int) -> str:
    return empreinte_etat({
        "user_id": obj.id,
        "statut": obj.statut.value,
        "entite_id": obj.entite_id,
        "usages": usages,
        "tickets_a_purger": nb_tkt,
        "pj_tickets": nb_pj,
    })


def _preparer_salarie(session: Session, item: dict, scope) -> dict:
    user_id = int(item["user_id"])
    obj = session.get(User, user_id)
    if obj is None or not scope.allows(obj.entite_id):
        raise arrivees.Refus(404, "Salarié introuvable")
    usages, raison = _raison_refus_salarie(session, obj.id)
    if raison:
        used = ", ".join(f"{n} {label}" for label, n in usages.items() if n)
        raise arrivees.Refus(
            409,
            f"Suppression impossible : ce salarié est utilisé(e) par {used}. "
            "Un salarié avec historique se conserve (statut sorti via la page Sorties) ; "
            "son effacement définitif relève de la purge RGPD.",
        )
    nb_tkt, nb_pj = _tickets_salarie_stats(session, obj.id)
    ents = _entites(session)
    entite_code = ents.get(obj.entite_id) if obj.entite_id is not None else None
    contenu = {
        "user_id": obj.id,
        "statut": obj.statut.value,
        "entite_code": entite_code,
        "tickets_a_purger": nb_tkt,
    }
    return {
        "resultat": SUPPRIME,
        "id": obj.id,
        "etat": _etat_salarie(obj, usages, nb_tkt, nb_pj),
        "contenu": contenu,
        "apercu": dict(contenu),
    }


def _executer_salarie(session: Session, contenu: dict, scope, etat_attendu: str | None) -> dict:
    user_id = int(contenu["user_id"])
    obj = session.exec(select(User).where(User.id == user_id).with_for_update()).first()
    if obj is None:
        raise arrivees.Refus(409, "situation modifiee")
    if not scope.allows(obj.entite_id):
        raise arrivees.Refus(404, "hors perimetre")
    usages, raison = _raison_refus_salarie(session, obj.id)
    if raison:
        raise arrivees.Refus(409, "situation modifiee")
    nb_tkt_avant, nb_pj_avant = _tickets_salarie_stats(session, obj.id)
    etat = _etat_salarie(obj, usages, nb_tkt_avant, nb_pj_avant)
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    ordre_verrous.verrouiller_tickets_salaries(session, [user_id])   # tickets avant les lignes, comme le lot et la purge
    _tenir_lignes_revue(session, [user_id])
    nb_tkt = users_ui.supprimer_salarie_dans_transaction(session, obj)
    return {
        "resultat": SUPPRIME,
        "id": user_id,
        "etat": etat,
        "deplacer_quarantaine": bool(nb_tkt),
        "traces": [("suppression", f"users/{user_id}", "suppression unitaire (/v1)")],
    }


# --- Salaries en lot ---

def _analyser_lot_salaries(session: Session, ids: list[int], scope, *, verrou: bool):
    stmt = select(User).where(User.id.in_(ids)).order_by(User.id)
    if verrou:
        stmt = stmt.with_for_update()
    locked = {u.id: u for u in session.exec(stmt).all()}
    # En simulation : tout id absent ou hors perimetre refuse le lot entier avec le meme 404 uniforme.
    # Au clic : un element sorti du perimetre -> 404 perimetre_retire ; un element disparu -> 409 situation_modifiee.
    for uid in ids:
        obj = locked.get(uid)
        if not verrou:
            if obj is None or not scope.allows(obj.entite_id):
                raise arrivees.Refus(404, "Salarié introuvable")
        else:
            if obj is not None and not scope.allows(obj.entite_id):
                raise arrivees.Refus(404, "hors perimetre")
            if obj is None:
                raise arrivees.Refus(409, "situation modifiee")
    supprimables: list[User] = []
    refuses: list[dict] = []
    stats: dict[int, tuple[int, int]] = {}
    for uid in ids:
        obj = locked[uid]
        _, raison = _raison_refus_salarie(session, obj.id)
        if raison:
            refuses.append({"id": uid, "raison": raison})
        else:
            supprimables.append(obj)
            stats[obj.id] = _tickets_salarie_stats(session, obj.id)
    etat = empreinte_etat({
        "ids": ids,
        "supprimables": [
            (u.id, u.statut.value, u.entite_id, stats[u.id][0], stats[u.id][1])
            for u in supprimables
        ],
        "refuses": [(r["id"], r["raison"]) for r in refuses],
    })
    return supprimables, refuses, stats, etat


def _preparer_lot_salaries(session: Session, item: dict, scope) -> dict:
    ids = regles.ids_uniques(item["ids"])
    supprimables, refuses, stats, etat = _analyser_lot_salaries(session, ids, scope, verrou=False)
    ents = _entites(session)
    total_tkt = sum(t for t, _ in stats.values())
    elements = [
        {"id": u.id, "statut": u.statut.value, "entite_code": ents.get(u.entite_id) if u.entite_id is not None else None}
        for u in supprimables
    ]
    contenu = {
        "ids": ids,
        "a_supprimer": len(supprimables),
        "refuses": len(refuses),
        "tickets_a_purger": total_tkt,
        "elements": elements,
        "refus_details": refuses,
    }
    apercu = {
        "supprimes": [u.id for u in supprimables],
        "refuses": refuses,
        "a_supprimer": len(supprimables),
        "tickets_a_purger": total_tkt,
    }
    resultat = SUPPRIME if supprimables else INCHANGE
    return {"resultat": resultat, "id": 0, "etat": etat, "contenu": contenu, "apercu": apercu}


def _executer_lot_salaries(session: Session, contenu: dict, scope, etat_attendu: str | None) -> dict:
    ids = regles.ids_uniques(contenu["ids"])
    supprimables, _, _, etat = _analyser_lot_salaries(session, ids, scope, verrou=True)
    if not supprimables or etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    supprimes_ids = [u.id for u in supprimables]
    nb_tkt = 0
    ordre_verrous.verrouiller_tickets_salaries(session, supprimes_ids)
    _tenir_lignes_revue(session, supprimes_ids)
    for obj in supprimables:
        nb_tkt += users_ui.supprimer_salarie_dans_transaction(session, obj)
    return {
        "resultat": SUPPRIME,
        "id": 0,
        "etat": etat,
        "deplacer_quarantaine": bool(nb_tkt),
        "traces": [("suppression", f"users/{uid}", "suppression en lot (/v1)") for uid in supprimes_ids],
    }


# --- Materiel unitaire ---

def _etat_materiel(obj: Asset, nb_aff: int) -> str:
    return empreinte_etat({
        "asset_id": obj.id,
        "statut": obj.statut.value,
        "entite_id": obj.entite_id,
        "identifiant_interne": obj.identifiant_interne,
        "type": obj.type,
        "affectations": nb_aff,
    })


def _preparer_materiel(session: Session, item: dict, scope) -> dict:
    asset_id = int(item["asset_id"])
    obj = session.get(Asset, asset_id)
    if obj is None or not scope.allows(obj.entite_id):
        raise arrivees.Refus(404, "Actif introuvable")
    nb_aff, raison = _raison_refus_suppression_materiel(session, obj)
    if raison:
        if obj.statut == AssetStatus.non_restitue:
            raise arrivees.Refus(409, _REFUS_MATERIEL_NON_RESTITUE)
        if nb_aff:
            raise arrivees.Refus(409, _REFUS_MATERIEL_DEJA_REMIS)
        raise arrivees.Refus(409, "Visé par une préparation à signer")
    ents = _entites(session)
    entite_code = ents.get(obj.entite_id) if obj.entite_id is not None else None
    contenu = {
        "asset_id": obj.id,
        "identifiant_interne": obj.identifiant_interne,
        "type": obj.type,
        "statut": obj.statut.value,
        "entite_code": entite_code,
    }
    return {
        "resultat": SUPPRIME,
        "id": obj.id,
        "etat": _etat_materiel(obj, nb_aff),
        "contenu": contenu,
        "apercu": dict(contenu),
    }


def _executer_materiel(session: Session, contenu: dict, scope, etat_attendu: str | None) -> dict:
    asset_id = int(contenu["asset_id"])
    obj = session.exec(select(Asset).where(Asset.id == asset_id).with_for_update()).first()
    if obj is None:
        raise arrivees.Refus(409, "situation modifiee")
    if not scope.allows(obj.entite_id):
        raise arrivees.Refus(404, "hors perimetre")
    nb_aff, raison = _raison_refus_suppression_materiel(session, obj)
    if raison:
        raise arrivees.Refus(409, "situation modifiee")
    etat = _etat_materiel(obj, nb_aff)
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    correctifs_appareils.verrouiller_avant_suppression(session, [asset_id])
    assets_ui.supprimer_actif_dans_transaction(session, obj)
    return {
        "resultat": SUPPRIME,
        "id": asset_id,
        "etat": etat,
        "traces": [("suppression", f"assets/{asset_id}", "suppression unitaire (/v1)")],
    }


# --- Materiel en lot (suppression et reforme) ---

def _charger_lot_materiel(session: Session, ids: list[int], scope, *, verrou: bool) -> dict[int, Asset]:
    stmt = select(Asset).where(Asset.id.in_(ids)).order_by(Asset.id)
    if verrou:
        stmt = stmt.with_for_update()
    locked = {a.id: a for a in session.exec(stmt).all()}
    for aid in ids:
        obj = locked.get(aid)
        if not verrou:
            if obj is None or not scope.allows(obj.entite_id):
                raise arrivees.Refus(404, "Actif introuvable")
        else:
            if obj is not None and not scope.allows(obj.entite_id):
                raise arrivees.Refus(404, "hors perimetre")
            if obj is None:
                raise arrivees.Refus(409, "situation modifiee")
    return locked


def _analyser_lot_suppression_materiel(session: Session, ids: list[int], scope, *, verrou: bool):
    locked = _charger_lot_materiel(session, ids, scope, verrou=verrou)
    supprimables: list[Asset] = []
    refuses: list[dict] = []
    for aid in ids:
        obj = locked[aid]
        _, raison = _raison_refus_suppression_materiel(session, obj)
        if raison:
            refuses.append({"id": aid, "raison": raison, "identifiant": obj.identifiant_interne})
        else:
            supprimables.append(obj)
    etat = empreinte_etat({
        "ids": ids,
        "supprimables": [
            (a.id, a.statut.value, a.entite_id, a.identifiant_interne, a.type)
            for a in supprimables
        ],
        "refuses": [(r["id"], r["raison"]) for r in refuses],
    })
    return supprimables, refuses, etat


def _preparer_lot_suppression_materiel(session: Session, item: dict, scope) -> dict:
    ids = regles.ids_uniques(item["ids"])
    supprimables, refuses, etat = _analyser_lot_suppression_materiel(session, ids, scope, verrou=False)
    ents = _entites(session)
    elements = [
        {
            "id": a.id,
            "identifiant_interne": a.identifiant_interne,
            "type": a.type,
            "statut": a.statut.value,
            "entite_code": ents.get(a.entite_id) if a.entite_id is not None else None,
        }
        for a in supprimables
    ]
    contenu = {
        "ids": ids,
        "a_supprimer": len(supprimables),
        "refuses": len(refuses),
        "elements": elements,
        "refus_details": refuses,
    }
    apercu = {
        "supprimes": [a.id for a in supprimables],
        "refuses": refuses,
        "a_supprimer": len(supprimables),
    }
    resultat = SUPPRIME if supprimables else INCHANGE
    return {"resultat": resultat, "id": 0, "etat": etat, "contenu": contenu, "apercu": apercu}


def _executer_lot_suppression_materiel(session: Session, contenu: dict, scope, etat_attendu: str | None) -> dict:
    ids = regles.ids_uniques(contenu["ids"])
    supprimables, _, etat = _analyser_lot_suppression_materiel(session, ids, scope, verrou=True)
    if not supprimables or etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    supprimes_ids = [a.id for a in supprimables]
    correctifs_appareils.verrouiller_avant_suppression(session, supprimes_ids)
    for obj in supprimables:
        assets_ui.supprimer_actif_dans_transaction(session, obj)
    return {
        "resultat": SUPPRIME,
        "id": 0,
        "etat": etat,
        "traces": [("suppression", f"assets/{aid}", "suppression en lot (/v1)") for aid in supprimes_ids],
    }


def _analyser_lot_reforme_materiel(session: Session, ids: list[int], scope, *, verrou: bool):
    locked = _charger_lot_materiel(session, ids, scope, verrou=verrou)
    reformables: list[Asset] = []
    refuses: list[dict] = []
    for aid in ids:
        obj = locked[aid]
        raison = _raison_refus_reforme_materiel(obj)
        if raison:
            refuses.append({"id": aid, "raison": raison, "identifiant": obj.identifiant_interne})
        else:
            reformables.append(obj)
    etat = empreinte_etat({
        "ids": ids,
        "reformables": [
            (a.id, a.statut.value, a.entite_id, a.identifiant_interne, a.type)
            for a in reformables
        ],
        "refuses": [(r["id"], r["raison"]) for r in refuses],
    })
    return reformables, refuses, etat


def _preparer_lot_reforme_materiel(session: Session, item: dict, scope) -> dict:
    ids = regles.ids_uniques(item["ids"])
    reformables, refuses, etat = _analyser_lot_reforme_materiel(session, ids, scope, verrou=False)
    ents = _entites(session)
    elements = [
        {
            "id": a.id,
            "identifiant_interne": a.identifiant_interne,
            "type": a.type,
            "statut": a.statut.value,
            "entite_code": ents.get(a.entite_id) if a.entite_id is not None else None,
        }
        for a in reformables
    ]
    contenu = {
        "ids": ids,
        "a_reformer": len(reformables),
        "refuses": len(refuses),
        "elements": elements,
        "refus_details": refuses,
    }
    apercu = {
        "reformes": [a.id for a in reformables],
        "refuses": refuses,
        "a_reformer": len(reformables),
    }
    resultat = MODIFIE if reformables else INCHANGE
    return {"resultat": resultat, "id": 0, "etat": etat, "contenu": contenu, "apercu": apercu}


def _executer_lot_reforme_materiel(session: Session, contenu: dict, scope, etat_attendu: str | None) -> dict:
    ids = regles.ids_uniques(contenu["ids"])
    reformables, _, etat = _analyser_lot_reforme_materiel(session, ids, scope, verrou=True)
    if not reformables or etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    reformes_ids = [a.id for a in reformables]
    assets_ui.reformer_actifs_dans_transaction(session, reformables)
    return {
        "resultat": MODIFIE,
        "id": 0,
        "etat": etat,
        "traces": [("modification", f"assets/{aid}", "champs: statut") for aid in reformes_ids],
    }


# --- Piece jointe d'un ticket ---

def _etat_piece_jointe(ticket: Ticket, att: Attachment) -> str:
    return empreinte_etat({
        "ticket_id": ticket.id,
        "reference": ticket.reference,
        "statut": ticket.statut,
        "niveau_securite": ticket.niveau_securite,
        "entite_id": ticket.entite_id,
        "pj_id": att.id,
        "sha256": att.sha256,
        "size_bytes": att.size_bytes,
        "mime_type": att.mime_type,
    })


def _preparer_piece_jointe(session: Session, item: dict, scope) -> dict:
    ref = str(item.get("reference") or "").strip().upper()
    pj_id = int(item["pj_id"])
    ticket = session.exec(
        select(Ticket).where(func.upper(Ticket.reference) == ref, Ticket.anonymise_le.is_(None))
    ).first()
    if ticket is None or not scope.allows(ticket.entite_id):
        raise arrivees.Refus(404, "Ticket introuvable")
    # Aligne sur GET /v1/tickets/{reference}/pieces-jointes/{pj_id} : ticket sensible exclu (404 uniforme).
    if ticket.niveau_securite in TICKET_SENSIBLE:
        raise arrivees.Refus(404, "Pièce jointe introuvable")
    if ticket.statut in tickets_svc.STATUTS_FINAUX:
        raise arrivees.Refus(409, "Impossible de supprimer une pièce jointe sur un ticket fermé ou annulé")
    att = session.get(Attachment, pj_id)
    if att is None or att.entity_type != "ticket" or att.entity_id != ticket.id:
        raise arrivees.Refus(404, "Pièce jointe introuvable")
    ents = _entites(session)
    entite_code = ents.get(ticket.entite_id) if ticket.entite_id is not None else None
    # Minimisation RGPD : jamais display_name (nom de fichier libre pouvant contenir des donnees personnelles).
    contenu = {
        "reference": ticket.reference,
        "pj_id": att.id,
        "mime_type": att.mime_type,
        "taille": att.size_bytes,
        "sha256": att.sha256,
        "entite_code": entite_code,
    }
    apercu = {k: v for k, v in contenu.items() if k != "entite_code"}
    return {
        "resultat": SUPPRIME,
        "id": att.id,
        "etat": _etat_piece_jointe(ticket, att),
        "contenu": contenu,
        "apercu": apercu,
    }


def _executer_piece_jointe(session: Session, contenu: dict, scope, etat_attendu: str | None) -> dict:
    ref = str(contenu.get("reference") or "").strip().upper()
    pj_id = int(contenu["pj_id"])
    ticket = session.exec(
        select(Ticket).where(func.upper(Ticket.reference) == ref, Ticket.anonymise_le.is_(None)).with_for_update()
    ).first()
    if ticket is None:
        raise arrivees.Refus(409, "situation modifiee")
    if not scope.allows(ticket.entite_id):
        raise arrivees.Refus(404, "hors perimetre")
    if ticket.niveau_securite in TICKET_SENSIBLE or ticket.statut in tickets_svc.STATUTS_FINAUX:
        raise arrivees.Refus(409, "situation modifiee")
    att = session.exec(select(Attachment).where(Attachment.id == pj_id).with_for_update()).first()
    if att is None or att.entity_type != "ticket" or att.entity_id != ticket.id:
        raise arrivees.Refus(409, "situation modifiee")
    etat = _etat_piece_jointe(ticket, att)
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    storage_ref, digest = att.storage_ref, att.sha256
    session.delete(att)
    session.flush()
    return {
        "resultat": SUPPRIME,
        "id": pj_id,
        "etat": etat,
        "piece_jointe_a_supprimer": {"storage_ref": storage_ref, "sha256": digest},
        "traces": [("pj_suppression", ticket.reference, f"sha256={digest}")],
    }


# --- Points d'entree ---

def preparer(session: Session, genre: str, item: dict, scope, *, profil: str) -> dict:
    """Simule une suppression ou reforme /v1 sans effet en base ni sur les fichiers."""
    _verifier_role(profil)
    if genre == regles.SALARIE_SUPPRESSION:
        return _preparer_salarie(session, item, scope)
    if genre == regles.SALARIES_SUPPRESSION_LOT:
        return _preparer_lot_salaries(session, item, scope)
    if genre == regles.MATERIEL_SUPPRESSION:
        return _preparer_materiel(session, item, scope)
    if genre == regles.MATERIEL_SUPPRESSION_LOT:
        return _preparer_lot_suppression_materiel(session, item, scope)
    if genre == regles.MATERIEL_REFORME_LOT:
        return _preparer_lot_reforme_materiel(session, item, scope)
    if genre == regles.PIECE_JOINTE_SUPPRESSION:
        return _preparer_piece_jointe(session, item, scope)
    raise ValueError(f"Genre inconnu : {genre}")


def executer(session: Session, genre: str, contenu: dict, scope, *, profil: str,
             etat_attendu: str | None = None) -> dict:
    """Execute la suppression ou reforme dans la transaction de confirmations.valider() apres verrous et controle d'etat."""
    _verifier_role(profil)
    if genre == regles.SALARIE_SUPPRESSION:
        return _executer_salarie(session, contenu, scope, etat_attendu)
    if genre == regles.SALARIES_SUPPRESSION_LOT:
        return _executer_lot_salaries(session, contenu, scope, etat_attendu)
    if genre == regles.MATERIEL_SUPPRESSION:
        return _executer_materiel(session, contenu, scope, etat_attendu)
    if genre == regles.MATERIEL_SUPPRESSION_LOT:
        return _executer_lot_suppression_materiel(session, contenu, scope, etat_attendu)
    if genre == regles.MATERIEL_REFORME_LOT:
        return _executer_lot_reforme_materiel(session, contenu, scope, etat_attendu)
    if genre == regles.PIECE_JOINTE_SUPPRESSION:
        return _executer_piece_jointe(session, contenu, scope, etat_attendu)
    raise ValueError(f"Genre inconnu : {genre}")
