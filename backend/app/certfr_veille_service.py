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

"""Veille du CERT-FR (lot 9b) : lecture planifiee des flux, avis proposes a l'informatique, ecarter et retablir, purge.

La veille reste inactive tant que l'import d'un avis (etape 3 des correctifs) n'est pas livre : voir import_certfr_actif.
Le module certfr_veille (lot 9a) garde le transport, l'analyse, la selection et le calcul des trous.
"""
from datetime import date, datetime, timedelta
import json
import logging

from fastapi import HTTPException
from sqlalchemy import case, delete, func
from sqlmodel import Session, select

from . import appsettings, certfr, certfr_veille, journal_securise
from .db import engine
from .depot_verrou import verrou_unique
from .docname import jour_local
from .models import CertfrAvisPropose, utcnow

log = logging.getLogger("kikan.certfr_veille")

CLE_VEILLE = "correctif_veille_certfr"
CLE_ETAT = "certfr_veille_etat"
VERROU_VEILLE = 4_100_861
INTERVALLE_APRES_SUCCES = timedelta(hours=6)
INTERVALLE_APRES_ECHEC = timedelta(hours=1)
ALERTE_SANS_LECTURE = timedelta(hours=48)
CONSERVATION_DECISION = timedelta(days=90)
REFERENCES_PAR_APPEL_MAX = 100

A_VALIDER = "a_valider"
ECARTE = "ecarte"
AVIS_INTROUVABLE = "Avis introuvable"
AVIS_DEJA_TRAITE = "Cet avis a déjà été traité"


def import_certfr_actif(_session: Session) -> bool:
    """Toujours faux : l'import d'un avis n'existe pas encore. La veille ne peut donc pas etre activee, meme en base."""
    return False


def veille_active(session: Session) -> bool:
    return appsettings.get(session, CLE_VEILLE) == "1" and import_certfr_actif(session)


# --- Etat de la lecture (un reglage JSON) ---

def _lire_etat(session: Session) -> dict:
    return json.loads(appsettings.get(session, CLE_ETAT) or "{}")


def _ecrire_etat(session: Session, etat: dict) -> None:
    appsettings.put(session, CLE_ETAT, json.dumps(etat, separators=(",", ":")))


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


# --- Lecture planifiee ---

def _lecture_due(etat: dict, maintenant: datetime) -> bool:
    tentative = _instant(etat, "derniere_tentative")
    if tentative is None:
        return True
    reussie = tentative == _instant(etat, "dernier_succes")
    return maintenant - tentative >= (INTERVALLE_APRES_SUCCES if reussie else INTERVALLE_APRES_ECHEC)


def _reserver_la_lecture(maintenant: datetime) -> bool:
    """Note la tentative avant l'appel : une lecture interrompue ne se rejoue pas toutes les 5 minutes."""
    with Session(engine) as session:
        if not veille_active(session):
            return False
        etat = _lire_etat(session)
        if not _lecture_due(etat, maintenant):
            return False
        etat.setdefault("activee_le", maintenant.isoformat())
        etat["derniere_tentative"] = maintenant.isoformat()
        _ecrire_etat(session, etat)
        session.commit()
        return True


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
    _ecrire_etat(session, etat)

    connues = set(session.exec(select(CertfrAvisPropose.reference).where(
        CertfrAvisPropose.reference.in_([e.reference for e in lecture.entrees]))).all())
    for entree in certfr_veille.selectionner_nouvelles_entrees(
            lecture.entrees, activee_le=jour_local(_instant(etat, "activee_le")), aujourd_hui=jour,
            references_connues=connues):
        session.add(CertfrAvisPropose(reference=entree.reference, type=entree.type_doc, titre=entree.titre,
                                      resume=entree.resume, publie_le=entree.publie_le, lu_le=maintenant))


def lire_si_due(maintenant: datetime | None = None) -> bool:
    """Lit les deux flux si la veille est active et la lecture due ; une seule instance a la fois. Aucune session ouverte
    pendant l'appel reseau, et rien n'est ecrit si la veille a ete desactivee entre-temps."""
    maintenant = maintenant or utcnow()
    with verrou_unique(VERROU_VEILLE) as seule:
        if not seule or not _reserver_la_lecture(maintenant):
            return False
        lecture = certfr_veille.lire_deux_flux()
        with Session(engine) as session:
            if not veille_active(session):
                return False
            _enregistrer(session, lecture, maintenant)
            session.commit()
        return True


def purger(session: Session, maintenant: datetime) -> int:
    """Supprime les avis traites depuis plus de 90 jours. Un avis non traite reste."""
    resultat = session.exec(delete(CertfrAvisPropose).where(
        CertfrAvisPropose.statut != A_VALIDER, CertfrAvisPropose.traite_le < maintenant - CONSERVATION_DECISION))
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

def _resume_non_lus(etat: dict, jour: date) -> dict:
    trous = [_trou_du_type(etat, type_doc, (), jour) for type_doc in ("alerte", "avis")]
    references = [reference for trou in trous for reference in trou.apercu_references]
    type_liste = certfr_veille.analyser_numero_reference(references[0])[0] if references else None
    return {
        "nombre": sum(trou.nombre_non_lus for trou in trous),
        "au_moins": any(trou.decompte_incomplet for trou in trous),
        "references": references[:certfr_veille.MAX_TROUS_AFFICHES],
        "url_liste": f"https://{certfr.HOTE_CERTFR}/{type_liste}/" if type_liste else None,
    }


def _ligne(avis: CertfrAvisPropose) -> dict:
    reference = certfr.ReferenceCertFr(reference=avis.reference, type_doc=avis.type)
    return {
        "reference": avis.reference, "type": avis.type, "titre": avis.titre, "resume": avis.resume,
        "publie_le": avis.publie_le, "lu_le": avis.lu_le, "statut": avis.statut, "traite_le": avis.traite_le,
        "lien": certfr.construire_url_page(reference, hote=certfr.HOTE_CERTFR),
    }


def lister(session: Session, statut: str, *, limit: int, offset: int, maintenant: datetime | None = None) -> dict:
    """Vue des avis : etat de la veille, total et une page, alertes d'abord puis les plus recents. Sans aucun compte."""
    etat = _lire_etat(session)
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
            "non_lus": _resume_non_lus(etat, jour_local(maintenant or utcnow())),
        },
        "total": total,
        "lignes": [_ligne(avis) for avis in lignes],
    }


def compter_a_valider(session: Session) -> int:
    return session.exec(select(func.count()).select_from(CertfrAvisPropose)
                        .where(CertfrAvisPropose.statut == A_VALIDER)).one()


def jours_sans_lecture(session: Session, maintenant: datetime | None = None) -> int | None:
    """Jours ecoules sans lecture reussie, a partir de 48 h ; None en deca ou veille inactive."""
    if not veille_active(session):
        return None
    etat = _lire_etat(session)
    depuis = _instant(etat, "dernier_succes") or _instant(etat, "activee_le")
    ecart = (maintenant or utcnow()) - depuis if depuis else timedelta()
    return ecart.days if ecart >= ALERTE_SANS_LECTURE else None


# --- Decisions de l'informatique ---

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
