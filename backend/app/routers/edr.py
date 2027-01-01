# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Routes internes de la source d'inventaire et de vulnerabilites (lot E2a).

Reservees au role informatique : tout autre role recoit un 404 neutre (require_roles_or_404).
"""
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Request, UploadFile
from pydantic import Field, StrictBool, StrictInt
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from .. import anti_flood, appsettings, edr_import, edr_socle, edr_sync
from ..audit import audit_scelle
from ..auth import client_ip, require_roles_or_404
from ..db import get_session
from ..models import Account

router = APIRouter(prefix="/edr", tags=["edr"])
INFORMATIQUE = require_roles_or_404("informatique")
Identifiant = Annotated[int, Path(ge=1, le=2_147_483_647)]


def _demande_import(
    source_id: int | None = Form(None, ge=1, le=2_147_483_647),
    source_nom: str | None = Form(None, max_length=120),
    confirmer_disparitions: bool = Form(False),
    attendu: str | None = Form(None, max_length=64),
) -> edr_import.DemandeImportEdr:
    return edr_import.DemandeImportEdr(
        source_id=source_id,
        source_nom=source_nom,
        confirmer_disparitions=confirmer_disparitions,
        attendu=attendu,
    )


async def _lire_fichier(fichier: UploadFile) -> bytes:
    limite = edr_import.MAX_OCTETS_ECRAN
    brut = await fichier.read(limite + 1)
    if len(brut) > limite:
        raise HTTPException(422, edr_import.FICHIER_TROP_VOLUMINEUX)
    return brut


class ReglagesEdrInterneOut(edr_import.ReglagesEdrOut):
    """Schema interne GET/PUT /edr/reglages : ajoute conservation_suivi_jours et delai_plus_tard_jours hors /v1."""

    conservation_suivi_jours: int = edr_socle.CONSERVATION_SUIVI_DEFAUT
    delai_plus_tard_jours: int = edr_socle.DELAI_PLUS_TARD_DEFAUT


class ReglagesEdrInterneIn(edr_import.ReglagesEdrIn):
    """Schema interne PUT /edr/reglages : ajoute url_api, conservation_suivi_jours, delai_plus_tard_jours et les durees actuelles confirmees sans toucher au contrat /v1."""

    url_api: Optional[str] = Field(default=None, max_length=edr_socle.MAX_LONGUEUR_URL_API)
    conservation_suivi_jours: Optional[StrictInt] = Field(
        default=None,
        ge=edr_socle.CONSERVATION_MIN,
        le=edr_socle.CONSERVATION_MAX,
    )
    delai_plus_tard_jours: Optional[StrictInt] = Field(
        default=None,
        ge=edr_socle.DELAI_PLUS_TARD_MIN,
        le=edr_socle.DELAI_PLUS_TARD_MAX,
    )
    conservation_jours_actuelle: Optional[StrictInt] = Field(
        default=None,
        ge=edr_socle.CONSERVATION_MIN,
        le=edr_socle.CONSERVATION_MAX,
    )
    conservation_sans_lecture_jours_actuelle: Optional[StrictInt] = Field(
        default=None,
        ge=edr_socle.CONSERVATION_MIN,
        le=edr_socle.CONSERVATION_MAX,
    )
    conservation_suivi_jours_actuelle: Optional[StrictInt] = Field(
        default=None,
        ge=edr_socle.CONSERVATION_MIN,
        le=edr_socle.CONSERVATION_MAX,
    )
    confirmer_info_salaries_dernier_utilisateur: Optional[StrictBool] = None


@router.get("/reglages", response_model=ReglagesEdrInterneOut)
def lire_reglages_edr(account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return edr_socle.lire_reglages(session)


@router.put("/reglages", response_model=ReglagesEdrInterneOut)
def modifier_reglages_edr(
    request: Request,
    data: ReglagesEdrInterneIn,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    valeurs = data.model_dump(exclude_unset=True)
    actuelles = {champ: valeurs.pop(f"{champ}_actuelle", None) for champ in edr_socle.DUREES_CONSERVATION}
    confirmer_info_salaries = valeurs.pop("confirmer_info_salaries_dernier_utilisateur", None)
    if "correspondance_ou" in valeurs or "suivre_dernier_utilisateur" in valeurs:
        edr_socle.verrouiller_brique(session)
    appsettings.verrouiller(session, edr_socle.CLES_REGLAGES)
    avant = edr_socle.lire_reglages(session)
    if (
        not avant["suivre_dernier_utilisateur"]
        and valeurs.get("suivre_dernier_utilisateur") is True
        and confirmer_info_salaries is not True
    ):
        session.rollback()
        raise HTTPException(
            422,
            "Confirmez l'information préalable des salariés avant d'activer le suivi du dernier utilisateur.",
        )
    if any(
        valeurs.get(champ) is not None and valeurs[champ] < avant[champ] and actuelles[champ] != avant[champ]
        for champ in edr_socle.DUREES_CONSERVATION
    ):
        session.rollback()
        raise HTTPException(409, appsettings.BAISSE_CONSERVATION_CONFIRMATION)
    reglages = edr_socle.enregistrer_reglages(session, valeurs)
    detail = edr_import.detail_reglages(avant, reglages)
    if detail is None:
        session.rollback()
        return reglages
    try:
        audit_scelle(
            session,
            account.username,
            "edr_reglages",
            target="edr/reglages",
            ip=client_ip(request),
            detail=detail,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return reglages


@router.get("/sources", response_model=list[edr_import.SourceEdrOut])
def lister_sources_edr(account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return edr_import.lister_sources(session)


@router.post("/import/apercu", response_model=edr_import.ImportEdrOut)
async def apercu_import_edr(
    account: Account = Depends(INFORMATIQUE),
    file: UploadFile = File(...),
    demande: edr_import.DemandeImportEdr = Depends(_demande_import),
    session: Session = Depends(get_session),
):
    if not await run_in_threadpool(anti_flood.consommer, f"edr_import:{account.id}", edr_import.IMPORTS_PAR_HEURE):
        raise HTTPException(429, edr_import.TROP_D_IMPORTS)
    brut = await _lire_fichier(file)
    return await run_in_threadpool(edr_import.apercu, session, brut, demande, max_octets=edr_import.MAX_OCTETS_ECRAN)


@router.post("/import", response_model=edr_import.ImportEdrOut)
async def importer_edr(
    request: Request,
    account: Account = Depends(INFORMATIQUE),
    file: UploadFile = File(...),
    demande: edr_import.DemandeImportEdr = Depends(_demande_import),
    session: Session = Depends(get_session),
):
    if not await run_in_threadpool(anti_flood.consommer, f"edr_import:{account.id}", edr_import.IMPORTS_PAR_HEURE):
        raise HTTPException(429, edr_import.TROP_D_IMPORTS)
    brut = await _lire_fichier(file)
    return await run_in_threadpool(
        edr_import.importer,
        session,
        brut,
        demande,
        account.username,
        max_octets=edr_import.MAX_OCTETS_ECRAN,
        action_audit="edr_import",
        ip=client_ip(request),
    )


@router.delete("/sources/{source_id}", status_code=204)
def supprimer_source_edr(
    request: Request,
    source_id: Identifiant,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    edr_import.supprimer_source(
        session,
        source_id,
        account.username,
        action_audit="edr_source_suppression",
        ip=client_ip(request),
    )


@router.get("/api/etat", response_model=edr_sync.EtatApiEdrOut)
def lire_etat_api_edr(account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return edr_sync.lire_etat_api(session)


@router.post("/api/tester", response_model=edr_sync.TestConnexionEdrOut)
async def tester_connexion_api_edr(
    request: Request,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    if not await run_in_threadpool(anti_flood.consommer, f"edr_api_test:{account.id}", edr_sync.TESTS_PAR_HEURE):
        raise HTTPException(429, "Trop de tests de connexion API EDR dans l'heure : réessayez plus tard.")
    try:
        return await run_in_threadpool(
            edr_sync.tester_connexion,
            session,
            acteur=account.username,
            ip=client_ip(request),
        )
    except edr_sync.HoteNonAutoriseEdrError as exc:
        raise HTTPException(422, "Hôte API EDR absent ou différent de KIKAN_EDR_HOTE_AUTORISE.") from exc
    except edr_sync.ErreurEdrApi as exc:
        raise HTTPException(
            422,
            "Configuration API EDR incomplète (adresse ou identifiants d'environnement manquants).",
        ) from exc


@router.post("/api/synchroniser", status_code=202, response_model=edr_sync.LancementSynchroEdrOut)
def synchroniser_api_edr(
    request: Request,
    data: edr_sync.SynchroniserEdrIn | None = None,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    if not anti_flood.consommer(f"edr_api_sync:{account.id}", edr_sync.SYNCHROS_PAR_HEURE):
        raise HTTPException(429, "Trop de synchronisations API EDR dans l'heure : réessayez plus tard.")
    confirmer = bool(data.confirmer_disparitions) if data is not None else False
    alerte_confirmee = (
        data.alerte_confirmee.model_dump()
        if data is not None and data.alerte_confirmee is not None
        else None
    )
    return edr_sync.lancer_synchro_arriere_plan(
        session,
        acteur=account.username,
        confirmer_disparitions=confirmer,
        alerte_confirmee=alerte_confirmee,
        action_audit="edr_api_sync",
        ip=client_ip(request),
    )
