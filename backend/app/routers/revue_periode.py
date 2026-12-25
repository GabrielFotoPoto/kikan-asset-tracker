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

"""Parametrage > Revue des acces : periode de la revue periodique des droits d'acces (ISO 27001, A.5.18).

Reserve au role informatique ; pour tout autre role la route repond 404 (elle ne revele pas son existence). La lecture de la
periode et de l'echeance, pour tous les roles, passe par GET /revues/periodique. Chaque modification est confirmee a l'ecran,
refusee (409) si la valeur a change depuis l'affichage, et tracee dans le journal d'audit (ancienne et nouvelle valeur,
reference facultative de la decision SMSI). Un allongement est signale aux autres comptes informatique dans leur prochain
recapitulatif (app/reminders.py).

Etape 2 : periode propre a une application du catalogue (GET/PUT /parametres/revue-acces/applications/{id}), memes regles :
liste fermee ("globale" = null, ou 1, 3, 6, 12 mois), 409 si la valeur a change, audit, signalement d'un allongement de la
periode effective.
"""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from .. import appsettings, revue_acces, revue_periode
from ..audit import audit_scelle
from ..auth import get_current_account, require_roles_or_404
from ..db import get_session
from ..docname import heure_locale, jour_local
from ..models import Account, Application, AuditLog, Setting

router = APIRouter(prefix="/parametres/revue-acces", tags=["parametres"],
                   dependencies=[Depends(require_roles_or_404("informatique"))])

HISTORIQUE_MAX = 5


class PeriodeIn(BaseModel):
    periode_mois: int
    periode_actuelle: int
    reference: str | None = None

    @field_validator("periode_mois")
    @classmethod
    def _periode_autorisee(cls, v: int) -> int:
        if v not in revue_periode.PERIODES_MOIS:
            raise ValueError("periode_mois doit valoir 1, 3, 6 ou 12")
        return v

    @field_validator("reference")
    @classmethod
    def _reference_valide(cls, v: str | None) -> str | None:
        return revue_periode.nettoyer_reference(v)


def _historique(session: Session) -> list[dict]:
    rows = session.exec(select(AuditLog).where(AuditLog.action == revue_periode.ACTION_AUDIT)
                        .order_by(AuditLog.id.desc()).limit(HISTORIQUE_MAX)).all()
    out = []
    for r in rows:
        lu = revue_periode.lire_detail_audit(r.detail) or {"ancienne": None, "nouvelle": None, "reference": None}
        out.append({"le": r.ts, "compte": r.actor, **lu})
    return out


def _apercu(session: Session, today: date) -> dict:
    """Echeance et etat qui resulteraient de chaque periode : l'ecran les affiche avant d'enregistrer."""
    derniere = revue_acces.derniere_complete(session)
    depart = heure_locale(derniere.cloture_le).date() if derniere else None
    en_cours = revue_acces.revue_ouverte(session) is not None
    out = {}
    for p in revue_periode.PERIODES_MOIS:
        prochaine = revue_periode.echeance(depart, p)
        out[str(p)] = {"echeance": prochaine, **revue_periode.etat(prochaine, today, en_cours)}
    return out


def vue_reglage(session: Session) -> dict:
    """Reglage de la periode de la revue : ecran Parametrage et /v1 (portee globale)."""
    today = jour_local()
    return {"periodes": list(revue_periode.PERIODES_MOIS), "reference_max": revue_periode.REFERENCE_MAX,
            "situation": revue_acces.situation_periodique(session, today), "apercu": _apercu(session, today),
            "historique": _historique(session)}


@router.get("")
def get_reglage(session: Session = Depends(get_session)):
    return vue_reglage(session)


# --- Etape 2 : periode propre a une application ---

class PeriodeApplicationIn(BaseModel):
    periode_mois: int | None              # None : la periode globale s'applique
    periode_actuelle: int | None
    reference: str | None = None

    @field_validator("periode_mois")
    @classmethod
    def _periode_autorisee(cls, v: int | None) -> int | None:
        if v is not None and v not in revue_periode.PERIODES_MOIS:
            raise ValueError("periode_mois doit valoir null (période globale), 1, 3, 6 ou 12")
        return v

    @field_validator("reference")
    @classmethod
    def _reference_valide(cls, v: str | None) -> str | None:
        return revue_periode.nettoyer_reference(v)


def _application(session: Session, application_id: int, verrou: bool = False) -> Application:
    stmt = select(Application).where(Application.id == application_id)
    app = session.exec(stmt.with_for_update() if verrou else stmt).first()
    if not app:
        raise HTTPException(404, "Application introuvable")
    return app


def _vue_application(session: Session, app: Application) -> dict:
    """Periode propre, derniere revue couvrant l'application et apercu de l'echeance pour chaque choix (globale, 1, 3, 6, 12)."""
    today = jour_local()
    globale = revue_acces.periode_mois(session)
    situation = revue_acces.situation_periodique(session, today)
    ouverte = revue_acces.revue_ouverte(session)
    couvrante = revue_acces.derniere_couvrante(session, app.id)
    depart = heure_locale(couvrante.cloture_le).date() if couvrante else None
    en_cours = bool(ouverte and revue_periode.couvre_application(ouverte.perimetre, app.id))
    apercu = {revue_periode.GLOBALE: {"periode_mois": globale, "echeance": situation["echeance"],
                                      **revue_periode.etat(situation["echeance"], today, situation["revue_en_cours"] is not None)}}
    for p in revue_periode.PERIODES_MOIS:
        prochaine = revue_periode.echeance(depart, p)
        apercu[str(p)] = {"periode_mois": p, "echeance": prochaine, **revue_periode.etat(prochaine, today, en_cours)}
    return {"application_id": app.id, "nom": app.nom, "periode_mois": revue_periode.lire_periode_application(app.revue_periode_mois),
            "periode_globale": globale, "periodes": list(revue_periode.PERIODES_MOIS), "reference_max": revue_periode.REFERENCE_MAX,
            "derniere_revue": {"id": couvrante.id, "titre": couvrante.titre, "cloture_le": couvrante.cloture_le} if couvrante else None,
            "apercu": apercu}


def vue_application(session: Session, application_id: int) -> dict:
    """Periode propre d'une application : ecran Parametrage et /v1 (portee globale)."""
    return _vue_application(session, _application(session, application_id))


@router.get("/applications/{application_id}")
def get_reglage_application(application_id: int, session: Session = Depends(get_session)):
    return vue_application(session, application_id)


def appliquer_periode_application(session: Session, auteur: str, application_id: int, periode_mois: int | None,
                                  periode_actuelle: int | None) -> tuple[Application, int | None]:
    """Enregistre la periode propre d'une application (sans commit ni trace) : ecran et /v1. Verrou sur la ligne ; 409 si la
    valeur a change depuis l'affichage (ou la simulation). Retourne l'application et la valeur d'avant."""
    # Verrou sur la ligne de l'application : deux enregistrements simultanes ne peuvent pas partir de la meme valeur affichee.
    app = _application(session, application_id, verrou=True)
    actuelle = revue_periode.lire_periode_application(app.revue_periode_mois)
    if periode_actuelle != actuelle:
        if actuelle:
            raise HTTPException(
                409,
                f"La période de cette application a été modifiée entre-temps (valeur actuelle : {actuelle} mois) : rechargez la page.",
            )
        raise HTTPException(
            409,
            "La période de cette application a été modifiée entre-temps (valeur actuelle : période globale) : rechargez la page.",
        )
    if periode_mois == actuelle:
        return app, actuelle
    globale = revue_acces.periode_mois(session)
    effective_avant = revue_periode.periode_effective(actuelle, globale)
    effective_apres = revue_periode.periode_effective(periode_mois, globale)
    app.revue_periode_mois = periode_mois
    session.add(app)
    if effective_apres > effective_avant:
        appsettings.put(session, revue_periode.CLE_ALLONGEMENT_APPLICATION, revue_periode.valeur_allongement_application(
            datetime.utcnow(), auteur, app.id, effective_avant, effective_apres))
    return app, actuelle


@router.put("/applications/{application_id}")
def set_reglage_application(application_id: int, data: PeriodeApplicationIn, session: Session = Depends(get_session),
                            account: Account = Depends(get_current_account)):
    app, actuelle = appliquer_periode_application(session, account.username, application_id, data.periode_mois,
                                                  data.periode_actuelle)
    if data.periode_mois == actuelle:
        return _vue_application(session, app)
    try:
        audit_scelle(session, account.username, revue_periode.ACTION_AUDIT_APPLICATION, target=f"applications/{app.id}",
                     detail=revue_periode.detail_audit_application(actuelle, data.periode_mois, data.reference))
        session.commit()
    except IntegrityError as exc:  # premiere ecriture du signalement par deux comptes en meme temps
        session.rollback()
        raise HTTPException(409, "La période a été modifiée entre-temps : rechargez la page.") from exc
    session.refresh(app)
    return _vue_application(session, app)


def appliquer_periode(session: Session, auteur: str, periode_mois: int, periode_actuelle: int) -> int:
    """Enregistre la periode globale (sans commit ni trace) : ecran et /v1. Verrou sur la ligne du reglage ; 409 si la valeur
    a change depuis l'affichage (ou la simulation). Retourne la valeur d'avant."""
    # Verrou sur la ligne du reglage : deux enregistrements simultanes ne peuvent pas partir de la meme valeur affichee.
    ligne = session.exec(select(Setting).where(Setting.key == revue_periode.CLE_REGLAGE).with_for_update()).first()
    actuelle = revue_periode.lire_periode(ligne.value if ligne else None)
    if periode_actuelle != actuelle:
        raise HTTPException(409, f"La période a été modifiée entre-temps (valeur actuelle : {actuelle} mois) : rechargez la page.")
    if periode_mois == actuelle:
        return actuelle
    appsettings.put(session, revue_periode.CLE_REGLAGE, str(periode_mois))
    if periode_mois > actuelle:
        appsettings.put(session, revue_periode.CLE_ALLONGEMENT,
                        revue_periode.valeur_allongement(datetime.utcnow(), auteur, actuelle, periode_mois))
    return actuelle


@router.put("")
def set_reglage(data: PeriodeIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    actuelle = appliquer_periode(session, account.username, data.periode_mois, data.periode_actuelle)
    if data.periode_mois == actuelle:
        return vue_reglage(session)
    try:
        audit_scelle(session, account.username, revue_periode.ACTION_AUDIT, target=revue_periode.CIBLE_AUDIT,
                     detail=revue_periode.detail_audit(actuelle, data.periode_mois, data.reference))
        session.commit()
    except IntegrityError as exc:  # premiere ecriture du reglage par deux comptes en meme temps
        session.rollback()
        raise HTTPException(409, "La période a été modifiée entre-temps : rechargez la page.") from exc
    return vue_reglage(session)
