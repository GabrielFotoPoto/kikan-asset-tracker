# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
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

"""Reglages globaux des durees de previsions, statistiques et renouvellements (lot 6)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlmodel import Session

from .. import durees_reglages, parametrage_service
from ..arrivees import Refus
from ..audit import audit_scelle
from ..auth import get_current_account, require_roles
from ..db import get_session
from ..models import Account

router = APIRouter(prefix="/parametres", tags=["parametres"],
                   dependencies=[Depends(require_roles("informatique"))])


class PrevisionsParametresIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    previsions_max_mois: StrictInt = Field(ge=durees_reglages.PREVISIONS_MAX_MIN,
                                           le=durees_reglages.PREVISIONS_MAX_MAX)
    fenetre_defaut_mois: StrictInt = Field(ge=durees_reglages.FENETRE_DEFAUT_MIN,
                                           le=durees_reglages.FENETRE_DEFAUT_MAX)


class RenouvellementsParametresIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    echeance_max_mois: StrictInt = Field(ge=durees_reglages.ECHEANCE_MAX_MIN,
                                         le=durees_reglages.ECHEANCE_MAX_MAX)
    horizon_defaut_mois: StrictInt = Field(ge=durees_reglages.HORIZON_DEFAUT_MIN,
                                           le=durees_reglages.HORIZON_DEFAUT_MAX)
    horizon_max_mois: StrictInt = Field(ge=durees_reglages.HORIZON_MAX_MIN,
                                        le=durees_reglages.HORIZON_MAX_MAX)


def _executer_ecriture(session: Session, account: Account, action: str, cible: str, res: dict) -> None:
    try:
        audit_scelle(session, account.username, action, target=cible,
                     detail=" ; ".join(res["diffs"]) or "inchange")
        session.commit()
    except Exception:
        session.rollback()
        raise


@router.get("/previsions")
def lire_parametres_previsions(session: Session = Depends(get_session)):
    return durees_reglages.reglages_previsions(session)


@router.put("/previsions")
def enregistrer_parametres_previsions(data: PrevisionsParametresIn, session: Session = Depends(get_session),
                                      account: Account = Depends(get_current_account)):
    try:
        res = parametrage_service.enregistrer_durees_previsions(
            session, data.previsions_max_mois, data.fenetre_defaut_mois,
            profil=getattr(account.role, "value", account.role),
        )
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    _executer_ecriture(session, account, "previsions_parametres_maj", "parametres/previsions", res)
    return durees_reglages.reglages_previsions(session)


@router.get("/renouvellements")
def lire_parametres_renouvellements(session: Session = Depends(get_session)):
    return durees_reglages.reglages_renouvellements(session)


@router.put("/renouvellements")
def enregistrer_parametres_renouvellements(data: RenouvellementsParametresIn,
                                           session: Session = Depends(get_session),
                                           account: Account = Depends(get_current_account)):
    try:
        res = parametrage_service.enregistrer_durees_renouvellements(
            session, data.echeance_max_mois, data.horizon_defaut_mois, data.horizon_max_mois,
            profil=getattr(account.role, "value", account.role),
        )
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    _executer_ecriture(session, account, "renouvellements_parametres_maj", "parametres/renouvellements", res)
    return durees_reglages.reglages_renouvellements(session)
