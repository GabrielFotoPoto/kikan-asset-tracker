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
"""Appareils d'un ticket de correctif (lot T2) : materiel du parc ou ligne libre, groupe pilote, deploiement general, resultats.

Une liste d'appareils vulnerables est une carte d'attaque : role informatique seul, jamais de nom ni d'identifiant d'appareil dans
le journal d'audit (numeros de ligne seulement). Les ecritures ne valident pas la transaction : l'appelant ecrit les traces avec
correctifs.tracer puis commit. La ligne du ticket est verrouillee avant toute ligne d'appareil.
"""
import re
from datetime import date

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, and_, func, or_, select

from . import correctifs, correctifs_traitement as traitement, tickets as svc
from .docname import jour_local
from .models import Account, Asset, AssetStatus, Ticket, TicketCorrectif, TicketCorrectifAppareil, utcnow
from .scope import Scope

AJOUT_MAX = 500
TICKET_MAX = 2000
LIBELLE_MAX = 200
OUTIL_MAX = 100
IDENTIFIANTS_MAX = 20_000
_CITES_MAX = 20
_SEPARATEURS = re.compile(r"[\n\r\t,;]+")


def _cites(valeurs) -> str:
    valeurs = [str(v) for v in valeurs]
    suite = f" (+{len(valeurs) - _CITES_MAX})" if len(valeurs) > _CITES_MAX else ""
    return ", ".join(valeurs[:_CITES_MAX]) + suite


def _numeros(ids) -> str:
    ids = sorted(ids)
    suite = f",+{len(ids) - 100}" if len(ids) > 100 else ""
    return ",".join(str(i) for i in ids[:100]) + suite


def _suivi_ouvert(session: Session, ticket_id: int) -> tuple[Ticket, TicketCorrectif]:
    """Relu sous verrou : un ticket anonymise, ferme ou sorti du suivi pendant l'attente n'est pas ecrit."""
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()
                          .execution_options(populate_existing=True)).first()
    if ticket is None or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    cor = correctifs._suivi_actif(session, ticket.id)
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, "Un ticket fermé ou annulé ne peut plus être modifié")
    return ticket, cor


def _lignes_visibles(session: Session, ticket_id: int, scope: Scope) -> list[tuple[TicketCorrectifAppareil, Asset | None]]:
    """Une ligne libre suit le ticket ; une ligne de materiel suit aussi l'entite de ce materiel."""
    lignes = session.exec(
        select(TicketCorrectifAppareil, Asset).join(Asset, Asset.id == TicketCorrectifAppareil.asset_id, isouter=True)
        .where(TicketCorrectifAppareil.ticket_id == ticket_id).order_by(TicketCorrectifAppareil.id)
        .execution_options(populate_existing=True)).all()
    return [(ligne, actif) for ligne, actif in lignes if actif is None or scope.allows(actif.entite_id)]


def _ligne(session: Session, ticket_id: int, ligne_id: int, scope: Scope) -> TicketCorrectifAppareil:
    for ligne, _ in _lignes_visibles(session, ticket_id, scope):
        if ligne.id == ligne_id:
            return ligne
    raise HTTPException(404, "Ligne d'appareil introuvable")


def _restantes(session: Session, ticket_id: int) -> list[tuple[TicketCorrectifAppareil, Asset | None]]:
    return [(ligne, actif) for ligne, actif in session.exec(
        select(TicketCorrectifAppareil, Asset).join(Asset, Asset.id == TicketCorrectifAppareil.asset_id, isouter=True)
        .where(TicketCorrectifAppareil.ticket_id == ticket_id,
               TicketCorrectifAppareil.etat.notin_(traitement.SOLDES))).all()]


def refuser_resolution(session: Session, ticket_id: int, scope: Scope | None) -> None:
    """Le nombre n'est donne qu'a qui peut lire la liste (scope), et seulement pour les appareils qu'il voit."""
    cor = session.exec(select(TicketCorrectif.actif).where(TicketCorrectif.ticket_id == ticket_id)).first()
    if cor:
        refuser_restants(session, ticket_id, scope)


def refuser_restants(session: Session, ticket_id: int, scope: Scope | None) -> None:
    """Meme refus, pour un appelant qui sait le suivi actif sans que ce soit encore ecrit."""
    restantes = _restantes(session, ticket_id)
    if not restantes:
        return
    visibles = sum(scope is not None and (actif is None or scope.allows(actif.entite_id)) for _, actif in restantes)
    if visibles:
        raise HTTPException(409, f"Appareils restant à traiter : {visibles}. Le ticket ne peut pas être résolu")
    raise HTTPException(409, "Des appareils restent à traiter : le ticket ne peut pas être résolu")


def _toucher(session: Session, ticket: Ticket) -> None:
    ticket.maj_le = utcnow()
    session.add(ticket)
    session.flush()
    if ticket.statut == "resolu" and _restantes(session, ticket.id):
        raise HTTPException(409, "Ticket résolu : rouvrez-le avant de laisser un appareil à traiter")


# --- Lecture ---

def lister(session: Session, ticket_id: int, scope: Scope, account: Account | None = None) -> dict:
    correctifs._suivi_actif(session, ticket_id)
    lignes = _lignes_visibles(session, ticket_id, scope)
    cor = session.get(TicketCorrectif, ticket_id)
    techniciens = {i for ligne, _ in lignes if (i := ligne.technicien_account_id)}
    noms = dict(session.exec(select(Account.id, Account.nom_affiche).where(Account.id.in_(techniciens))).all())
    appareils = [{
        "id": ligne.id, "asset_id": ligne.asset_id, "libelle": ligne.libelle,
        "materiel": None if actif is None else {c: getattr(actif, c) for c in
                                                ("identifiant_interne", "type", "marque", "modele", "numero_serie")},
        "pilote": ligne.pilote, "etat": ligne.etat, "resultat_le": ligne.resultat_le, "antecedent": ligne.antecedent,
        "pris_par_un_autre": traitement.pris_par_un_autre(ligne, account),
        "technicien": noms.get(ligne.technicien_account_id),
        **{champ: getattr(ligne, champ) for champ in ("cause", "action", "motif", "date_revue", "relance_le")},
    } for ligne, actif in lignes]
    etats = [ligne.etat for ligne, _ in lignes]
    return {
        "appareils": appareils,
        "total": sum(e != "non_concerne" for e in etats),
        "a_faire": etats.count("a_faire"),
        "en_echec": etats.count("en_echec"),
        "corriges": etats.count("corrige"),
        "corriges_a_temps": sum(l.etat == "corrige" and l.resultat_le is not None and l.resultat_le <= cor.echeance_le
                                for l, _ in lignes),
        "a_traiter": sum(e in traitement.FILE for e in etats),
        "restants": sum(e not in traitement.SOLDES for e in etats),
        "exceptions": etats.count("exception"),
        "non_concernes": etats.count("non_concerne"),
        "pilotes": sum(ligne.pilote for ligne, _ in lignes),
        "outil": cor.outil,
    }


# --- Ajout ---

class MaterielInconnu(HTTPException):
    """422 a l'ecran et pour un jeton outil ; un assistant le recoit en 404 sans les valeurs saisies (#756)."""

    def __init__(self, detail: str, *, hors_perimetre: bool = False):
        super().__init__(422, detail)
        self.hors_perimetre = hors_perimetre


def _actifs_par_ids(session: Session, ids: list[int], scope: Scope) -> list[int]:
    trouves = {a.id for a in session.exec(select(Asset).where(Asset.id.in_(ids))).all() if scope.allows(a.entite_id)}
    inconnus = [i for i in ids if i not in trouves]
    if inconnus:
        raise MaterielInconnu(f"Matériel inconnu : {_cites(inconnus)}. Rien n'a été ajouté")
    return ids


def _actifs_par_identifiants(session: Session, texte: str, scope: Scope) -> list[int]:
    """Identifiants colles : identifiant interne d'abord, puis numero de serie, sans tenir compte de la casse."""
    if len(texte) > IDENTIFIANTS_MAX:
        raise HTTPException(422, "Liste d'identifiants trop longue")
    if "\x00" in texte:
        raise HTTPException(422, "Caractère nul refusé")
    saisis = {v.lower(): v for morceau in _SEPARATEURS.split(texte) if (v := morceau.strip())}
    if len(saisis) > AJOUT_MAX:
        raise HTTPException(422, f"Trop d'appareils en une fois (max {AJOUT_MAX})")
    trouves: dict[str, int] = {}
    for colonne in (Asset.identifiant_interne, Asset.numero_serie):
        restants = [v for v in saisis if v not in trouves]
        stmt = scope.where(select(func.lower(colonne), Asset.id).where(func.lower(colonne).in_(restants)), Asset.entite_id)
        trouves.update(dict(session.exec(stmt).all()))
    inconnus = [brut for cle, brut in saisis.items() if cle not in trouves]
    if inconnus:
        raise MaterielInconnu(f"Identifiants inconnus : {_cites(inconnus)}. Rien n'a été ajouté")
    return [trouves[cle] for cle in saisis]


RETRAIT_APRES_ECHEC = "Cet appareil a connu un échec : terminez-le au lieu de le retirer"


def _laisses_de_cote(lignes: list[TicketCorrectifAppareil], rates: set[int]) -> dict:
    """Appareils que le deploiement general ne change pas, alors qu'on les attendrait traites : coches en echec mais deja dans la
    file, ou a faire mais deja en echec une fois."""
    etats = [ligne.etat for ligne in lignes if ligne.id in rates]
    return {"pris_en_charge": etats.count("a_la_main"), "relance": etats.count("relance"), "regression": etats.count("regression"),
            "deja_echoue": sum(l.etat == "a_faire" and l.antecedent is not None and l.id not in rates for l in lignes)}


def _libelle_propre(libelle: str | None) -> str | None:
    if libelle is None:
        return None
    if "\x00" in libelle:
        raise HTTPException(422, "Caractère nul refusé")
    propre = " ".join((svc.nettoyer_texte(libelle, LIBELLE_MAX, champ="libelle") or "").split())
    return propre or None


def resoudre(session: Session, asset_ids: list[int] | None, identifiants: str | None, scope: Scope) -> list[int]:
    """Materiels demandes, sans doublon, verifies dans le perimetre."""
    demandes = list(asset_ids or [])
    if demandes:
        _actifs_par_ids(session, demandes, scope)
    if identifiants:
        demandes += _actifs_par_identifiants(session, identifiants, scope)
    return list(dict.fromkeys(demandes))


def retenir_materiels(
    session: Session,
    ids: list[int],
    scope: Scope,
    *,
    refuser_reformes: bool = False,
) -> None:
    """Materiel avant ticket : la suppression d'un materiel verrouille dans ce sens (materiel puis lignes qui le citent).
    Relit entite_id (et statut si refuser_reformes) sous verrou FOR KEY SHARE : un materiel supprime, deplace hors
    portee ou reforme (voie EDR) pendant l'attente est refuse par MaterielInconnu."""
    if not ids:
        return
    verrouilles = session.exec(
        select(Asset.id, Asset.entite_id, Asset.statut)
        .where(Asset.id.in_(ids))
        .order_by(Asset.id)
        .with_for_update(read=True, key_share=True)
    ).all()
    hors = {aid for aid, entite_id, _ in verrouilles if not scope.allows(entite_id)}
    autorises = {
        aid
        for aid, entite_id, statut in verrouilles
        if scope.allows(entite_id) and (not refuser_reformes or statut != AssetStatus.reforme)
    }
    inconnus = [i for i in ids if i not in autorises]
    if inconnus:
        raise MaterielInconnu(
            f"Matériel inconnu : {_cites(inconnus)}. Rien n'a été ajouté",
            hors_perimetre=bool(hors),
        )


def ajouter(session: Session, account: Account | None, ticket_id: int, *, scope: Scope, asset_ids: list[int] | None = None,
            identifiants: str | None = None, libelle: str | None = None, libelles: list[str] | None = None,
            pilote: bool = False, refuser_reformes: bool = False) -> tuple[dict, list[tuple]]:
    libres: list[str] = []
    vus_libres: set[str] = set()
    for brut in ([libelle] if libelle is not None else []) + list(libelles or ()):
        propre = _libelle_propre(brut)
        if propre and propre.lower() not in vus_libres:
            vus_libres.add(propre.lower())
            libres.append(propre)
    demandes = resoudre(session, asset_ids, identifiants, scope)
    if not demandes and not libres:
        raise HTTPException(422, "Aucun appareil à ajouter")
    if len(demandes) + len(libres) > AJOUT_MAX:
        raise HTTPException(422, f"Trop d'appareils en une fois (max {AJOUT_MAX})")
    retenir_materiels(session, demandes, scope, refuser_reformes=refuser_reformes)
    ticket, _ = _suivi_ouvert(session, ticket_id)
    existantes = session.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == ticket.id)).all()
    deja = {ligne.asset_id for ligne in existantes}
    deja_libelles = {ligne.libelle.lower() for ligne in existantes if ligne.libelle}
    nouvelles = [TicketCorrectifAppareil(ticket_id=ticket.id, asset_id=i, pilote=pilote) for i in demandes if i not in deja]
    presentes = len(demandes) - len(nouvelles)
    for libre in libres:
        if libre.lower() in deja_libelles:
            presentes += 1
        else:
            nouvelles.append(TicketCorrectifAppareil(ticket_id=ticket.id, libelle=libre, pilote=pilote))
    if len(existantes) + len(nouvelles) > TICKET_MAX:
        raise HTTPException(422, f"Trop d'appareils sur ce ticket (max {TICKET_MAX})")
    session.add_all(nouvelles)
    try:
        _toucher(session, ticket)
    except IntegrityError as exc:
        raise HTTPException(409, "La liste des appareils vient de changer : rechargez le ticket") from exc
    ids = [ligne.id for ligne in nouvelles]
    traces = [("ticket_correctif_appareils_ajout", ticket.reference,
               f"lignes={_numeros(ids)}" + (" pilote" if pilote else ""))] if ids else []
    return {"ajoutes": len(ids), "deja_presents": presentes, "lignes": ids}, traces


# --- Ligne ---

def modifier_ligne(session: Session, account: Account | None, ticket_id: int, ligne_id: int, *, scope: Scope,
                   pilote: bool | None = None, etat: str | None = None, **demande) -> tuple[dict, list[tuple]]:
    """Marque pilote et resultat d'une ligne. demande : cause, action, motif, date_revue, date_resultat, technicien_id."""
    saisie = any(valeur is not None for valeur in demande.values())
    if etat is None and saisie:
        raise HTTPException(422, "Indiquez le résultat que ces champs accompagnent")
    if pilote is None and etat is None:
        raise HTTPException(422, "Aucun champ à modifier")
    if etat is not None and etat not in traitement.ETATS:
        raise HTTPException(422, "État d'appareil invalide")
    # Les comptes que la ligne va citer, avant le ticket (rang 4).
    svc.retenir_comptes(session, account.id if account is not None else None, demande.get("technicien_id"))
    ticket, _ = _suivi_ouvert(session, ticket_id)
    ligne = _ligne(session, ticket.id, ligne_id, scope)
    changes = []
    avant = ligne.model_dump()
    libere = etat == "a_faire" and traitement.pris_par_un_autre(ligne, account)
    if etat is not None and traitement.appliquer(session, account, ligne, etat, demande,
                                                 jour_min=jour_local(ticket.cree_le), aujourd_hui=jour_local()):
        changes.append(f"etat={etat}" + (f" cause={ligne.cause}" if ligne.cause else ""))
        if libere:
            changes.append("libere=oui")
        if avant["etat"] == etat and etat in traitement.SOLDES:   # noms des champs corriges, jamais leur contenu
            corriges = sorted(c for c, v in ligne.model_dump().items() if v != avant[c])
            changes.append("correction=" + ",".join(corriges))
    if pilote is not None and pilote != ligne.pilote:
        ligne.pilote = pilote
        changes.append(f"pilote={'oui' if pilote else 'non'}")
    traces = []
    if changes:
        session.add(ligne)
        _toucher(session, ticket)
        traces = [("ticket_correctif_appareil_resultat", ticket.reference, f"ligne={ligne.id} {' '.join(changes)}")]
    return {"id": ligne.id, "etat": ligne.etat, "pilote": ligne.pilote}, traces


def retirer_ligne(session: Session, account: Account | None, ticket_id: int, ligne_id: int, *,
                  scope: Scope) -> tuple[dict, list[tuple]]:
    ticket, _ = _suivi_ouvert(session, ticket_id)
    ligne = _ligne(session, ticket.id, ligne_id, scope)
    # Retirer puis rajouter effacerait la prise en charge d'un autre et la memoire d'un echec.
    if traitement.pris_par_un_autre(ligne, account):
        raise HTTPException(409, traitement.DEJA_PRIS)
    if ligne.antecedent is not None:
        raise HTTPException(409, RETRAIT_APRES_ECHEC)
    session.delete(ligne)
    _toucher(session, ticket)
    return {"id": ligne_id}, [("ticket_correctif_appareil_retrait", ticket.reference, f"ligne={ligne_id}")]


# --- Suppression de plusieurs materiels ---

def verrouiller_materiels(session: Session, actifs_ids: list[int]) -> None:
    """Rang des materiels, avant les tickets : un ajout d'appareils les prend dans ce sens."""
    session.exec(select(Asset.id).where(Asset.id.in_(actifs_ids)).order_by(Asset.id).with_for_update()).all()


def verrouiller_tickets(session: Session, actifs_ids: list[int], salaries_ids: list[int] = ()) -> None:
    """Tickets qui citent ces materiels, par leurs lignes ou par tickets.asset_id, et tickets des salaries : une seule requete par
    identifiant, apres les materiels."""
    cites = [Ticket.asset_id.in_(actifs_ids), Ticket.id.in_(
        select(TicketCorrectifAppareil.ticket_id).where(TicketCorrectifAppareil.asset_id.in_(actifs_ids)))]
    if salaries_ids:
        cites.append(and_(Ticket.user_id.in_(salaries_ids), Ticket.anonymise_le.is_(None)))
    session.exec(select(Ticket.id).where(or_(*cites)).order_by(Ticket.id).with_for_update()).all()


def verrouiller_avant_suppression(session: Session, actifs_ids: list[int]) -> None:
    """Materiels, tickets qui les citent puis lignes, chacun par identifiant. Deploiement et anonymisation tiennent le ticket avant
    ses lignes : sans cet ordre, la suppression et eux s'attendent (interblocage)."""
    verrouiller_materiels(session, actifs_ids)
    verrouiller_tickets(session, actifs_ids)
    session.exec(select(TicketCorrectifAppareil.id).where(TicketCorrectifAppareil.asset_id.in_(actifs_ids))
                 .order_by(TicketCorrectifAppareil.id).with_for_update()).all()


# --- Deploiement general ---

def _echecs_colles(lignes: list[tuple[TicketCorrectifAppareil, Asset | None]], texte: str) -> set[int]:
    """Identifiants colles rapportes aux seules lignes du ticket : identifiant interne, numero de serie ou ligne libre."""
    if "\x00" in texte:
        raise HTTPException(422, "Caractère nul refusé")
    connus: dict[str, int] = {}
    for colonne in ("identifiant_interne", "numero_serie"):
        for ligne, actif in lignes:
            if actif is not None and (valeur := getattr(actif, colonne)):
                connus.setdefault(valeur.lower(), ligne.id)
    for ligne, _ in lignes:
        if ligne.libelle:
            connus.setdefault(ligne.libelle.lower(), ligne.id)
    saisis = {v.lower(): v for morceau in _SEPARATEURS.split(texte) if (v := morceau.strip())}
    inconnus = [brut for cle, brut in saisis.items() if cle not in connus]
    if inconnus:
        raise HTTPException(422, f"Identifiants inconnus sur ce ticket : {_cites(inconnus)}. Rien n'a été modifié")
    return {connus[cle] for cle in saisis}


def bornes_deploiement(ticket: Ticket) -> dict:
    """Jours acceptes pour un deploiement, dans le fuseau de l'organisation : de l'ouverture du ticket a aujourd'hui."""
    return {"deploiement_min": jour_local(ticket.cree_le), "deploiement_max": jour_local()}


def deployer(session: Session, account: Account | None, ticket_id: int, *, scope: Scope, echecs: list[int],
             date_deploiement: date, outil: str, corriges_attendus: int,
             echecs_identifiants: str | None = None) -> tuple[dict, list[tuple]]:
    """Les echecs saisis passent en echec, les autres appareils encore « a faire » sont notes corriges. Un appareil deja dans la
    file (regression, relance, prise en charge) y reste tel quel. Le nombre annonce a la personne avant validation est verifie :
    une liste changee entre-temps n'est pas soldee a son insu."""
    propre = svc.nettoyer_texte(outil, OUTIL_MAX, champ="outil")
    if not propre:
        raise HTTPException(422, "Indiquez l'outil de déploiement")
    if "\x00" in propre:
        raise HTTPException(422, "Caractère nul refusé")
    svc.retenir_comptes(session, account.id if account is not None else None)   # technicien des lignes soldees (rang 4)
    ticket, cor = _suivi_ouvert(session, ticket_id)
    bornes = bornes_deploiement(ticket)
    if date_deploiement > bornes["deploiement_max"]:
        raise HTTPException(422, "La date du déploiement ne peut pas être dans le futur")
    if date_deploiement < bornes["deploiement_min"]:
        raise HTTPException(422, "La date du déploiement ne peut pas précéder l'ouverture du ticket")
    visibles = _lignes_visibles(session, ticket.id, scope)
    lignes = [ligne for ligne, _ in visibles]
    if not lignes:
        raise HTTPException(422, "Aucun appareil à traiter")
    par_id = {ligne.id: ligne for ligne in lignes}
    rates = set(echecs) | _echecs_colles(visibles, echecs_identifiants or "")
    refuses = [i for i in sorted(rates) if i not in par_id or par_id[i].etat in ("exception", "non_concerne")]
    if refuses:
        raise HTTPException(422, f"Lignes en échec inconnues ou hors traitement : {_cites(refuses)}. Rien n'a été modifié")
    # Un appareil qui a connu un echec ne se solde pas en masse : il attend sa cause et son action.
    corriges = [ligne for ligne in lignes if ligne.etat == "a_faire" and ligne.antecedent is None and ligne.id not in rates]
    if len(corriges) != corriges_attendus:
        raise HTTPException(409, f"{len(corriges)} appareils seraient notés corrigés, pas {corriges_attendus} : "
                                 "rechargez la liste puis confirmez")
    laisses = _laisses_de_cote(lignes, rates)   # avant les changements : les etats de depart
    echoues = [par_id[i] for i in sorted(rates) if par_id[i].etat in ("a_faire", "corrige", "en_echec")]
    for ligne in corriges + echoues:
        if ligne.etat == "corrige":
            ligne.cause = ligne.action = None
        ligne.etat = "corrige" if ligne.id not in rates else "regression" if ligne.antecedent == "regression" else "en_echec"
        if ligne.etat == "regression":
            ligne.cause = ligne.etat
        traitement.noter_echec(ligne)
        ligne.resultat_le = date_deploiement
        ligne.technicien_account_id = account.id if account else None
        session.add(ligne)
    cor.outil = propre
    session.add(cor)
    _toucher(session, ticket)
    detail = f"date={date_deploiement.isoformat()} corriges={len(corriges)} echecs={_numeros(rates)}"
    return ({"corriges": len(corriges), "en_echec": sum(ligne.etat == "en_echec" for ligne in lignes), "laisses": laisses},
            [("ticket_correctif_deploiement", ticket.reference, detail)])


# --- Anonymisation ---

def anonymiser(session: Session, cor: TicketCorrectif) -> None:
    """Efface les lignes et l'outil ; seuls les nombres restent, pour les statistiques."""
    lignes = session.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == cor.ticket_id)).all()
    cor.outil = None
    if not lignes:
        return
    corriges = [ligne for ligne in lignes if ligne.etat == "corrige"]
    cor.nb_appareils = sum(ligne.etat != "non_concerne" for ligne in lignes)
    cor.nb_corriges = len(corriges)
    cor.nb_corriges_a_temps = sum(ligne.resultat_le is not None and ligne.resultat_le <= cor.echeance_le for ligne in corriges)
    for ligne in lignes:
        session.delete(ligne)
