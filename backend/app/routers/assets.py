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

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session, func, select

from ..auth import get_current_account, writer_guard
from ..asset_catalog import AssetCatalog
from ..plafond_recherche import plafond_recherche
from ..audit import audit_en_file, audit_scelle, sceller, trace
from .. import correctifs_appareils, integration, preparations_service
from ..catalogs import canonical_type
from ..db import get_session
from ..models import Account, Asset, AssetBase, AssetStatus, AssetType, AssignmentAsset, EcheanceReport, Entite
from ..scope import Scope, require_in_scope, scope_dep
from ..rules import audit_change, changed_fields, count, refuse_delete, taken
from .. import regles_materiel
from ..notes_materiel import AssetLu, actif_lu, actifs_listes, colonnes_liste_actif, voit_notes

router = APIRouter(
    prefix="/assets", tags=["assets"],
    dependencies=[Depends(writer_guard("informatique"))],
)


@router.get("", response_model=list[AssetLu], response_model_exclude_unset=True)
def list_assets(
    session: Session = Depends(get_session),
    entite_id: int | None = None,
    statut: AssetStatus | None = None,
    scope: Scope = Depends(scope_dep),
    account: Account = Depends(get_current_account),
):
    voir_it = voit_notes(account)
    if not voir_it:
        stmt = scope.where(
            select(*[getattr(Asset, c) for c in colonnes_liste_actif(account.role)],
                   preparations_service.sous_requete_badge(Asset.id).label("_prep_type")),
            Asset.entite_id,
        )
        if entite_id is not None:
            stmt = stmt.where(Asset.entite_id == entite_id)
        if statut is not None:
            stmt = stmt.where(Asset.statut == statut)
        rows = session.exec(stmt).all()
        items = actifs_listes(rows, account)
        for item, row in zip(items, rows):
            if getattr(row, "_prep_type", None):
                item.preparation_active = {"type": row._prep_type}
        return items

    stmt = scope.where(select(*[getattr(Asset, c) for c in colonnes_liste_actif(account.role)]), Asset.entite_id)
    if entite_id is not None:
        stmt = stmt.where(Asset.entite_id == entite_id)
    if statut is not None:
        stmt = stmt.where(Asset.statut == statut)
    items = actifs_listes(session.exec(stmt).all(), account)
    badges = preparations_service.badges_actifs(session, [a.id for a in items], voir_salarie=True, scope=scope)
    for item in items:
        if item.id in badges:
            item.preparation_active = badges[item.id]
    return items


@router.get("/retours-stock")
def retours_stock(session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Materiels en stock qui ont deja ete remis puis restitues : `retour_le` est la date de leur dernier retour.

    Calcule a partir de l'historique des affectations (rien a saisir) ; sert a reperer ce qu'il reste a decider
    (remettre en circulation ou reformer). Un materiel qui repart en affectation ou est reforme n'y figure plus."""
    stmt = (
        select(Asset.id, func.max(AssignmentAsset.date_retour))
        .join(AssignmentAsset, AssignmentAsset.asset_id == Asset.id)
        .where(Asset.statut == AssetStatus.stock, AssignmentAsset.date_retour.is_not(None))
        .group_by(Asset.id)
    )
    stmt = scope.where(stmt, Asset.entite_id).order_by(Asset.id)
    return [{"asset_id": asset_id, "retour_le": retour.isoformat()} for asset_id, retour in session.exec(stmt).all()]


@router.get("/catalogue/marques", dependencies=[Depends(plafond_recherche)])
def catalogue_marques(
    q: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    detail: bool = False,
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
):
    """Marques deja saisies dans le perimetre du compte : recherche partielle (casse et accents ignores), plus utilisees d'abord.

    detail=true renvoie [{nom, count}] ; sinon une simple liste de noms."""
    items = AssetCatalog(session, scope).suggest_marques(q, limit)
    return items if detail else [i["nom"] for i in items]


@router.get("/catalogue/types", response_model=list[str])
def catalogue_types(session: Session = Depends(get_session)):
    """Types d'actifs actifs (liste de parametrage) pour les menus."""
    rows = session.exec(select(AssetType.nom).where(AssetType.actif == True)).all()  # noqa: E712
    return sorted(rows, key=str.lower)


@router.get("/catalogue/modeles", dependencies=[Depends(plafond_recherche)])
def catalogue_modeles(
    marque: str | None = None,
    type: str | None = None,
    q: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    detail: bool = False,
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
):
    """Modeles deja saisis dans le perimetre du compte, filtres par marque ; ceux deja vus avec ce type passent en premier."""
    items = AssetCatalog(session, scope).suggest_modeles(marque, type, q, limit)
    return items if detail else [i["nom"] for i in items]


def _canonical_names(session: Session, data: AssetBase) -> None:
    """Marque et modele : a la casse, aux accents et aux espaces pres, reprend la graphie la plus utilisee."""
    catalog = AssetCatalog(session)
    data.marque = catalog.canon_marque(data.marque)
    data.modele = catalog.canon_modele(data.marque, data.modele)


def _check_asset(session: Session, data: AssetBase, own_id: int | None) -> None:
    refus = regles_materiel.message_refus(data)
    if refus:
        raise HTTPException(422, refus)
    taken(session, Asset, Asset.numero_serie, data.numero_serie, own_id, "Numéro de série")
    taken(session, Asset, Asset.identifiant_interne, data.identifiant_interne, own_id, "Identifiant interne")
    if data.entite_id is not None and not session.get(Entite, data.entite_id):
        raise HTTPException(400, "Entité inconnue")


@router.post("", response_model=Asset, status_code=201)
def create_asset(data: AssetBase, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                 account: Account = Depends(get_current_account)):
    require_in_scope(scope, data.entite_id)
    if data.statut in (AssetStatus.affecte, AssetStatus.rendu, AssetStatus.non_restitue):
        raise HTTPException(409, "Le statut affecté, rendu ou non restitué s'obtient par les parcours dédiés")
    _check_asset(session, data, None)
    data.type = canonical_type(session, data.type)
    _canonical_names(session, data)
    obj = Asset.model_validate(data)
    session.add(obj)
    session.flush()
    audit_en_file(session, account.username, "materiel_creation", target=f"assets/{obj.id}")
    session.commit()
    session.refresh(obj)
    return obj


def visible_asset(session: Session, scope: Scope, asset_id: int) -> Asset:
    """Hors perimetre, un actif est introuvable (meme 404 qu'un actif inexistant)."""
    obj = session.get(Asset, asset_id)
    if not obj or not scope.allows(obj.entite_id):
        raise HTTPException(404, "Actif introuvable")
    return obj


@router.get("/{asset_id}", response_model=AssetLu, response_model_exclude_unset=True)
def get_asset(asset_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
              account: Account = Depends(get_current_account)):
    item = actif_lu(visible_asset(session, scope, asset_id), account)
    badges = preparations_service.badges_actifs(session, [item.id], voir_salarie=voit_notes(account), scope=scope)
    if item.id in badges:
        item.preparation_active = badges[item.id]
    return item


@router.put("/{asset_id}", response_model=Asset)
def update_asset(
    asset_id: int, data: AssetBase,
    session: Session = Depends(get_session), account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    obj = visible_asset(session, scope, asset_id)
    require_in_scope(scope, data.entite_id)  # ni sortir un actif du perimetre, ni y en introduire un hors perimetre
    _check_asset(session, data, obj.id)
    data.type = canonical_type(session, data.type)
    _canonical_names(session, data)
    new = data.model_dump()
    # Les statuts affecte, rendu et non restitue viennent des parcours dedies, pas d'une saisie manuelle.
    if new["statut"] != obj.statut:
        if obj.statut == AssetStatus.affecte:
            raise HTTPException(409, "Cet actif est affecté : il se libère par la restitution du salarié")
        if obj.statut == AssetStatus.non_restitue:
            raise HTTPException(409, "Cet actif est non restitué : son statut ne peut pas être modifié manuellement")
        if new["statut"] in (AssetStatus.affecte, AssetStatus.rendu, AssetStatus.non_restitue):
            raise HTTPException(409, "Le statut affecté, rendu ou non restitué s'obtient par les parcours dédiés")
    fields = changed_fields(obj, new)
    for key, value in new.items():
        setattr(obj, key, value)
    obj.maj_le = datetime.utcnow()
    session.add(obj)
    session.commit()
    session.refresh(obj)
    audit_change(account.username, "assets", obj.id, fields)
    return obj


def reformer_actifs_dans_transaction(session: Session, reformables: list[Asset]) -> None:
    """Passe les actifs au statut reforme dans la transaction courante sans commit."""
    now = datetime.utcnow()
    for obj in reformables:
        obj.statut = AssetStatus.reforme
        obj.maj_le = now
        session.add(obj)
    session.flush()


def supprimer_actif_dans_transaction(session: Session, obj: Asset) -> None:
    """Supprime un actif jamais remis (et ses reports/liens/preparations closes) dans la transaction courante sans commit."""
    for report in session.exec(select(EcheanceReport).where(EcheanceReport.asset_id == obj.id)).all():
        session.delete(report)   # l'historique des reports d'echeance d'un actif jamais remis part avec lui
    preparations_service.retirer_actifs_non_actifs(session, [obj.id])
    integration.retirer_liens(session, "asset", obj.id)
    session.flush()
    session.delete(obj)
    session.flush()


class ReformeLot(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    simulation: bool = True   # vrai : ne change rien, annonce seulement ce qui serait reforme ou refuse


@router.post("/reforme-lot")
def reform_assets_batch(
    data: ReformeLot, session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep), account: Account = Depends(get_current_account),
):
    """Passe plusieurs materiels au statut `reforme` en une fois (decision de mise au rebut apres un retour en stock).

    Un materiel actuellement remis (affecte) se libere par la restitution : il est refuse, comme les materiels deja reformes
    ou hors du perimetre. En simulation (par defaut), rien ne change : la reponse sert de recapitulatif."""
    ids = list(dict.fromkeys(data.ids))
    reformables: list[Asset] = []
    refuses: list[dict] = []
    # Verrou des actifs (ordre des identifiants : pas d'interblocage), comme la remise : sans lui, une remise validee entre la
    # lecture du statut et l'ecriture serait ecrasee (actif reforme alors qu'il est affecte). Pas de verrou en simulation.
    stmt = select(Asset).where(Asset.id.in_(ids)).order_by(Asset.id)
    if not data.simulation:
        stmt = stmt.with_for_update()
    locked = {a.id: a for a in session.exec(stmt).all()}
    for asset_id in ids:
        obj = locked.get(asset_id)
        if not obj or not scope.allows(obj.entite_id):
            refuses.append({"id": asset_id, "raison": "Actif introuvable"})
        elif obj.statut == AssetStatus.affecte:
            refuses.append({"id": asset_id, "raison": "Affecté : il se libère par la restitution du salarié", "identifiant": obj.identifiant_interne})
        elif obj.statut == AssetStatus.reforme:
            refuses.append({"id": asset_id, "raison": "Déjà réformé", "identifiant": obj.identifiant_interne})
        elif obj.statut == AssetStatus.non_restitue:
            refuses.append({"id": asset_id, "raison": "Non restitué : son statut est figé", "identifiant": obj.identifiant_interne})
        else:
            reformables.append(obj)
    ids_ok = [o.id for o in reformables]
    apercu = [
        {"id": o.id, "identifiant": o.identifiant_interne, "type": o.type, "marque": o.marque, "modele": o.modele, "numero_serie": o.numero_serie, "statut": o.statut}
        for o in reformables
    ]
    if not data.simulation:
        reformer_actifs_dans_transaction(session, reformables)
        session.commit()
        for asset_id in ids_ok:
            audit_change(account.username, "assets", asset_id, ["statut"])
    return {"simulation": data.simulation, "reformes": ids_ok, "refuses": refuses, "apercu": apercu if data.simulation else []}


class SuppressionLot(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    simulation: bool = True   # vrai : ne supprime rien, annonce seulement ce qui serait supprime ou refuse


@router.post("/suppression-lot")
def delete_assets_batch(
    data: SuppressionLot, session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep), account: Account = Depends(get_current_account),
):
    """Suppression de plusieurs actifs en une fois, avec les memes garde-fous que la suppression unitaire.

    Un actif deja remis (affectation) ou hors du perimetre du compte est refuse et liste avec sa raison ; les autres sont
    supprimes ensemble (une seule validation). En simulation (par defaut), rien n'est supprime : la reponse sert de recapitulatif."""
    ids = list(dict.fromkeys(data.ids))
    supprimables: list[Asset] = []
    refuses: list[dict] = []
    # Verrou des actifs (ordre des identifiants) : une remise simultanee attend, puis les affectations sont relues avant de
    # supprimer ; sans lui, la suppression pouvait echouer sur la cle etrangere (erreur 500). Pas de verrou en simulation.
    stmt = select(Asset).where(Asset.id.in_(ids)).order_by(Asset.id)
    if not data.simulation:
        stmt = stmt.with_for_update()
    locked = {a.id: a for a in session.exec(stmt).all()}
    actifs_prep = preparations_service.actifs_dans_preparation_active(session, ids)
    for asset_id in ids:
        obj = locked.get(asset_id)
        if not obj or not scope.allows(obj.entite_id):
            refuses.append({"id": asset_id, "raison": "Actif introuvable"})
        elif count(session, AssignmentAsset, AssignmentAsset.asset_id == obj.id):
            raison = ("Non restitué : conservé dans l'inventaire" if obj.statut == AssetStatus.non_restitue
                      else "Déjà remis : passez-le au statut réformé")
            refuses.append({"id": asset_id, "raison": raison, "identifiant": obj.identifiant_interne})
        elif obj.id in actifs_prep:
            refuses.append({"id": asset_id, "raison": "Visé par une préparation à signer", "identifiant": obj.identifiant_interne})
        else:
            supprimables.append(obj)
    supprimes_ids = [o.id for o in supprimables]
    apercu = [
        {"id": o.id, "identifiant": o.identifiant_interne, "type": o.type, "marque": o.marque, "modele": o.modele, "numero_serie": o.numero_serie}
        for o in supprimables
    ]
    if not data.simulation:
        correctifs_appareils.verrouiller_avant_suppression(session, supprimes_ids)
        for obj in supprimables:
            supprimer_actif_dans_transaction(session, obj)
        sceller(session, [trace(account.username, "suppression", target=f"assets/{asset_id}", detail="suppression en lot")
                          for asset_id in supprimes_ids])
        session.commit()
    return {
        "simulation": data.simulation,
        "supprimes": supprimes_ids,
        "refuses": refuses,
        "apercu": apercu if data.simulation else [],
    }


@router.delete("/{asset_id}", status_code=204)
def delete_asset(asset_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                 account: Account = Depends(get_current_account)):
    visible_asset(session, scope, asset_id)   # hors perimetre : 404 sans attendre, avant tout verrou
    # Relu sous verrou avant les refus : supprime entre-temps, 404 et aucune trace ; remis entre-temps, refus.
    obj = session.exec(select(Asset).where(Asset.id == asset_id).with_for_update()
                       .execution_options(populate_existing=True)).first()
    if not obj or not scope.allows(obj.entite_id):
        raise HTTPException(404, "Actif introuvable")
    refuse_delete(
        "cet actif",
        {"affectation(s)": count(session, AssignmentAsset, AssignmentAsset.asset_id == obj.id)},
        ("Un matériel non restitué se conserve dans l'inventaire (son statut est figé)." if obj.statut == AssetStatus.non_restitue
         else "Un actif déjà remis se conserve : passez-le au statut réformé."),
    )
    if preparations_service.actif_dans_preparation_active(session, obj.id):
        raise HTTPException(409, "Cet actif est visé par une préparation à signer (annulez-la d'abord).")
    correctifs_appareils.verrouiller_avant_suppression(session, [obj.id])
    supprimer_actif_dans_transaction(session, obj)
    audit_scelle(session, account.username, "suppression", target=f"assets/{asset_id}")
    session.commit()
