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
"""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from .. import appsettings, revue_acces, revue_periode
from ..audit import audit
from ..auth import get_current_account, require_roles_or_404
from ..db import get_session
from ..models import Account, AuditLog, Setting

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
    depart = derniere.cloture_le.date() if derniere else None
    en_cours = revue_acces.revue_ouverte(session) is not None
    out = {}
    for p in revue_periode.PERIODES_MOIS:
        prochaine = revue_periode.echeance(depart, p)
        out[str(p)] = {"echeance": prochaine, **revue_periode.etat(prochaine, today, en_cours)}
    return out


def _vue(session: Session) -> dict:
    today = date.today()
    return {"periodes": list(revue_periode.PERIODES_MOIS), "reference_max": revue_periode.REFERENCE_MAX,
            "situation": revue_acces.situation_periodique(session, today), "apercu": _apercu(session, today),
            "historique": _historique(session)}


@router.get("")
def get_reglage(session: Session = Depends(get_session)):
    return _vue(session)


@router.put("")
def set_reglage(data: PeriodeIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    # Verrou sur la ligne du reglage : deux enregistrements simultanes ne peuvent pas partir de la meme valeur affichee.
    ligne = session.exec(select(Setting).where(Setting.key == revue_periode.CLE_REGLAGE).with_for_update()).first()
    actuelle = revue_periode.lire_periode(ligne.value if ligne else None)
    if data.periode_actuelle != actuelle:
        raise HTTPException(409, f"La periode a ete modifiee entre-temps (valeur actuelle : {actuelle} mois) : rechargez la page.")
    if data.periode_mois == actuelle:
        return _vue(session)
    appsettings.put(session, revue_periode.CLE_REGLAGE, str(data.periode_mois))
    if data.periode_mois > actuelle:
        appsettings.put(session, revue_periode.CLE_ALLONGEMENT,
                        revue_periode.valeur_allongement(datetime.utcnow(), account.username, actuelle, data.periode_mois))
    try:
        session.commit()
    except IntegrityError as exc:  # premiere ecriture du reglage par deux comptes en meme temps
        session.rollback()
        raise HTTPException(409, "La periode a ete modifiee entre-temps : rechargez la page.") from exc
    audit(account.username, revue_periode.ACTION_AUDIT, target=revue_periode.CIBLE_AUDIT,
          detail=revue_periode.detail_audit(actuelle, data.periode_mois, data.reference))
    return _vue(session)
