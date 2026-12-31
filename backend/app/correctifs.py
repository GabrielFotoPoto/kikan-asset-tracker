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
"""Fiche du correctif d'un ticket en suivi (lot T2) : lien de l'avis, titre, applicabilite, importance, correctif publie
ou non, exploitation et contournement, saisis par l'informatique ; copie de l'avis CERT-FR, actualisee sur accord. La saisie
n'appelle jamais le lien ; seule l'actualisation relit l'avis (correctifs_import)."""
import json
from collections.abc import Callable
from urllib.parse import urlsplit

from fastapi import BackgroundTasks, HTTPException
from sqlmodel import Session, select

from . import arrivees, certfr, correctifs_import, tickets as svc, tickets_securite_api
from .audit import audit, ranger_dans_la_transaction, trace
from .confirmation_regles import empreinte_etat, invisible
from .lectures_regles import TICKET_SENSIBLE
from .models import Account, Ticket, TicketCorrectif, utcnow
from .resultats import INCHANGE, MODIFIE
from .scope import Scope

APPLICABILITES = ("concerne", "non_concerne", "a_analyser")
EXPLOITATIONS = ("aucune", "preuve_concept", "active")
LIEN_MAX = 500
TEXTES_MAX = {"titre": 200, "analyse": 3000, "contournement": 3000}
CHAMPS_FICHE = ("lien", "titre", "applicabilite", "analyse", "contournement", "correctif_disponible", "exploitation")
# Une ecriture /v1 est refusee sur un ticket de securite, comme les autres ecritures courantes de tickets.
TICKET_SECURITE_RESERVE = "Ticket sécurité réservé à l'interface informatique"
TICKET_CLOS = "Un ticket fermé ou annulé ne peut plus être modifié"
SANS_REFERENCE = "Aucune référence CERT-FR sur ce ticket"
AVIS_CHANGE = "L'avis a changé depuis l'aperçu : relancez « Actualiser »"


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


def _importance_proposee(cor: TicketCorrectif) -> dict | None:
    """Proposition seulement : l'importance choisie et l'echeance restent celles du technicien."""
    return {"valeur": "critique", "raison": "exploitation_active"} if cor.exploitation == "active" else None


def lire_fiche(session: Session, ticket: Ticket, *, masquer: bool = False) -> dict:
    """Fiche, echeance et avis importe. masquer : textes libres, lien et avis rendus vides (ticket de securite lu par /v1)."""
    cor = _suivi_actif(session, ticket.id)
    fiche = {c: getattr(cor, c) for c in CHAMPS_FICHE}
    avis = {"reference_certfr": cor.reference_certfr, "avis_copie_le": cor.avis_copie_le,
            "avis": correctifs_import.avec_source(session, cor.reference_certfr,
                                                  json.loads(cor.avis_copie) if cor.avis_copie else None)}
    if masquer:
        fiche.update(dict.fromkeys(("lien", *TEXTES_MAX)))
        avis = dict.fromkeys(avis)
    elif avis["avis_copie_le"]:
        avis["avis_copie_le"] = avis["avis_copie_le"].isoformat() + "Z"
    return {
        "reference": ticket.reference,
        **svc.serialiser_correctif(cor, ticket=ticket),
        **fiche,
        **avis,
        "en_attente_correctif": cor.correctif_disponible is False and bool(cor.contournement),
        "importance_proposee": _importance_proposee(cor),
        "import_certfr_actif": svc.correctif_import_certfr(session),
    }


def _ecrire(session: Session, account: Account | None, ticket_id: int, champs: dict, actor_name: str | None, *,
            peut_resoudre: bool, scope_appareils: Scope | None) -> tuple[Ticket, list[tuple], Callable | None]:
    """Ecrit sans valider la transaction. Rend le ticket, les traces d'audit a ecrire (noms des champs, jamais leur contenu) et,
    si « Non concerne » a resolu le ticket, l'avis au demandeur a envoyer apres le commit.
    peut_resoudre : l'appelant a le droit de changer le statut ; scope_appareils : voir tickets.changer_statut."""
    svc.retenir_comptes(session, account.id if account is not None else None)  # auteur du commentaire : avant le ticket
    # Relu sous verrou : un ticket anonymise ou change pendant l'attente ne doit pas etre ecrit d'apres son etat precedent.
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()
                          .execution_options(populate_existing=True)).first()
    if ticket is None or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    cor = _suivi_actif(session, ticket.id)
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, TICKET_CLOS)
    propres = _valeurs_propres(champs)
    apres = {c: propres.get(c, getattr(cor, c)) for c in ("applicabilite", "analyse")}
    if apres["applicabilite"] == "non_concerne" and not apres["analyse"]:
        raise HTTPException(422, "Non concerné : indiquez le motif dans l'analyse d'applicabilité")

    # Seul le passage a « Non concerne » resout : le reenregistrer sur un ticket rouvert ne le referme pas.
    resout = apres["applicabilite"] == "non_concerne" != cor.applicabilite and ticket.statut != "resolu"
    if resout and not peut_resoudre:
        raise HTTPException(403, "Droit insuffisant pour ce jeton")

    traces, avis = [], None
    # Le ticket n'est ecrit qu'une fois : un second UPDATE reverrouille ses cles etrangeres, dont le materiel, apres lui.
    with session.no_autoflush:
        if "importance_choisie" in champs and champs["importance_choisie"] != cor.importance_choisie:
            importance, audits = champs["importance_choisie"], {}
            svc.modifier_ticket(session, account, ticket.id, criticite=importance, importance_choisie_effacer=importance is None,
                                actor_name=actor_name, commit=False, flush=False, audit_out=audits)
            traces += [(action, ticket.reference, detail) for action, detail in audits.items()]
        modifies = sorted(c for c, v in propres.items() if v != getattr(cor, c))
        if modifies:
            for champ in modifies:
                setattr(cor, champ, propres[champ])
            ticket.maj_le = utcnow()
            session.add(cor)
            session.add(ticket)
            traces.append(("ticket_correctif_fiche", ticket.reference, "champs=" + ",".join(modifies)))
        if resout:
            ancien = ticket.statut
            svc.changer_statut(session, account, ticket.id, "resolu", actor_name=actor_name,
                               scope_appareils=scope_appareils, directement=True, commit=False)
            traces.append(("ticket_statut", ticket.reference, f"{ancien}->resolu"))
            avis = svc.avis_resolution(session, ticket)
    session.flush()
    return ticket, traces, avis


def tracer(session: Session, acteur: str, traces: list[tuple]) -> None:
    """A appeler avant le commit : les traces sont mises en file avec l'ecriture, qui aboutit meme journal occupe."""
    ranger_dans_la_transaction(session, [trace(acteur, action, target=reference, detail=detail)
                                         for action, reference, detail in traces])


def modifier_fiche(session: Session, account: Account, ticket_id: int, champs: dict, *, scope_appareils: Scope | None = None,
                   taches: BackgroundTasks | None = None) -> dict:
    # Tout est lu avant le commit : il libere le verrou, et le ticket ou le compte peuvent disparaitre aussitot apres.
    acteur = svc.audit_actor(account)
    ticket, traces, avis = _ecrire(session, account, ticket_id, champs, None, peut_resoudre=True,
                                   scope_appareils=scope_appareils)
    fiche = lire_fiche(session, ticket)
    tracer(session, acteur, traces)
    session.commit()
    if avis and taches is not None:
        taches.add_task(avis)
    return fiche


def modifier_par_reference(session: Session, scope: Scope, reference: str, champs: dict, *, account: Account | None,
                           acteur: str, peut_resoudre: bool = False, scope_appareils: Scope | None = None) -> dict:
    """Ecriture /v1, sans commit ni trace : l'appelant ecrit `traces` avant le commit. La reponse ne porte aucune valeur de la fiche, ni meme « inchange » : un jeton limite a
    l'ecriture n'apprend rien de son contenu."""
    if not champs:
        raise arrivees.Refus(422, "Aucun champ à modifier")
    svc.retenir_comptes(session, account.id if account is not None else None)  # avant le ticket (rang 4)
    ticket = tickets_securite_api._trouver_ticket(session, scope, reference, verrou=True)
    if ticket.niveau_securite in TICKET_SENSIBLE:
        raise arrivees.Refus(403, TICKET_SECURITE_RESERVE)
    try:
        cor = _suivi_actif(session, ticket.id)
        etat = empreinte_etat({"statut": ticket.statut, "niveau_securite": ticket.niveau_securite, **cor.model_dump(mode="json")})
        ticket, traces, avis = _ecrire(session, account, ticket.id, champs, acteur, peut_resoudre=peut_resoudre,
                                       scope_appareils=scope_appareils)
    except HTTPException as exc:
        raise arrivees.Refus(exc.status_code, str(exc.detail)) from exc
    return {"resultat": MODIFIE, "id": ticket.id, "reference": ticket.reference, "traces": traces, "etat": etat,
            "avis_resolution": avis}


def _actualisable(session: Session, ticket_id: int, *, verrou: bool, securite_refusee: bool) -> tuple[Ticket, TicketCorrectif]:
    requete = select(Ticket).where(Ticket.id == ticket_id).execution_options(populate_existing=True)
    ticket = session.exec(requete.with_for_update() if verrou else requete).first()
    if ticket is None or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    if securite_refusee and ticket.niveau_securite in TICKET_SENSIBLE:
        raise HTTPException(403, TICKET_SECURITE_RESERVE)
    cor = _suivi_actif(session, ticket.id)
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, TICKET_CLOS)
    if not cor.reference_certfr:
        raise HTTPException(409, SANS_REFERENCE)
    return ticket, cor


def _differences(ancienne: dict, nouvelle: dict) -> list[dict]:
    differences = [{"champ": c, "avant": ancienne.get(c), "apres": nouvelle.get(c)}
                   for c in certfr.CHAMPS_COMPARES if ancienne.get(c) != nouvelle.get(c)]
    if ancienne and not differences:
        differences = [
            {"champ": c,
             "avant": None if ancienne.get(c) is None else str(ancienne.get(c)),
             "apres": None if nouvelle.get(c) is None else str(nouvelle.get(c))}
            for c in certfr.CHAMPS_TOTAUX if ancienne.get(c) != nouvelle.get(c)
        ]
    return differences


def _etat_copie(ticket_id: int, cor: TicketCorrectif) -> str:
    return empreinte_etat({"ticket_id": ticket_id, "reference_certfr": cor.reference_certfr, "avis_copie": cor.avis_copie})


def _texte_avis(valeur) -> str | None:
    """Valeur d'un champ de l'avis telle que la carte la montre : un element de liste par ligne logique, sans mise en forme."""
    if isinstance(valeur, list):
        return ", ".join(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True) for v in valeur)
    return None if valeur is None else str(valeur)


def carte_actualisation(session: Session, ticket_id: int, rendu: dict) -> tuple[dict, str] | None:
    """Contenu de la carte qu'une personne validera pour un assistant, depuis le rendu de `actualiser` (appliquer faux) : les
    champs de l'avis qui changent, tels qu'ils seront ecrits, et l'empreinte de l'avis relu. None s'il n'y a rien a ecrire.
    Rend aussi l'etat de la copie du ticket, revu au clic."""
    if rendu["erreur"] or not rendu["differences"]:
        return None
    ticket, cor = _actualisable(session, ticket_id, verrou=False, securite_refusee=True)
    contenu = {"reference": ticket.reference, "reference_certfr": rendu["reference_certfr"],
               "empreinte_avis": rendu["empreinte"], "champs_modifies": [d["champ"] for d in rendu["differences"]],
               **{d["champ"]: _texte_avis(d["apres"]) for d in rendu["differences"]}}
    return contenu, _etat_copie(ticket.id, cor)


def appliquer_avis_relu(session: Session, scope: Scope, contenu: dict, nouvelle: dict | None) -> dict:
    """Clic sur la carte d'un assistant : ecrit l'avis relu avant les verrous (`nouvelle`, None s'il n'a pas pu l'etre) s'il
    est toujours celui de la carte. Sans commit ni trace : l'appelant ecrit `traces` avec le clic. Les saisies du technicien
    ne sont jamais touchees."""
    ticket = tickets_securite_api._trouver_ticket(session, scope, str(contenu.get("reference") or ""), verrou=True)
    try:
        ticket, cor = _actualisable(session, ticket.id, verrou=True, securite_refusee=True)
    except HTTPException as exc:
        raise arrivees.Refus(exc.status_code, str(exc.detail)) from exc
    reference = contenu.get("reference_certfr")
    if nouvelle is None or cor.reference_certfr != reference or empreinte_etat(nouvelle) != contenu.get("empreinte_avis"):
        return {"resultat": INCHANGE, "id": ticket.id, "message": AVIS_CHANGE}
    etat = _etat_copie(ticket.id, cor)
    cor.avis_copie, cor.avis_copie_le = json.dumps(nouvelle, ensure_ascii=False), utcnow()
    ticket.maj_le = utcnow()
    session.add(cor)
    session.add(ticket)
    return {"resultat": MODIFIE, "id": ticket.id, "reference": ticket.reference, "etat": etat,
            "traces": [("ticket_correctif_avis_actualisation", ticket.reference, reference)]}


def actualiser(session: Session, ticket_id: int, *, appliquer: bool, empreinte: str | None, acteur: str, cle: str,
               securite_refusee: bool = False) -> dict:
    """Relit l'avis et montre les differences avec la copie ; ne l'ecrit que sur accord, si l'avis est toujours celui montre
    (empreinte). Les saisies du technicien ne sont jamais touchees. Sert aussi a importer un avis non lu a la creation."""
    _, cor = _actualisable(session, ticket_id, verrou=False, securite_refusee=securite_refusee)
    if not svc.correctif_import_certfr(session):
        raise HTTPException(409, svc.IMPORT_DESACTIVE)
    reference = cor.reference_certfr
    nouvelle, erreur = correctifs_import.relire(session, reference, cle=cle)
    rendu = {"reference_certfr": reference, "differences": [], "empreinte": None, "applique": False, "erreur": erreur}
    if erreur:
        return rendu

    ticket, cor = _actualisable(session, ticket_id, verrou=appliquer, securite_refusee=securite_refusee)
    ancienne = json.loads(cor.avis_copie) if cor.avis_copie else {}
    rendu["empreinte"] = empreinte_etat(nouvelle)
    rendu["differences"] = _differences(ancienne, nouvelle)
    if not appliquer:
        return rendu
    if cor.reference_certfr != reference or empreinte != rendu["empreinte"]:
        raise HTTPException(409, AVIS_CHANGE)
    cor.avis_copie, cor.avis_copie_le = json.dumps(nouvelle, ensure_ascii=False), utcnow()
    ticket.maj_le = utcnow()
    session.add(cor)
    session.add(ticket)
    cible = ticket.reference
    session.commit()
    audit(acteur, "ticket_correctif_avis_actualisation", target=cible, detail=reference)
    return {**rendu, "applique": True}
