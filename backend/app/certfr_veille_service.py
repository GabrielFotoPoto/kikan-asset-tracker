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

"""Veille du CERT-FR (lot 9b) : activation, lecture planifiee des flux, avis proposes a l'informatique, ticket cree depuis
un avis, ecarter et retablir, purge.

La veille ne tourne qu'avec l'import d'un avis (tickets.correctif_veille_certfr). Le module certfr_veille (lot 9a) garde le
transport, l'analyse, la selection et le calcul des trous ; correctifs_import cree le ticket.
"""
from datetime import date, datetime, timedelta
import json
import logging
import time

from fastapi import HTTPException
from sqlalchemy import case, delete, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import Session, col, select

from . import appsettings, certfr, certfr_veille, correctifs_import, edr_socle, journal_securise, tickets as svc
from .certfr_veille import A_VALIDER, ECARTE
from .db import engine
from .depot_verrou import verrou_unique
from .docname import jour_local
from .models import Account, CertfrAvisPropose, Setting, Ticket, TicketCorrectif, utcnow

log = logging.getLogger("kikan.certfr_veille")

CLE_VEILLE = svc.CORRECTIF_VEILLE_KEY
CLE_ETAT = "certfr_veille_etat"
VERROU_VEILLE = 4_100_861
INTERVALLE_APRES_ECHEC = timedelta(hours=1)   # fixe : protege le serveur du CERT-FR
REFERENCES_PAR_APPEL_MAX = 100
FICHES_MAX_ESSAIS = 3
FICHES_MAX_ERREURS_RESEAU_SUITE = 2
FICHES_DUREE_MAX_SEC = 60.0

_CODES_ERREUR_RESEAU_TRANSITOIRE = frozenset({
    certfr.CODE_DELAI_DEPASSE,
    certfr.CODE_INJOIGNABLE,
})


def _est_erreur_reseau_transitoire(exc: Exception) -> bool:
    return isinstance(
        exc,
        (certfr.DelaiCertFrError, certfr.CertFrInjoignableError),
    ) or (isinstance(exc, certfr.ErreurCertFr) and exc.code in _CODES_ERREUR_RESEAU_TRANSITOIRE)


def _est_erreur_http_hors_introuvable(exc: Exception) -> bool:
    return isinstance(exc, certfr.ErreurHttpCertFrError) or (
        isinstance(exc, certfr.ErreurCertFr) and exc.code == certfr.CODE_ERREUR_HTTP
    )

AVIS_INTROUVABLE = "Avis introuvable"
AVIS_DEJA_TRAITE = "Cet avis a déjà été traité"


veille_active = svc.correctif_veille_certfr


# --- Etat de la lecture (un reglage JSON) ---

def _lire_etat(session: Session) -> dict:
    return json.loads(appsettings.get(session, CLE_ETAT) or "{}")


def _ecrire_etat(session: Session, etat: dict) -> None:
    appsettings.put(session, CLE_ETAT, json.dumps(etat, separators=(",", ":")))


def _verrouiller_reglages(session: Session) -> None:
    """Veille, import et etat verrouilles jusqu'a la validation, par cle croissante comme l'ecrivain des reglages (rang 7) :
    un arret ne passe pas entre le controle de la veille et l'ecriture de la lecture. Le verrou consultatif des ecrivains
    passe d'abord : a la premiere activation les lignes n'existent pas encore, les verrouiller ne retiendrait rien et la
    lecture pourrait s'interbloquer avec l'enregistrement des reglages."""
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": svc.VERROU_PARAMETRES_TICKETS})
    session.exec(select(Setting).where(Setting.key.in_((CLE_ETAT, CLE_VEILLE, svc.CORRECTIF_IMPORT_KEY)))
                 .order_by(Setting.key).with_for_update().execution_options(populate_existing=True)).all()


def _instant(etat: dict, cle: str) -> datetime | None:
    return datetime.fromisoformat(etat[cle]) if etat.get(cle) else None


def _trou_du_type(etat: dict, type_doc: str, entrees, jour: date) -> certfr_veille.EtatTrouTypeCertFr:
    """Etat des numeros manques apres lecture de `entrees` (vides : seule l'expiration de 7 jours s'applique)."""
    garde = etat.get(type_doc) or {}
    incomplet_le = garde.get("incomplet_le")
    return certfr_veille.calculer_trou_lecture(
        type_doc,
        entrees,
        plus_haute_precedente=garde.get("plus_haute"),
        trous_precedents=tuple(
            certfr_veille.TrouLectureCertFr(reference, type_doc, date.fromisoformat(le))
            for reference, le in garde.get("trous", ())
        ),
        decompte_incomplet_le_precedent=date.fromisoformat(incomplet_le) if incomplet_le else None,
        aujourd_hui=jour,
    )


def _garder_trou(etat: dict, type_doc: str, trou: certfr_veille.EtatTrouTypeCertFr) -> None:
    etat[type_doc] = {
        "plus_haute": trou.plus_haute_reference,
        "trous": [[t.reference, t.detecte_le.isoformat()] for t in trou.trous],
        "incomplet_le": trou.decompte_incomplet_le.isoformat() if trou.decompte_incomplet_le else None,
    }


# --- Activation ---

def regler_veille(session: Session, demandee: bool | None, *, import_apres: bool) -> None:
    """Dans la transaction des reglages, avant l'ecriture de l'import ; l'appelant a deja refuse une activation sans import.
    Couper l'import coupe la veille ; chaque activation repart de zero : seuls les avis publies depuis ce jour sont
    proposes, sans reste de la periode precedente."""
    active = veille_active(session)
    voulue = import_apres and (active if demandee is None else demandee)
    if voulue and not active:
        _ecrire_etat(session, {"activee_le": utcnow().isoformat()})
    if voulue != (appsettings.get(session, CLE_VEILLE) == "1"):
        appsettings.put(session, CLE_VEILLE, "1" if voulue else "0")


# --- Lecture planifiee ---

def _lecture_due(etat: dict, maintenant: datetime, intervalle: timedelta) -> bool:
    tentative = _instant(etat, "derniere_tentative")
    if tentative is None:
        return True
    reussie = tentative == _instant(etat, "dernier_succes")
    return maintenant - tentative >= (intervalle if reussie else INTERVALLE_APRES_ECHEC)


def _reserver_la_lecture(maintenant: datetime) -> tuple[str, str] | None:
    """Note la tentative avant l'appel : une lecture interrompue ne se rejoue pas toutes les 5 minutes. Rend l'adresse
    reglee a lire et la date de l'activation en cours, ou None si aucune lecture n'est a faire."""
    with Session(engine) as session:
        _verrouiller_reglages(session)
        if not veille_active(session):
            return None
        etat = _lire_etat(session)
        if not _lecture_due(etat, maintenant, timedelta(hours=svc.veille_intervalle_heures(session))):
            return None
        etat.setdefault("activee_le", maintenant.isoformat())
        etat["derniere_tentative"] = maintenant.isoformat()
        _ecrire_etat(session, etat)
        hote = svc.correctif_certfr_hote(session)
        session.commit()
        return hote, etat["activee_le"]


def _references_connues(session: Session, references: list[str]) -> set[str]:
    """Deja proposees, ecartees, ou portees par un ticket."""
    proposees = session.exec(select(CertfrAvisPropose.reference)
                             .where(CertfrAvisPropose.reference.in_(references))).all()
    sur_ticket = session.exec(select(TicketCorrectif.reference_certfr)
                              .where(TicketCorrectif.reference_certfr.in_(references))).all()
    return {*proposees, *sur_ticket}


def _enregistrer(session: Session, lecture: certfr_veille.ResultatLectureFlux, maintenant: datetime) -> None:
    jour = jour_local(maintenant)
    etat = _lire_etat(session)
    flux_lus = (lecture.alertes, lecture.avis)
    erreur = next((f.code_erreur for f in flux_lus if f.code_erreur), None)
    etat["erreur"] = erreur
    if erreur is None:
        etat["dernier_succes"] = maintenant.isoformat()
    for flux in flux_lus:
        if not flux.code_erreur:
            _garder_trou(etat, flux.type_doc, _trou_du_type(etat, flux.type_doc, flux.entrees, jour))
    nouvelles = certfr_veille.selectionner_nouvelles_entrees(
        lecture.entrees, activee_le=jour_local(_instant(etat, "activee_le")), aujourd_hui=jour,
        references_connues=_references_connues(session, [e.reference for e in lecture.entrees]))
    mots = svc.correctif_veille_mots(session)
    retenues = [e for e in nouvelles if certfr_veille.retient_entree(e, mots)]
    if not lecture.avis.code_erreur:
        etat["ignores"] = len(nouvelles) - len(retenues)
    _ecrire_etat(session, etat)

    for entree in retenues:
        session.exec(pg_insert(CertfrAvisPropose).values(
            reference=entree.reference, type=entree.type_doc, titre=entree.titre, resume=entree.resume,
            publie_le=entree.publie_le, lu_le=maintenant, statut=A_VALIDER,
        ).on_conflict_do_nothing(index_elements=["reference"]))


def _enrichir_fiches_edr(
    hote: str,
    *,
    maintenant: datetime | None = None,
    limite_duree_sec: float = FICHES_DUREE_MAX_SEC,
) -> int:
    """Telecharge la fiche JSON CERT-FR des avis a_valider sans fiche (les plus recents d'abord).

    Seulement si la source EDR est active et le plafond > 0 ; zero session SQL ouverte pendant
    le reseau ; duree totale bornee (60 s par defaut) ; 3 essais max par avis ; n'ecrit que si
    l'avis est encore a_valider.
    """
    with Session(engine) as session:
        if not veille_active(session) or not edr_socle.source_active(session):
            return 0
        plafond = svc.veille_fiches_max(session)
        if plafond <= 0:
            return 0
        references = list(
            session.exec(
                select(CertfrAvisPropose.reference)
                .where(
                    CertfrAvisPropose.statut == A_VALIDER,
                    col(CertfrAvisPropose.fiche_lue_le).is_(None),
                    CertfrAvisPropose.fiche_essais < FICHES_MAX_ESSAIS,
                )
                .order_by(
                    CertfrAvisPropose.publie_le.desc(),
                    func.length(CertfrAvisPropose.reference).desc(),
                    CertfrAvisPropose.reference.desc(),
                )
                .limit(plafond)
            ).all()
        )

    if not references:
        return 0

    echeance = time.monotonic() + max(0.0, float(limite_duree_sec))
    lues = 0
    erreurs_reseau_suite = 0
    for ref in references:
        restant = echeance - time.monotonic()
        if restant <= 0:
            break
        with Session(engine) as session:
            if not veille_active(session) or not edr_socle.source_active(session) or svc.veille_fiches_max(session) <= 0:
                break
        timeout_req = min(certfr.TIMEOUT_SEC, restant)
        fiche: certfr.AvisCertFr | None = None
        erreur_reseau = False
        erreur_http = False
        try:
            fiche = certfr.recuperer_avis(ref, hote=hote, timeout_sec=timeout_req)
        except Exception as exc:  # noqa: BLE001  (une fiche en echec ne bloque ni la veille ni les autres)
            erreur_reseau = _est_erreur_reseau_transitoire(exc)
            erreur_http = not erreur_reseau and _est_erreur_http_hors_introuvable(exc)
            log.warning("Fiche CERT-FR %s non lue (%s)", ref, type(exc).__name__)

        if erreur_reseau:
            erreurs_reseau_suite += 1
            if erreurs_reseau_suite >= FICHES_MAX_ERREURS_RESEAU_SUITE:
                break
            continue

        erreurs_reseau_suite = 0
        if erreur_http:
            continue
        with Session(engine) as session:
            avis = session.exec(
                select(CertfrAvisPropose)
                .where(CertfrAvisPropose.reference == ref)
                .with_for_update()
            ).first()
            if avis is None or avis.statut != A_VALIDER or avis.fiche_lue_le is not None:
                session.rollback()
                continue
            if fiche is not None:
                tronquee = bool(
                    (fiche.cves_total is not None and fiche.cves_total > len(fiche.cves))
                    or (fiche.produits_total is not None and fiche.produits_total > len(fiche.produits))
                )
                avis.fiche_cves = json.dumps(list(fiche.cves), separators=(",", ":"))
                avis.fiche_produits = json.dumps(list(fiche.produits), separators=(",", ":"))
                avis.fiche_tronquee = tronquee
                avis.fiche_lue_le = maintenant or utcnow()
                session.add(avis)
                session.commit()
                lues += 1
            else:
                avis.fiche_essais = min(FICHES_MAX_ESSAIS, int(avis.fiche_essais or 0) + 1)
                session.add(avis)
                session.commit()
    return lues


def lire_si_due(maintenant: datetime | None = None) -> bool:
    """Lit les deux flux si la veille est active et la lecture due ; une seule instance a la fois. Aucune session ouverte
    pendant l'appel reseau, et rien n'est ecrit si la veille a ete desactivee, ou reactivee, entre-temps."""
    maintenant = maintenant or utcnow()
    with verrou_unique(VERROU_VEILLE) as seule:
        reservation = _reserver_la_lecture(maintenant) if seule else None
        if reservation is None:
            return False
        hote, activee_le = reservation
        lecture = certfr_veille.lire_deux_flux(hote=hote)
        with Session(engine) as session:
            _verrouiller_reglages(session)
            if not veille_active(session) or _lire_etat(session).get("activee_le") != activee_le:
                return False
            _enregistrer(session, lecture, maintenant)
            session.commit()
        try:
            _enrichir_fiches_edr(hote, maintenant=maintenant)
        except Exception as exc:  # noqa: BLE001  (la veille reste enregistree)
            journal_securise.erreur(log, "Echec d'enrichissement des fiches CERT-FR (%s)", type(exc).__name__, exc=exc)
        return True


def purger(session: Session, maintenant: datetime) -> int:
    """Supprime les avis traites depuis plus longtemps que la conservation reglee. Un avis non traite reste."""
    conservation = timedelta(days=svc.veille_conservation_jours(session))
    resultat = session.exec(delete(CertfrAvisPropose).where(
        CertfrAvisPropose.statut != A_VALIDER, CertfrAvisPropose.traite_le < maintenant - conservation))
    session.commit()
    return resultat.rowcount


def passage_planifie(maintenant: datetime | None = None) -> None:
    """Un tour du planificateur : purge (meme veille desactivee) puis lecture, l'une n'empechant pas l'autre."""
    maintenant = maintenant or utcnow()
    try:
        with Session(engine) as session:
            purger(session, maintenant)
    except Exception as exc:  # noqa: BLE001  (la purge suivante reprendra)
        journal_securise.erreur(log, "Echec de la purge des avis CERT-FR (%s)", type(exc).__name__, exc=exc)
    lire_si_due(maintenant)


# --- Consultation ---

def _resume_non_lus(etat: dict, jour: date, hote: str) -> dict:
    trous = [_trou_du_type(etat, type_doc, (), jour) for type_doc in ("alerte", "avis")]
    references = [reference for trou in trous for reference in trou.apercu_references]
    type_liste = certfr_veille.analyser_numero_reference(references[0])[0] if references else None
    return {
        "nombre": sum(trou.nombre_non_lus for trou in trous),
        "au_moins": any(trou.decompte_incomplet for trou in trous),
        "references": references[:certfr_veille.MAX_TROUS_AFFICHES],
        "url_liste": f"https://{hote}/{type_liste}/" if type_liste else None,
    }


def _ligne(avis: CertfrAvisPropose, hote: str) -> dict:
    reference = certfr.ReferenceCertFr(reference=avis.reference, type_doc=avis.type)
    return {
        "reference": avis.reference, "type": avis.type, "titre": avis.titre, "resume": avis.resume,
        "publie_le": avis.publie_le, "lu_le": avis.lu_le, "statut": avis.statut, "traite_le": avis.traite_le,
        "lien": certfr.construire_url_page(reference, hote=hote),
    }


def lister(session: Session, statut: str, *, limit: int, offset: int, maintenant: datetime | None = None) -> dict:
    """Vue des avis : etat de la veille, total et une page, alertes d'abord puis les plus recents. Sans aucun compte."""
    etat = _lire_etat(session)
    hote = svc.correctif_certfr_hote(session)
    total = session.exec(select(func.count()).select_from(CertfrAvisPropose)
                         .where(CertfrAvisPropose.statut == statut)).one()
    lignes = session.exec(
        select(CertfrAvisPropose).where(CertfrAvisPropose.statut == statut)
        .order_by(case((CertfrAvisPropose.type == "alerte", 0), else_=1), CertfrAvisPropose.publie_le.desc(),
                  func.length(CertfrAvisPropose.reference).desc(), CertfrAvisPropose.reference.desc())
        .limit(limit).offset(offset)
    ).all()
    return {
        "veille": {
            "active": veille_active(session),
            "derniere_lecture": _instant(etat, "dernier_succes"),
            "erreur": etat.get("erreur"),
            "ignores": etat.get("ignores", 0),
            "non_lus": _resume_non_lus(etat, jour_local(maintenant or utcnow()), hote),
            "intervalle_heures": svc.veille_intervalle_heures(session),
            "conservation_jours": svc.veille_conservation_jours(session),
        },
        "total": total,
        "lignes": [_ligne(avis, hote) for avis in lignes],
    }


def compter_a_valider(session: Session) -> int:
    return session.exec(select(func.count()).select_from(CertfrAvisPropose)
                        .where(CertfrAvisPropose.statut == A_VALIDER)).one()


def jours_sans_lecture(session: Session, maintenant: datetime | None = None) -> int | None:
    """Jours ecoules sans lecture reussie, a partir du delai de signalement regle ; None en deca ou veille inactive."""
    if not veille_active(session):
        return None
    etat = _lire_etat(session)
    depuis = _instant(etat, "dernier_succes") or _instant(etat, "activee_le")
    ecart = (maintenant or utcnow()) - depuis if depuis else timedelta()
    return ecart.days if ecart >= timedelta(hours=svc.veille_alerte_heures(session)) else None


# --- Decisions de l'informatique ---

def _avis_a_valider(session: Session, reference: str, *, verrou: bool = False) -> CertfrAvisPropose:
    """404 si la reference n'est pas proposee, 409 si elle est deja traitee."""
    avis = (correctifs_import.proposition_verrouillee(session, reference) if verrou else
            session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == reference)).first())
    if avis is None:
        raise HTTPException(404, AVIS_INTROUVABLE)
    if avis.statut != A_VALIDER:
        raise HTTPException(409, AVIS_DEJA_TRAITE)
    return avis


def _ticket_portant(session: Session, reference: str) -> Ticket | None:
    """Dernier ticket non annule de la reference. Ferme ou sorti du suivi, il compte ; annule, la faille reste sans ticket."""
    return session.exec(select(Ticket).join(TicketCorrectif, TicketCorrectif.ticket_id == Ticket.id)
                        .where(TicketCorrectif.reference_certfr == reference, Ticket.statut != "annule")
                        .order_by(Ticket.id.desc())).first()


def creer_ticket(session: Session, account: Account, reference: str, *,
                 cle: str) -> tuple[Ticket, correctifs_import.Preparation | None]:
    """Ticket d'un avis propose, par le meme service que la creation a la main. Sans commit ni trace. Un ticket non annule porte
    deja la reference (avis ecarte, saisi a la main puis retabli) : aucun second ticket, la proposition le rejoint et la
    preparation est None. L'avis est lu avant le verrou ; son etat et le ticket sont controles de nouveau sous verrou."""
    _avis_a_valider(session, reference)
    preparation = None if _ticket_portant(session, reference) else correctifs_import.preparer(session, reference, cle=cle)
    avis = _avis_a_valider(session, reference, verrou=True)
    existant = _ticket_portant(session, reference)
    if existant:
        correctifs_import.rattacher_au_ticket(session, avis, existant, account.id)
        return existant, None
    if preparation is None:  # le ticket vu avant le verrou vient d'etre annule : reprise, sans appel reseau sous verrou
        session.rollback()
        return creer_ticket(session, account, reference, cle=cle)
    return correctifs_import.creer_ticket_certfr(session, account, preparation), preparation


def _changer_statut(session: Session, references: list[str], depuis: str, vers: str,
                    account_id: int | None, traite_le: datetime | None) -> int:
    """Tout ou rien : 404 si une reference est inconnue, 409 si une est deja traitee. Lignes verrouillees par identifiant
    croissant (rang 7 de ordre_verrous.py), l'appelant valide la transaction."""
    voulues = set(references)
    avis = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference.in_(voulues))
                        .order_by(CertfrAvisPropose.id).with_for_update()).all()
    if len(avis) != len(voulues):
        raise HTTPException(404, AVIS_INTROUVABLE)
    if any(a.statut != depuis for a in avis):
        raise HTTPException(409, AVIS_DEJA_TRAITE)
    for a in avis:
        a.statut, a.traite_par_account_id, a.traite_le = vers, account_id, traite_le
        session.add(a)
    return len(avis)


def ecarter(session: Session, references: list[str], account_id: int, *, maintenant: datetime | None = None) -> int:
    return _changer_statut(session, references, A_VALIDER, ECARTE, account_id, maintenant or utcnow())


def retablir(session: Session, references: list[str]) -> int:
    return _changer_statut(session, references, ECARTE, A_VALIDER, None, None)
