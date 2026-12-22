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

from fastapi import APIRouter, Depends, Path
from sqlmodel import Session

from .. import vm_service
from ..audit import audit
from ..auth import require_roles_or_404
from ..db import get_session
from ..models import Account
from ..rules import audit_change

router = APIRouter(prefix="/vm", tags=["vm"])
INFORMATIQUE = require_roles_or_404("informatique")
Identifiant = Annotated[int, Path(ge=1, le=2_147_483_647)]


@router.get("", response_model=list[vm_service.VmOut])
def lister_vm(account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return vm_service.lister(session)


@router.get("/sources", response_model=list[vm_service.VmSourceOut])
def lister_sources_vm(account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return vm_service.lister_sources(session)


@router.get("/{vm_id}", response_model=vm_service.VmDetailOut)
def lire_vm(vm_id: Identifiant, account: Account = Depends(INFORMATIQUE), session: Session = Depends(get_session)):
    return vm_service.fiche(session, vm_service.trouver(session, vm_id))


@router.put("/{vm_id}/note", response_model=vm_service.VmDetailOut)
def noter_vm(data: vm_service.NoteVmIn, vm_id: Identifiant, account: Account = Depends(INFORMATIQUE),
             session: Session = Depends(get_session)):
    vm = vm_service.trouver(session, vm_id)
    vm.note = data.note
    session.add(vm)
    session.commit()
    session.refresh(vm)
    audit_change(account.username, "vm", vm_id, ["note"])
    return vm_service.fiche(session, vm)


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
