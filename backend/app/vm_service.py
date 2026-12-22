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

"""Inventaire des machines virtuelles : lecture, note et suppressions, partagees par les ecrans et /v1.

Aucun nom de machine, de source ni note ne va dans le journal : identifiants et nombres seulement.
"""
from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func
from sqlmodel import Session, select

from . import appsettings, purge
from .audit import audit
from .models import HorodatageUTC, MachineVirtuelle, VmSource

VM_INTROUVABLE = "Machine virtuelle introuvable"
SOURCE_INTROUVABLE = "Source de machines virtuelles introuvable"
VM_PRESENTE = "Seule une machine virtuelle disparue peut être supprimée"
RETENTION_KEY = "retention_vm_disparues_mois"
RETENTION_DEFAUT = 12
RETENTION_MAX = 120
BAISSE_A_L_ECRAN = "Une baisse de la conservation des machines disparues se fait à l'écran"


class NoteVmIn(BaseModel):
    """Seul champ modifiable d'une VM : les autres viennent de l'import et tout champ en plus est refuse."""
    model_config = ConfigDict(extra="forbid")
    note: Optional[str] = Field(max_length=2000)

    @field_validator("note")
    @classmethod
    def _sans_espaces(cls, valeur: Optional[str]) -> Optional[str]:
        if valeur is not None and "\x00" in valeur:
            raise ValueError("note : caractère interdit")   # PostgreSQL refuse NUL : sans ce refus, une 500
        return valeur.strip() or None if valeur is not None else None


class VmNoteOut(BaseModel):
    """Reponse d'ecriture : rien de la fiche, qu'un jeton sans droit de lecture ne doit pas obtenir."""
    id: int
    note: Optional[str]
    simulation: bool


class VmOut(BaseModel):
    id: int
    source_id: int
    source_nom: str
    nom: str
    genre: str = Field(description="vm ou conteneur")
    etat: str = Field(description="marche, arret, suspendue ou inconnu")
    systeme: Optional[str]
    vcpu: Optional[int]
    ram_mo: Optional[int]
    hote: Optional[str]
    grappe: Optional[str]
    vue_le: HorodatageUTC
    disparue_le: Optional[HorodatageUTC] = Field(description="Absente d'un import complet depuis cette date ; vide si presente")


class VmDetailOut(VmOut):
    id_externe: str
    uuid_materiel: Optional[str]
    note: Optional[str]
    cree_le: HorodatageUTC


class VmSourceOut(BaseModel):
    id: int
    nom: str
    genre: str = Field(description="fichier, proxmox ou vcenter")
    nb_vm: int
    nb_disparues: int
    dernier_import_le: Optional[HorodatageUTC]


def lister(session: Session, source_id: int | None = None, disparue: bool | None = None,
           limit: int | None = None, offset: int = 0) -> list[dict]:
    requete = (select(MachineVirtuelle, VmSource.nom).join(VmSource, VmSource.id == MachineVirtuelle.source_id)
               .order_by(func.lower(MachineVirtuelle.nom), MachineVirtuelle.id).offset(offset).limit(limit))
    if source_id is not None:
        requete = requete.where(MachineVirtuelle.source_id == source_id)
    if disparue is not None:
        requete = requete.where(MachineVirtuelle.disparue_le.is_not(None) if disparue
                                else MachineVirtuelle.disparue_le.is_(None))
    return [{**vm.model_dump(), "source_nom": source_nom} for vm, source_nom in session.exec(requete).all()]


def lister_sources(session: Session) -> list[dict]:
    requete = (select(VmSource, func.count(MachineVirtuelle.id), func.count(MachineVirtuelle.disparue_le))
               .outerjoin(MachineVirtuelle, MachineVirtuelle.source_id == VmSource.id)
               .group_by(VmSource.id).order_by(func.lower(VmSource.nom)))
    return [{**source.model_dump(), "nb_vm": total, "nb_disparues": disparues}
            for source, total, disparues in session.exec(requete).all()]


def trouver(session: Session, vm_id: int, verrou: bool = False) -> MachineVirtuelle:
    vm = session.get(MachineVirtuelle, vm_id, with_for_update=verrou or None)
    if not vm:
        raise HTTPException(404, VM_INTROUVABLE)
    return vm


def fiche(session: Session, vm: MachineVirtuelle) -> dict:
    return {**vm.model_dump(), "source_nom": session.get(VmSource, vm.source_id).nom}


def supprimer_disparue(session: Session, vm_id: int) -> None:
    vm = trouver(session, vm_id, verrou=True)
    if vm.disparue_le is None:
        raise HTTPException(409, VM_PRESENTE)
    session.delete(vm)
    session.commit()


def supprimer_source(session: Session, source_id: int) -> int:
    """Efface la source et ses VM (notes comprises) ; rend le nombre de VM effacees."""
    source = session.get(VmSource, source_id, with_for_update=True)
    if not source:
        raise HTTPException(404, SOURCE_INTROUVABLE)
    effacees = session.exec(delete(MachineVirtuelle).where(MachineVirtuelle.source_id == source_id)).rowcount
    session.delete(source)
    session.commit()
    return effacees


class RetentionVmIn(BaseModel):
    """Duree de conservation des VM disparues."""
    model_config = ConfigDict(extra="forbid")
    mois: int = Field(ge=1, le=RETENTION_MAX)


class RetentionVmOut(BaseModel):
    mois: int


class RetentionVmEcritureOut(RetentionVmOut):
    simulation: bool


def retention_mois(session: Session) -> int:
    valeur = appsettings.get(session, RETENTION_KEY)
    return int(valeur) if valeur and valeur.isdigit() else RETENTION_DEFAUT


def regler_retention(session: Session, mois: int, acteur: str, ip: str | None = None) -> None:
    avant = retention_mois(session)
    appsettings.put(session, RETENTION_KEY, str(mois))
    session.commit()
    audit(acteur, "vm_retention", detail=f"conservation des disparues : {avant} -> {mois} mois", ip=ip)


def purger_disparues(session: Session, maintenant: datetime) -> int:
    """Efface (note comprise) les VM disparues depuis plus longtemps que la duree de conservation."""
    limite = datetime.combine(purge.add_months(maintenant.date(), -retention_mois(session)), maintenant.time())
    effacees = session.exec(delete(MachineVirtuelle).where(MachineVirtuelle.disparue_le < limite)).rowcount
    session.commit()
    if effacees:
        audit("systeme", "vm_purge", detail=f"machines supprimees : {effacees}")
    return effacees
