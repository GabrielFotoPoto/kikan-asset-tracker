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

"""Parametrage > Postes (lot 0b-2) : gestion de la liste fermee des postes, reservee au role informatique.

Ajout, modification (libelle, alias, activation), changement de code avec apercu du nombre de salaries concernes.
Jamais de suppression. Chaque ecriture est tracee dans le journal d'audit (codes et champs, jamais de nom de salarie).
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, select

from .. import postes
from ..audit import audit
from ..auth import get_current_account, require_roles
from ..db import get_session
from ..models import Account, Poste

router = APIRouter(
    prefix="/parametres/postes", tags=["parametres"],
    dependencies=[Depends(require_roles("informatique"))],
)

# Lecture pour la fiche salarie : rh, informatique et lecture (codes et libelles seulement, aucun nombre ni nom de salarie).
router_lecture = APIRouter(
    prefix="/postes", tags=["postes"],
    dependencies=[Depends(require_roles("informatique", "rh", "lecture"))],
)

# Bornes larges a l'entree (la validation fine, avec un message clair, est dans app/postes.py).
_TEXTE = 400


class PosteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(max_length=_TEXTE)
    code: str | None = Field(default=None, max_length=_TEXTE, description="Vide : propose depuis le libelle")
    alias: list[str] = Field(default_factory=list, max_length=postes.MAX_NB_ALIAS)


class PosteMaj(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(max_length=_TEXTE)
    alias: list[str] = Field(default_factory=list, max_length=postes.MAX_NB_ALIAS)
    actif: bool = True


class CodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(max_length=_TEXTE)
    apercu: bool = Field(default=False, description="Vrai : controle et compte les salaries concernes, sans rien modifier")
    salaries: int | None = Field(default=None, ge=0, description="Nombre de salaries annonce lors de la confirmation")


def _erreur(exc: ValueError) -> HTTPException:
    return HTTPException(409 if isinstance(exc, postes.PosteConflit) else 422, str(exc))


def _poste(session: Session, poste_id: int) -> Poste:
    poste = session.get(Poste, poste_id)
    if not poste:
        raise HTTPException(404, "Poste introuvable")
    return poste


@router.get("", name="liste_postes")
def lister(session: Session = Depends(get_session)):
    """Tous les postes (actifs et desactives), avec le nombre de salaries rattaches (nombre seulement)."""
    compte = postes.salaries_par_code(session)
    rows = sorted(session.exec(select(Poste)).all(), key=lambda p: (postes.cle(p.libelle), p.code))
    return [postes.vue(p, compte.get(p.code, 0)) for p in rows]


@router_lecture.get("", name="postes_fiche")
def postes_fiche(session: Session = Depends(get_session)):
    """Postes pour la fiche salarie : actifs (proposes) et desactives (affiches sur les fiches qui les portent encore)."""
    rows = sorted(session.exec(select(Poste)).all(), key=lambda p: (postes.cle(p.libelle), p.code))
    return [{"code": p.code, "libelle": p.libelle, "alias": list(p.alias or []), "actif": p.actif} for p in rows]


@router.post("", status_code=201, name="creer_poste")
def creer(data: PosteIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    try:
        poste = postes.creer(session, data.libelle, data.code, data.alias)
    except ValueError as exc:
        raise _erreur(exc) from exc
    session.commit()
    session.refresh(poste)
    audit(account.username, "parametrage", target=f"postes/{poste.id}", detail=f"ajout : {poste.code}")
    return postes.vue(poste, 0)


@router.put("/{poste_id}", name="modifier_poste")
def modifier(poste_id: int, data: PosteMaj, session: Session = Depends(get_session),
             account: Account = Depends(get_current_account)):
    poste = _poste(session, poste_id)
    etait_actif = poste.actif
    try:
        champs = postes.modifier(session, poste, data.libelle, data.alias, data.actif)
    except ValueError as exc:
        raise _erreur(exc) from exc
    session.commit()
    session.refresh(poste)
    if etait_actif != poste.actif:
        audit(account.username, "parametrage", target=f"postes/{poste.id}",
              detail=f"{'reactivation' if poste.actif else 'desactivation'} : {poste.code}")
    autres = [c for c in champs if c != "actif"]
    if autres:
        audit(account.username, "modification", target=f"postes/{poste.id}", detail="champs : " + ", ".join(autres))
    return postes.vue(poste, postes.nombre_salaries(session, poste.code))


@router.put("/{poste_id}/code", name="changer_code_poste")
def changer_code(poste_id: int, data: CodeIn, session: Session = Depends(get_session),
                 account: Account = Depends(get_current_account)):
    """Changement de code : d'abord apercu (nombre de salaries a annoncer), puis confirmation avec ce nombre.

    Les salaries rattaches prennent le nouveau code ; l'ancien reste reconnu comme alias (API, imports, script AD)."""
    poste = _poste(session, poste_id)
    try:
        if data.apercu:
            ch = postes.preparer_changement_code(session, poste, data.code)
            return {"apercu": True, "ancien": ch.ancien, "nouveau": ch.nouveau, "salaries": ch.salaries}
        if data.salaries is None:
            raise postes.PosteInvalide("Confirmation requise : indiquez le nombre de salaries annonce par l'apercu")
        ch = postes.changer_code(session, poste, data.code, data.salaries)
    except ValueError as exc:
        raise _erreur(exc) from exc
    session.commit()
    session.refresh(poste)
    audit(account.username, "poste_code_change", target=f"postes/{poste.id}",
          detail=f"{ch.ancien} -> {ch.nouveau} ; {ch.salaries} salarie(s) mis a jour ; ancien code garde en alias")
    return {"apercu": False, "ancien": ch.ancien, "nouveau": ch.nouveau, "salaries": ch.salaries,
            "poste": postes.vue(poste, postes.nombre_salaries(session, poste.code))}
