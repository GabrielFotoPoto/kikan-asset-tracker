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

"""Proposition de l'IA locale sur un ticket venu d'un mail (lot 16a).

Kikan n'appelle jamais l'IA : le flux envoie la proposition, une personne l'applique ou l'ecarte. Les valeurs recues sont une
donnee non fiable : listes fermees, titre borne et nettoye, jamais journalisees. Verrou du ticket (rang 7) avant toute lecture
de la proposition : receptions et decisions d'un meme ticket passent l'une apres l'autre.
"""
from fastapi import HTTPException
from sqlmodel import Session, select

from . import resultats, tickets as svc
from .audit import audit
from .auth import audit_actor
from .charte import assainir_texte
from .models import Account, Ticket, TicketNature, TicketPropositionIA, utcnow

A_VERIFIER = "a_verifier"
APPLIQUEE = "appliquee"
ECARTEE = "ecartee"
INDISPONIBLE = "indisponible"
CHAMPS = ("nature_code", "criticite", "titre")
TITRE_MAX = 200

CHANGE_ENTRE_TEMPS = "Le ticket a changé entre-temps"
AUCUNE_VALEUR = "Aucun champ valable dans la proposition"
INDISPONIBLE_SEUL = "Une réponse indisponible ne porte aucun champ"
CHAMP_NON_PROPOSE = "Aucune valeur proposée à appliquer pour ce champ"
NATURE_INTERDITE = "Cette nature ne peut pas être appliquée depuis une proposition"
# Une seule reponse pour un ticket clos, de securite, une proposition deja traitee ou un "indisponible" arrive apres une
# proposition en attente : elle ne dit pas lequel.
_INCHANGE = {"resultat": resultats.INCHANGE, "version": None, "champs_retenus": [], "champs_ignores": []}


def _verrouiller_ticket(session: Session, ticket_id: int) -> Ticket:
    # populate_existing : l'etat compare a ce que la personne a vu doit etre celui d'apres l'attente du verrou.
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()
                          .execution_options(populate_existing=True)).first()
    if ticket is None or ticket.anonymise_le is not None:
        raise HTTPException(404, "Not Found")
    return ticket


def _nature(session: Session, code: str) -> TicketNature | None:
    """Nature active et sans suivi de correctif ; une nature de securite est retenue mais n'est jamais applicable."""
    nature = session.exec(select(TicketNature).where(TicketNature.code == code)).first()
    if nature is None or not nature.actif or nature.suivi_correctif:
        return None
    return nature


def _titre_sur_une_ligne(titre: str) -> str | None:
    propre = " ".join(assainir_texte(titre, invisibles=True).split())
    return propre if 0 < len(propre) <= TITRE_MAX else None


def _trier(session: Session, nature_code, criticite, titre) -> tuple[dict, list[str], list[str]]:
    """(colonnes a enregistrer, champs retenus, champs ignores)."""
    colonnes: dict[str, str | None] = dict.fromkeys(("nature_code", "nature_securite_code", "criticite", "titre"))
    retenus, ignores = [], []
    nature = _nature(session, nature_code) if nature_code is not None else None
    valides = {
        "nature_code": nature.code if nature else None,
        "criticite": criticite if criticite in svc.CRITICITES else None,
        "titre": _titre_sur_une_ligne(titre) if titre is not None else None,
    }
    for champ, recu in (("nature_code", nature_code), ("criticite", criticite), ("titre", titre)):
        if recu is None:
            continue
        if valides[champ] is None:
            ignores.append(champ)
            continue
        retenus.append(champ)
        colonne = "nature_securite_code" if champ == "nature_code" and nature.signale_securite else champ
        colonnes[colonne] = valides[champ]
    return colonnes, retenus, ignores


def recevoir(session: Session, ticket_id: int, *, acteur: str, indisponible: bool = False, nature_code: str | None = None,
             criticite: str | None = None, titre: str | None = None, modele: str | None = None) -> dict:
    """Enregistre ou remplace la proposition d'un ticket. Ne modifie jamais le ticket. L'appelant a verifie le droit, le
    perimetre et l'origine du ticket."""
    if indisponible and any(v is not None for v in (nature_code, criticite, titre, modele)):
        raise HTTPException(422, INDISPONIBLE_SEUL)
    ticket = _verrouiller_ticket(session, ticket_id)
    ligne = session.get(TicketPropositionIA, ticket.id)
    if (ticket.statut in svc.STATUTS_FINAUX or ticket.niveau_securite in ("signale", "incident")
            or (ligne is not None and ligne.statut in (APPLIQUEE, ECARTEE))
            or (indisponible and ligne is not None and ligne.statut == A_VERIFIER)):
        session.commit()   # rend le verrou
        return dict(_INCHANGE)
    colonnes, retenus, ignores = _trier(session, nature_code, criticite, titre)
    if not indisponible and not retenus:
        raise HTTPException(422, AUCUNE_VALEUR)
    if ligne is None:
        ligne = TicketPropositionIA(ticket_id=ticket.id, version=0, statut=A_VERIFIER)
    ligne.version += 1
    ligne.statut = INDISPONIBLE if indisponible else A_VERIFIER
    for colonne, valeur in colonnes.items():
        setattr(ligne, colonne, valeur)
    ligne.modele = modele
    ligne.recue_le = utcnow()
    session.add(ligne)
    reference, version = ticket.reference, ligne.version
    session.commit()
    detail = INDISPONIBLE if indisponible else f"retenus={','.join(retenus)} ignores={','.join(ignores) or '-'}"
    audit(acteur, "ticket_proposition_ia_recue", target=reference, detail=detail)
    return {"resultat": "enregistree", "version": version, "champs_retenus": retenus, "champs_ignores": ignores}


def lire(session: Session, ticket_id: int) -> dict | None:
    """Vue de l'informatique : la proposition telle qu'enregistree, avec les libelles de nature et l'auteur de la decision."""
    ligne = session.get(TicketPropositionIA, ticket_id)
    if ligne is None:
        return None
    codes = [c for c in (ligne.nature_code, ligne.nature_securite_code) if c]
    libelles = {n.code: n.libelle for n in session.exec(select(TicketNature).where(TicketNature.code.in_(codes))).all()}
    compte = session.get(Account, ligne.traitee_par_account_id) if ligne.traitee_par_account_id else None
    return {
        "version": ligne.version,
        "statut": ligne.statut,
        "nature_code": ligne.nature_code,
        "nature_libelle": libelles.get(ligne.nature_code),
        "nature_securite_code": ligne.nature_securite_code,
        "nature_securite_libelle": libelles.get(ligne.nature_securite_code),
        "criticite": ligne.criticite,
        "titre": ligne.titre,
        "modele": ligne.modele,
        "recue_le": ligne.recue_le.isoformat(),
        "traitee_par": (compte.nom_affiche or compte.username) if compte else None,
        "traitee_le": ligne.traitee_le.isoformat() if ligne.traitee_le else None,
        "champs_appliques": [c for c in ligne.champs_appliques.split(",") if c],
        "titre_precedent": ligne.titre_precedent,
    }


def _ouvrir_decision(session: Session, account: Account, ticket_id: int, version: int,
                     statut: str) -> tuple[Ticket, TicketPropositionIA]:
    """Ticket puis proposition, tous deux dans l'etat attendu par la personne ; sinon 404 ou 409, sans rien ecrire."""
    svc.retenir_comptes(session, account.id)  # la proposition est signee de ce compte : avant le ticket (app/ordre_verrous.py)
    ticket = _verrouiller_ticket(session, ticket_id)
    ligne = session.get(TicketPropositionIA, ticket.id)
    if ligne is None:
        raise HTTPException(404, "Not Found")
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, "Un ticket fermé ou annulé ne peut plus être modifié")
    if ligne.version != version or ligne.statut != statut:
        raise HTTPException(409, CHANGE_ENTRE_TEMPS)
    return ticket, ligne


def _terminer(session: Session, ticket: Ticket, ligne: TicketPropositionIA, account: Account, action: str,
              detail: str | None = None, audit_importance: str | None = None) -> Ticket:
    session.add(ligne)
    session.commit()
    session.refresh(ticket)
    acteur = audit_actor(account)
    audit(acteur, action, target=ticket.reference, detail=detail)
    if audit_importance:
        audit(acteur, "ticket_correctif_importance", target=ticket.reference, detail=audit_importance)
    return ticket


def appliquer(session: Session, account: Account, ticket_id: int, version: int, champs: dict[str, str | None]) -> Ticket:
    """Ecrit les champs choisis. `champs` porte, pour chacun, la valeur actuelle vue a l'ecran."""
    ticket, ligne = _ouvrir_decision(session, account, ticket_id, version, A_VERIFIER)
    if not champs or any(c not in CHAMPS or getattr(ligne, c) is None for c in champs):
        raise HTTPException(422, CHAMP_NON_PROPOSE)
    if any(getattr(ticket, c) != vu for c, vu in champs.items()):
        raise HTTPException(409, CHANGE_ENTRE_TEMPS)
    if "nature_code" in champs:
        nature = _nature(session, ligne.nature_code)
        if nature is None or nature.signale_securite:
            raise HTTPException(422, NATURE_INTERDITE)
    changes = {c: getattr(ligne, c) for c in CHAMPS if c in champs and getattr(ligne, c) != getattr(ticket, c)}
    details = []
    if "nature_code" in changes:
        details.append(f"nature={ticket.nature_code}->{changes['nature_code']}")
    if "criticite" in changes:
        details.append(f"criticite={ticket.criticite}->{changes['criticite']}")
    if "titre" in changes:
        details.append("titre modifié")
        ligne.titre_precedent = ticket.titre
    sortie: dict[str, str] = {}
    # La criticite est transmise meme egale a l'actuelle : sur un correctif suivi, la choisir enregistre l'importance.
    svc.modifier_ticket(session, account, ticket.id, nature_code=changes.get("nature_code"),
                        criticite=ligne.criticite if "criticite" in champs else None, titre=changes.get("titre"),
                        titre_fourni="titre" in changes, commit=False, audit_out=sortie)
    importance = sortie.get("ticket_correctif_importance")
    ligne.statut = APPLIQUEE
    ligne.champs_appliques = ",".join(c for c in CHAMPS if c in changes or (c == "criticite" and importance))
    ligne.traitee_par_account_id = account.id
    ligne.traitee_le = utcnow()
    return _terminer(session, ticket, ligne, account, "ticket_proposition_ia_appliquee", ", ".join(details) or None,
                     importance)


def ecarter(session: Session, account: Account, ticket_id: int, version: int) -> Ticket:
    ticket, ligne = _ouvrir_decision(session, account, ticket_id, version, A_VERIFIER)
    ligne.statut = ECARTEE
    ligne.traitee_par_account_id = account.id
    ligne.traitee_le = utcnow()
    return _terminer(session, ticket, ligne, account, "ticket_proposition_ia_ecartee")


def retablir_titre(session: Session, account: Account, ticket_id: int, version: int) -> Ticket:
    """Le titre n'a pas d'autre champ de saisie : son application doit etre reversible, tant que rien d'autre ne l'a change."""
    ticket, ligne = _ouvrir_decision(session, account, ticket_id, version, APPLIQUEE)
    appliques = ligne.champs_appliques.split(",")
    if "titre" not in appliques or ticket.titre != ligne.titre:
        raise HTTPException(409, CHANGE_ENTRE_TEMPS)
    svc.modifier_ticket(session, account, ticket.id, titre=ligne.titre_precedent, titre_fourni=True, commit=False)
    ligne.champs_appliques = ",".join(c for c in appliques if c != "titre")
    ligne.titre_precedent = None
    return _terminer(session, ticket, ligne, account, "ticket_proposition_ia_titre_retabli")
