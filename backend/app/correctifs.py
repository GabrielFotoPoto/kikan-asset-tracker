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
"""Fiche du correctif d'un ticket en suivi (etape 2, lot T2) : lien de l'avis, titre, applicabilite, importance, correctif publie
ou non et contournement, saisis par l'informatique. Aucun appel sortant : le lien est seulement garde et affiche."""
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlmodel import Session, select

from . import arrivees, tickets as svc, tickets_securite_api
from .audit import audit
from .confirmation_regles import empreinte_etat, invisible
from .lectures_regles import TICKET_SENSIBLE
from .models import Account, Ticket, TicketCorrectif, utcnow
from .resultats import MODIFIE
from .scope import Scope

APPLICABILITES = ("concerne", "non_concerne", "a_analyser")
LIEN_MAX = 500
TEXTES_MAX = {"titre": 200, "analyse": 3000, "contournement": 3000}
CHAMPS_FICHE = ("lien", "titre", "applicabilite", "analyse", "contournement", "correctif_disponible")
# Une ecriture /v1 est refusee sur un ticket de securite, comme les autres ecritures courantes de tickets.
TICKET_SECURITE_RESERVE = "Ticket sécurité réservé à l'interface informatique"


def valider_lien(lien: str | None) -> str | None:
    """Adresse https affichable telle quelle, ou None si vide. La barre oblique inverse est refusee : un navigateur la lit comme
    « / », donc un autre hote que celui controle ici. Seuls les espaces ordinaires des extremites sont retires ; meme regle a
    l'ecran (support.js, lienHttps)."""
    brut = lien or ""
    propre = brut.strip(" ")
    if not propre and len(brut) <= LIEN_MAX:
        return None
    try:
        url = urlsplit(propre)
        url.port   # leve ValueError si le port est invalide
        valide = url.scheme == "https" and bool(url.hostname) and "@" not in url.netloc
    except ValueError:
        valide = False
    if not valide or len(brut) > LIEN_MAX or "\\" in propre or any(c.isspace() for c in propre) or invisible(propre):
        raise HTTPException(422, "Lien invalide : adresse https sans identifiants ni espace, 500 caractères au plus")
    return propre


def _valeurs_propres(champs: dict) -> dict:
    propres = {c: v for c, v in champs.items() if c in CHAMPS_FICHE}
    if "lien" in propres:
        propres["lien"] = valider_lien(propres["lien"])
    for champ, limite in TEXTES_MAX.items():
        if champ in propres:
            if "\x00" in (propres[champ] or ""):
                raise HTTPException(422, "Caractère nul refusé")
            propres[champ] = svc.nettoyer_texte(propres[champ], limite, champ=champ) or None
    return propres


def _suivi_actif(session: Session, ticket_id: int) -> TicketCorrectif:
    cor = session.exec(select(TicketCorrectif).where(TicketCorrectif.ticket_id == ticket_id)
                       .execution_options(populate_existing=True)).first()
    if cor is None or not cor.actif:
        raise HTTPException(404, "Aucun suivi de correctif sur ce ticket")
    return cor


def lire_fiche(session: Session, ticket: Ticket, *, masquer: bool = False) -> dict:
    """Fiche et echeance. masquer : textes libres et lien rendus vides (ticket de securite lu par /v1)."""
    cor = _suivi_actif(session, ticket.id)
    fiche = {c: getattr(cor, c) for c in CHAMPS_FICHE}
    if masquer:
        fiche.update(dict.fromkeys(("lien", *TEXTES_MAX)))
    return {
        "reference": ticket.reference,
        **svc.serialiser_correctif(cor, ticket=ticket),
        **fiche,
        "en_attente_correctif": cor.correctif_disponible is False and bool(cor.contournement),
    }


def _ecrire(session: Session, account: Account | None, ticket_id: int, champs: dict, actor_name: str | None) -> tuple[Ticket, list[tuple]]:
    """Ecrit sans valider la transaction. Rend le ticket et les traces d'audit a ecrire : noms des champs, jamais leur contenu."""
    # Relu sous verrou : un ticket anonymise ou change pendant l'attente ne doit pas etre ecrit d'apres son etat precedent.
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()
                          .execution_options(populate_existing=True)).first()
    if ticket is None or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    cor = _suivi_actif(session, ticket.id)
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, "Un ticket fermé ou annulé ne peut plus être modifié")
    propres = _valeurs_propres(champs)
    apres = {c: propres.get(c, getattr(cor, c)) for c in ("applicabilite", "analyse")}
    if apres["applicabilite"] == "non_concerne" and not apres["analyse"]:
        raise HTTPException(422, "Non concerné : indiquez le motif dans l'analyse d'applicabilité")

    traces = []
    if "importance_choisie" in champs and champs["importance_choisie"] != cor.importance_choisie:
        importance, audits = champs["importance_choisie"], {}
        svc.modifier_ticket(session, account, ticket.id, criticite=importance, importance_choisie_effacer=importance is None,
                            actor_name=actor_name, commit=False, audit_out=audits)
        traces += [(action, ticket.reference, detail) for action, detail in audits.items()]
    modifies = sorted(c for c, v in propres.items() if v != getattr(cor, c))
    if modifies:
        for champ in modifies:
            setattr(cor, champ, propres[champ])
        ticket.maj_le = utcnow()
        session.add(cor)
        session.add(ticket)
        traces.append(("ticket_correctif_fiche", ticket.reference, "champs=" + ",".join(modifies)))
    session.flush()
    return ticket, traces


def tracer(acteur: str, traces: list[tuple]) -> None:
    for action, reference, detail in traces:
        audit(acteur, action, target=reference, detail=detail)


def modifier_fiche(session: Session, account: Account, ticket_id: int, champs: dict) -> dict:
    # Tout est lu avant le commit : il libere le verrou, et le ticket ou le compte peuvent disparaitre aussitot apres.
    acteur = svc.audit_actor(account)
    ticket, traces = _ecrire(session, account, ticket_id, champs, None)
    fiche = lire_fiche(session, ticket)
    session.commit()
    tracer(acteur, traces)
    return fiche


def modifier_par_reference(session: Session, scope: Scope, reference: str, champs: dict, *, account: Account | None,
                           acteur: str) -> dict:
    """Ecriture /v1, sans commit ni trace : l'appelant ecrit `traces` apres le commit. La reponse ne porte aucune valeur de la fiche, ni meme « inchange » : un jeton limite a
    l'ecriture n'apprend rien de son contenu."""
    if not champs:
        raise arrivees.Refus(422, "Aucun champ à modifier")
    ticket = tickets_securite_api._trouver_ticket(session, scope, reference, verrou=True)
    if ticket.niveau_securite in TICKET_SENSIBLE:
        raise arrivees.Refus(403, TICKET_SECURITE_RESERVE)
    try:
        cor = _suivi_actif(session, ticket.id)
        etat = empreinte_etat({"statut": ticket.statut, "niveau_securite": ticket.niveau_securite, **cor.model_dump(mode="json")})
        ticket, traces = _ecrire(session, account, ticket.id, champs, acteur)
    except HTTPException as exc:
        raise arrivees.Refus(exc.status_code, str(exc.detail)) from exc
    return {"resultat": MODIFIE, "id": ticket.id, "reference": ticket.reference, "traces": traces, "etat": etat}
