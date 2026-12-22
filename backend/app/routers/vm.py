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

"""Ecran Machines virtuelles : informatique seulement, 404 pour tout autre compte."""
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, UploadFile
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from .. import vm_import, vm_service
from ..audit import audit
from ..auth import require_roles_or_404
from ..db import get_session
from ..models import Account
from ..rules import audit_change
from ..scope import Scope, scope_dep
from .import_data import MAX_IMPORT_BYTES

router = APIRouter(prefix="/vm", tags=["vm"])
INFORMATIQUE = require_roles_or_404("informatique")
Identifiant = Annotated[int, Path(ge=1, le=2_147_483_647)]


@router.get("", response_model=list[vm_service.VmOut])
def lister_vm(account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return vm_service.lister(session)


@router.get("/sources", response_model=list[vm_service.VmSourceOut])
def lister_sources_vm(account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return vm_service.lister_sources(session)


@router.get("/reglages", response_model=vm_service.RetentionVmOut)
def lire_reglages_vm(account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return {"mois": vm_service.retention_mois(session)}


@router.put("/reglages", response_model=vm_service.RetentionVmOut)
def regler_vm(data: vm_service.RetentionVmIn, account: Account = Depends(INFORMATIQUE),
              session: Session = Depends(get_session)):
    vm_service.regler_retention(session, data.mois, account.username)
    return {"mois": data.mois}


def demande_import(source_id: int | None = Form(None, ge=1, le=2_147_483_647),
                   source_nom: str | None = Form(None, max_length=120), complet: bool = Form(True),
                   confirmer_disparitions: bool = Form(False), decisions: str | None = Form(None, max_length=1_000_000),
                   attendu: str | None = Form(None, max_length=64)) -> vm_import.Demande:
    return vm_import.Demande(source_id=source_id, source_nom=source_nom, complet=complet,
                             confirmer_disparitions=confirmer_disparitions, attendu=attendu,
                             decisions=vm_import.lire_decisions(decisions))


async def _lire_fichier(fichier: UploadFile) -> bytes:
    brut = await fichier.read(MAX_IMPORT_BYTES + 1)
    if len(brut) > MAX_IMPORT_BYTES:
        raise HTTPException(413, f"Fichier de machines virtuelles trop volumineux (maximum {MAX_IMPORT_BYTES // 1024 // 1024} Mo)")
    return brut


@router.post("/import/apercu", response_model=vm_import.ImportVmOut)
async def apercu_import_vm(account: Account = Depends(INFORMATIQUE), file: UploadFile = File(...),
                           demande: vm_import.Demande = Depends(demande_import), scope: Scope = Depends(scope_dep),
                           session: Session = Depends(get_session)):
    brut = await _lire_fichier(file)
    return await run_in_threadpool(vm_import.apercu, session, brut, demande, scope)


@router.post("/import", response_model=vm_import.ImportVmOut)
async def importer_vm(account: Account = Depends(INFORMATIQUE), file: UploadFile = File(...),
                      demande: vm_import.Demande = Depends(demande_import), scope: Scope = Depends(scope_dep),
                      session: Session = Depends(get_session)):
    brut = await _lire_fichier(file)
    return await run_in_threadpool(_importer_et_tracer, session, brut, demande, scope, account.username)


def _importer_et_tracer(session: Session, brut: bytes, demande: vm_import.Demande, scope: Scope, acteur: str) -> dict:
    resultat = vm_import.importer(session, brut, demande, scope, acteur)
    audit(acteur, "vm_import", target=f"vm_sources/{resultat['source']['id']}",
          detail=vm_import.detail_trace(resultat["compte"]))
    return resultat


@router.get("/{vm_id}", response_model=vm_service.VmDetailOut)
def lire_vm(vm_id: Identifiant, account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return vm_service.fiche(session, vm_service.trouver(session, vm_id))


@router.put("/{vm_id}/note", response_model=vm_service.VmDetailOut)
def noter_vm(data: vm_service.NoteVmIn, vm_id: Identifiant, account: Account = Depends(INFORMATIQUE),
             session: Session = Depends(get_session)):
    vm = vm_service.trouver(session, vm_id, verrou=True)  # une suppression simultanee donne un 404, pas une 500
    vm.note = data.note
    session.add(vm)
    fiche = vm_service.fiche(session, vm)
    session.commit()
    audit_change(account.username, "vm", vm_id, ["note"])
    return fiche


@router.delete("/{vm_id}", status_code=204)
def supprimer_vm(vm_id: Identifiant, account: Account = Depends(INFORMATIQUE),
                 session: Session = Depends(get_session)):
    vm_service.supprimer_disparue(session, vm_id)
    audit(account.username, "suppression", target=f"vm/{vm_id}")


@router.delete("/sources/{source_id}", status_code=204)
def supprimer_source_vm(source_id: Identifiant, account: Account = Depends(INFORMATIQUE),
                        session: Session = Depends(get_session)):
    effacees = vm_service.supprimer_source(session, source_id)
    audit(account.username, "suppression", target=f"vm_sources/{source_id}", detail=f"machines supprimees : {effacees}")
