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

"""Renouvellements (informatique) : materiel a renouveler, detenteur, report ou avancement de l'echeance.

L'informatique est seule a decider du renouvellement : l'echeance n'est qu'un repere. Elle peut renouveler avant ou apres, et
reporter (ou avancer) l'echeance d'un materiel, avec un motif facultatif conserve dans un historique (jamais dans le journal
d'audit, qui ne recoit que des dates). Seul le materiel en stock ou affecte est concerne : un materiel rendu ou reforme n'est
plus a renouveler. Le renouvellement lui-meme est l'echange de materiel (page /renouveler)."""
import calendar
import re
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session, select

from .. import durees_reglages, echeance_service
from ..arrivees import Refus
from ..audit import audit
from ..auth import get_current_account, require_roles
from ..db import get_session
from ..docname import jour_local
from ..echeance_regles import A_RENOUVELER, ajouter_mois
from ..models import (Account, Asset, Assignment, AssignmentAsset, EcheanceReport, Entite, User)
from ..scope import Scope, restreindre_entite, scope_dep

router = APIRouter(
    prefix="/renouvellements", tags=["renouvellements"],
    dependencies=[Depends(require_roles("informatique"))],
)


def _situation(echeance: date, today: date) -> str:
    if echeance < today:
        return "en_retard"
    fin_du_mois = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    return "ce_mois" if echeance <= fin_du_mois else "a_venir"


def _fiche(a, today: date, entites: dict, detenteurs: dict, reports: dict) -> dict:
    user = detenteurs.get(a.id)
    dernier = reports.get(a.id)
    return {
        "id": a.id, "identifiant_interne": a.identifiant_interne, "type": a.type, "marque": a.marque, "modele": a.modele,
        "numero_serie": a.numero_serie, "statut": a.statut.value, "entite": entites.get(a.entite_id),
        "echeance": a.echeance_renouvellement.isoformat(), "jours": (a.echeance_renouvellement - today).days,
        "situation": _situation(a.echeance_renouvellement, today),
        "detenteur": {"id": user.id, "nom": f"{user.prenom} {user.nom}".strip()} if user else None,
        "dernier_report": {"le": jour_local(dernier.le).isoformat(), "par": dernier.par, "ancienne": dernier.ancienne.isoformat() if dernier.ancienne else None,
                           "nouvelle": dernier.nouvelle.isoformat() if dernier.nouvelle else None, "motif": dernier.motif} if dernier else None,
    }


@router.get("")
def lister(
    horizon_mois: int | None = Query(None, ge=0, le=durees_reglages.HORIZON_MAX_MAX,
                                     description="Absent : horizon par défaut réglé ; au plus l'horizon maximal réglé."),
    entite_id: int | None = None,
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
):
    """Materiel dont l'echeance est depassee ou tombe dans l'horizon, avec son detenteur et le dernier report."""
    # JSONResponse : la reponse ne contient que des types JSON, inutile de la reparcourir avec jsonable_encoder.
    horizon = resoudre_horizon(session, horizon_mois)
    donnees = lire_renouvellements(session, scope, horizon, entite_id)
    defaut, maximum = durees_reglages.lire_horizon_renouvellement(session)
    donnees["horizon_defaut_mois"] = defaut
    donnees["horizon_max_mois"] = maximum
    donnees["echeance_max_mois"] = durees_reglages.lire_echeance_max_mois(session)
    return JSONResponse(donnees)


def resoudre_horizon(session: Session, horizon_mois: int | None) -> int:
    defaut, maximum = durees_reglages.lire_horizon_renouvellement(session)
    if horizon_mois is None:
        return defaut
    return durees_reglages.verifier_horizon(horizon_mois, maximum)


def lire_renouvellements(session: Session, scope: Scope, horizon_mois: int, entite_id: int | None,
                         *, avec_historique: bool = True) -> dict:
    today = jour_local()
    scope, entite = restreindre_entite(session, scope, entite_id)
    limite = ajouter_mois(today, horizon_mois) if horizon_mois else today - timedelta(days=1)
    # Colonnes utiles seulement : charger les objets complets du parc coute bien plus que la requete elle-meme.
    colonnes = select(Asset.id, Asset.identifiant_interne, Asset.type, Asset.marque, Asset.modele, Asset.numero_serie,
                      Asset.statut, Asset.entite_id, Asset.echeance_renouvellement)
    actifs = session.exec(scope.where(colonnes, Asset.entite_id)
                          .where(Asset.statut.in_(A_RENOUVELER), Asset.echeance_renouvellement <= limite)).all()
    ids = [a.id for a in actifs]
    entites = {e.id: e.nom for e in session.exec(select(Entite)).all()}
    detenteurs: dict = {}
    if ids and avec_historique:
        for ligne in session.exec(
                select(AssignmentAsset.asset_id, User.id, User.nom, User.prenom)
                .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
                .join(User, User.id == Assignment.user_id)
                .where(AssignmentAsset.asset_id.in_(ids), Assignment.statut == "en_cours", AssignmentAsset.date_retour.is_(None))):
            detenteurs[ligne.asset_id] = ligne
    reports: dict[int, EcheanceReport] = {}
    if ids and avec_historique:
        for r in session.exec(select(EcheanceReport).where(EcheanceReport.asset_id.in_(ids)).order_by(EcheanceReport.id)):
            reports[r.asset_id] = r
    items = [_fiche(a, today, entites, detenteurs, reports) for a in sorted(actifs, key=lambda x: (x.echeance_renouvellement, x.id))]
    totaux = {k: sum(1 for i in items if i["situation"] == k) for k in ("en_retard", "ce_mois", "a_venir")}
    return {"date": today.isoformat(), "horizon_mois": horizon_mois, "filtres": {"entite_id": entite.id if entite else None},
            "totaux": totaux, "items": items}


class ReportIn(BaseModel):
    nouvelle: date | None = None   # vide : aucun renouvellement prevu
    motif: str | None = Field(default=None, max_length=200)

    @field_validator("motif")
    @classmethod
    def _motif(cls, v: str | None) -> str | None:
        return re.sub(r"[\x00-\x1f\x7f\s]+", " ", v or "").strip() or None


@router.post("/{asset_id}/reporter")
def reporter(asset_id: int, data: ReportIn, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
             account: Account = Depends(get_current_account)):
    """Reporte ou avance l'echeance de renouvellement d'un materiel (ou la supprime). Historique conserve, motif facultatif.
    Regles communes avec POST /v1/assets/{id_externe}/report-echeance (echeance_service)."""
    try:
        report = echeance_service.reporter(session, scope, asset_id, data.nouvelle, data.motif,
                                           profil=getattr(account.role, "value", account.role), par=account.username)
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    session.commit()
    audit(account.username, "echeance_reportee", target=str(asset_id),
          detail=f"{report.ancienne or 'aucune'} -> {report.nouvelle or 'aucune'}")   # dates seulement : jamais le motif
    return {"id": asset_id, "echeance": report.nouvelle.isoformat() if report.nouvelle else None}
