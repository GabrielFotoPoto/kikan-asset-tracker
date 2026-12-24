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

"""Entites / filiales : creation, modification (propagation du code, pas de cycle) et suppression protegee.

Toutes soumises a la portee du compte (defense en profondeur : seule l'informatique ecrit ici, et sa portee est toujours
globale) : seul un compte global cree une entite ; hors portee, une entite est introuvable (404) comme une entite inexistante ;
une nouvelle parente hors portee est interdite (403)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from ..audit import audit_scelle
from ..auth import get_current_account, writer_guard
from ..db import get_session
from ..hierarchie_entites import motif_parent_invalide
from ..importer import refus_creation_entite
from ..models import Account, Application, Asset, Entite, EntiteBase, Policy, User
from ..scope import HORS_PERIMETRE, Scope, require_in_scope, scope_dep
from ..rules import changed_fields, count, detail_champs, refuse_delete, taken

router = APIRouter(
    prefix="/entites", tags=["entites"],
    dependencies=[Depends(writer_guard("informatique"))],
)


def _by_code(session: Session, code: str | None) -> Entite | None:
    return session.exec(select(Entite).where(Entite.code == code)).first() if code else None


def _clean(data: EntiteBase) -> dict:
    values = data.model_dump()
    values["code"] = (values["code"] or "").strip()
    values["nom"] = (values["nom"] or "").strip()
    values["code_parent"] = (values["code_parent"] or "").strip() or None
    if not values["code"] or not values["nom"]:
        raise HTTPException(400, "Le code et le nom sont obligatoires")
    return values


def _check_parent(session: Session, code: str, parent_code: str | None, own_id: int | None) -> None:
    """Le parent doit exister et ne doit pas creer de boucle dans la hierarchie (meme regle que l'import)."""
    motif = motif_parent_invalide(code, parent_code, own_id, lambda c: _by_code(session, c))
    if motif:
        raise HTTPException(400, motif)


def _visible(session: Session, scope: Scope, entite_id: int) -> Entite:
    obj = session.get(Entite, entite_id)
    if not obj or not scope.allows(obj.id):
        raise HTTPException(404, "Entité introuvable")
    return obj


def _exiger_parent_dans_portee(session: Session, scope: Scope, parent_code: str | None) -> None:
    """Compte limite : la nouvelle parente doit etre dans sa portee (403). Une parente inconnue est refusee comme une parente
    hors portee : le refus ne revele pas si un code existe ailleurs. Sans parente, l'entite sortirait de la portee."""
    if scope.globale:
        return
    parent = _by_code(session, parent_code)
    if parent_code and (parent is None or not scope.allows(parent.id)):
        raise HTTPException(403, HORS_PERIMETRE)
    require_in_scope(scope, parent.id if parent else None)


def lister_entites(session: Session, scope: Scope) -> list[Entite]:
    """Entites du perimetre : ecran et /v1."""
    return session.exec(scope.where(select(Entite), Entite.id)).all()


def entite_visible(session: Session, scope: Scope, entite_id: int) -> Entite:
    """Une entite du perimetre : ecran et /v1 ; 404 identique hors perimetre et inexistante."""
    return _visible(session, scope, entite_id)


def valeurs_creation(session: Session, scope: Scope, data: EntiteBase) -> dict:
    """Controles de la creation (ecran et /v1) : portee globale, code libre, parente existante et sans boucle."""
    motif_portee = refus_creation_entite(scope)
    if motif_portee:
        raise HTTPException(403, motif_portee)
    values = _clean(data)
    taken(session, Entite, Entite.code, values["code"], None, "Code d'entité", ci=False)
    _check_parent(session, values["code"], values["code_parent"], None)
    return values


@router.get("", response_model=list[Entite])
def list_entites(session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    return lister_entites(session, scope)


@router.post("", response_model=Entite, status_code=201)
def create_entite(data: EntiteBase, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                  account: Account = Depends(get_current_account)):
    obj = Entite(**valeurs_creation(session, scope, data))
    session.add(obj)
    session.flush()   # la trace designe l'entite par son numero
    audit_scelle(session, account.username, "entite_creation", target=f"entites/{obj.id}")
    session.commit()
    session.refresh(obj)
    return obj


@router.get("/{entite_id}", response_model=Entite)
def get_entite(entite_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    return entite_visible(session, scope, entite_id)


def modifier_entite(session: Session, scope: Scope, obj: Entite, data: EntiteBase) -> list[str]:
    """Modification d'une entite (ecran et /v1), sans validation ; renvoie les champs changes (journal)."""
    values = _clean(data)
    if values["code_parent"] != obj.code_parent:
        _exiger_parent_dans_portee(session, scope, values["code_parent"])
    taken(session, Entite, Entite.code, values["code"], obj.id, "Code d'entité", ci=False)
    _check_parent(session, values["code"], values["code_parent"], obj.id)
    fields = changed_fields(obj, values)
    old_code = obj.code
    for key, value in values.items():
        setattr(obj, key, value)
    session.add(obj)
    if values["code"] != old_code:
        # Le lien parent est porte par le code : les filiales suivent le renommage.
        for child in session.exec(select(Entite).where(Entite.code_parent == old_code)).all():
            child.code_parent = values["code"]
            session.add(child)
    return fields


@router.put("/{entite_id}", response_model=Entite)
def update_entite(
    entite_id: int, data: EntiteBase,
    session: Session = Depends(get_session), account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    obj = _visible(session, scope, entite_id)
    fields = modifier_entite(session, scope, obj, data)
    audit_scelle(session, account.username, "modification", target=f"entites/{obj.id}", detail=detail_champs(fields))
    session.commit()
    session.refresh(obj)
    return obj


@router.delete("/{entite_id}", status_code=204)
def delete_entite(entite_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                  account: Account = Depends(get_current_account)):
    obj = _visible(session, scope, entite_id)
    refuse_delete(
        "cette entité",
        {
            "salarié(s)": count(session, User, User.entite_id == obj.id),
            "actif(s)": count(session, Asset, Asset.entite_id == obj.id),
            "application(s)": count(session, Application, Application.entite_id == obj.id),
            "charte(s)": count(session, Policy, Policy.entite_id == obj.id),
            "entité(s) fille(s)": count(session, Entite, Entite.code_parent == obj.code),
        },
        "Désactivez l'entité (actif = non) plutôt que de la supprimer.",
    )
    session.delete(obj)
    audit_scelle(session, account.username, "entite_suppression", target=f"entites/{entite_id}")
    session.commit()
