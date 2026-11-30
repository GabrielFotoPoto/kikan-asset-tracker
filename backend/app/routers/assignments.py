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

import hashlib
import re
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, NaiveDatetime
from sqlmodel import Session, SQLModel, select

from ..audit import audit
from ..auth import client_ip, get_current_account, require_roles, writer_guard
from ..db import get_session
from ..lecture_minimisee import refuser_sans_detail
from .policies import read_pdf
from ..models import (
    Account,
    Asset,
    AssetStatus,
    Assignment,
    AssignmentAsset,
    Besoin,
    EcheanceReport,
    EchangeRetour,
    EmployeeStatus,
    Entite,
    Policy,
    Signature,
    User,
)
from ..pdf_template import load_template
from ..docname import heure_locale, nom_document
from ..pdfgen import build_receipt
from ..signature_image import (
    HANDWRITTEN_REQUIRED,
    MAX_B64_CHARS,
    SignatureImageError,
    prepare_signature,
)
from .. import acces_remise
from ..charte import append_annex, resolve_policy
from ..signing import seal_pdf
from ..filestore import meta_for, read_document, sha256_hex, store_document
from ..scope import Scope, scope_dep, visible_assignment, visible_user
from .besoins import OUVERTS, settle

router = APIRouter(
    prefix="/assignments", tags=["assignments"],
    dependencies=[Depends(writer_guard("informatique"))],
)


class AssignmentCreate(BaseModel):
    user_id: int
    asset_ids: list[int]
    policy_id: int | None = None
    sans_charte: bool = False  # True : aucune charte jointe (sinon, la charte applicable est jointe d'office)
    cree_par: str | None = None
    besoin_ids: list[int] = Field(default_factory=list, max_length=50)  # besoins soldes par cette remise


class SignRequest(BaseModel):
    """Signature de la remise. Le signataire n'est PAS fourni par le client : il est deduit de la
    fiche du salarie (un eventuel champ 'signataire' envoye est ignore)."""
    consent: bool = False
    signature_image: str | None = Field(default=None, max_length=MAX_B64_CHARS)
    note: str | None = Field(default=None, max_length=500)
    acces_empreinte: str | None = Field(default=None, max_length=64)  # empreinte de la liste d'acces affichee a l'ecran
    strokes: int | None = Field(default=None, ge=0, le=1000)      # nombre de traits (preuve)
    duration_ms: int | None = Field(default=None, ge=0, le=600000)  # duree du trace (preuve)


def _assets_of(session: Session, assignment_id: int) -> list[Asset]:
    links = session.exec(
        select(AssignmentAsset).where(AssignmentAsset.assignment_id == assignment_id)
    ).all()
    return [session.get(Asset, link.asset_id) for link in links]


def _destinataire_remise(session: Session, scope: Scope, user_id: int) -> User:
    """Salarie qui recoit le materiel : dans la portee (404 sinon) et pas encore sorti (409).
    Verrouille comme pour l'echange : une cloture de depart simultanee est vue avant la remise."""
    user = visible_user(session, scope, user_id)
    session.exec(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)).first()
    if user.statut == EmployeeStatus.sorti:
        raise HTTPException(409, "Ce salarié est sorti : aucun matériel ne peut lui être remis")
    return user


@router.post("", response_model=Assignment, status_code=201)
def create_assignment(data: AssignmentCreate, session: Session = Depends(get_session),
                      account: Account = Depends(get_current_account),
                      scope: Scope = Depends(scope_dep)):
    user = _destinataire_remise(session, scope, data.user_id)
    for bid in dict.fromkeys(data.besoin_ids):  # verifie les besoins avant de creer quoi que ce soit
        b = session.get(Besoin, bid)
        if not b or b.user_id != user.id:
            raise HTTPException(400, "Besoin inconnu ou d'un autre salarié")
        if b.statut not in OUVERTS:
            raise HTTPException(409, f"Le besoin {bid} est déjà clos")
    if not data.asset_ids:
        raise HTTPException(400, "Au moins un actif est requis")

    # Verrou sur les actifs (ordre des identifiants : pas d'interblocage) : deux remises simultanees du meme materiel ne passent pas
    # toutes les deux, la seconde attend puis voit l'actif deja affecte.
    ids = sorted(set(data.asset_ids))
    locked = {a.id: a for a in session.exec(select(Asset).where(Asset.id.in_(ids)).order_by(Asset.id).with_for_update()).all()}
    assets = []
    for aid in data.asset_ids:
        asset = locked.get(aid)
        if not asset:
            raise HTTPException(404, f"Actif {aid} introuvable")
        if asset.statut == AssetStatus.affecte:
            raise HTTPException(409, f"Actif {aid} déjà affecté")
        if asset.statut == AssetStatus.reforme:
            raise HTTPException(409, f"Actif {aid} réformé : il ne peut pas être remis")
        if asset.statut == AssetStatus.non_restitue:
            etiq = asset.identifiant_interne if (scope.allows(asset.entite_id) and asset.identifiant_interne) else "selectionne"
            raise HTTPException(409, f"Matériel {etiq} non restitué : il ne peut pas être remis")
        assets.append(asset)

    policy_id = None
    if data.policy_id is not None:
        chosen = session.get(Policy, data.policy_id)
        if not chosen or chosen.statut != "active" or not chosen.fichier_ref:
            raise HTTPException(400, "Charte inconnue ou archivée")
        policy_id = chosen.id
    elif not data.sans_charte:
        applicable = resolve_policy(session, user.entite_id)  # entite, parents, puis charte globale
        policy_id = applicable.id if applicable else None

    assignment = Assignment(
        user_id=data.user_id,
        policy_id=policy_id,
        cree_par=data.cree_par,
        statut="en_cours",
    )
    session.add(assignment)
    session.flush()  # pas de commit ici : les verrous des actifs sont gardes jusqu'au commit final

    for asset in assets:
        asset.statut = AssetStatus.affecte
        asset.maj_le = datetime.utcnow()
        session.add(asset)
        session.add(AssignmentAsset(assignment_id=assignment.id, asset_id=asset.id))
    settled = settle(session, data.besoin_ids, user.id, assignment.id, account.username)
    session.commit()
    if settled:
        audit(account.username, "besoins_soldes", target=str(assignment.id), detail=f"{settled} besoin(s)")
    session.refresh(assignment)
    return assignment


# --- Echange (renouvellement) : remise du nouveau materiel et restitution de l'ancien, en un seul document signe ---

class AncienIn(BaseModel):
    asset_id: int
    destination: Literal["rendu", "stock", "reforme"] = "rendu"   # devenir de l'ancien materiel


class EchangeRequest(BaseModel):
    """Echange pour un salarie en poste. Le signataire est deduit de la fiche du salarie (jamais saisi)."""
    user_id: int
    nouveaux_ids: list[int] = Field(min_length=1, max_length=50)
    anciens: list[AncienIn] = Field(min_length=1, max_length=50)
    joindre_charte: bool = False          # la charte n'est annexee que sur demande (le salarie l'a deja signee a son arrivee)
    policy_id: int | None = None          # charte choisie ; sinon celle qui s'applique a l'entite du salarie
    besoin_ids: list[int] = Field(default_factory=list, max_length=50)
    consent: bool = False
    signature_image: str | None = Field(default=None, max_length=MAX_B64_CHARS)
    note: str | None = Field(default=None, max_length=500)
    acces_empreinte: str | None = Field(default=None, max_length=64)
    strokes: int | None = Field(default=None, ge=0, le=1000)
    duration_ms: int | None = Field(default=None, ge=0, le=600000)


def _detenus(session: Session, user_id: int) -> dict[int, tuple[Asset, list[AssignmentAsset]]]:
    """Materiel actuellement detenu par le salarie : actif affecte, porte par une affectation ouverte et pas encore rendu."""
    rows = session.exec(
        select(AssignmentAsset, Asset, Assignment)
        .join(Asset, Asset.id == AssignmentAsset.asset_id)
        .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
        .where(Assignment.user_id == user_id, Assignment.statut == "en_cours", Asset.statut == AssetStatus.affecte,
               AssignmentAsset.date_retour.is_(None))
    ).all()
    out: dict[int, tuple[Asset, list[AssignmentAsset]]] = {}
    for link, asset, _ in rows:
        out.setdefault(asset.id, (asset, []))[1].append(link)
    return out


def _fiche(a: Asset) -> dict:
    return {"id": a.id, "type": a.type, "marque": a.marque, "modele": a.modele,
            "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne,
            "echeance_renouvellement": a.echeance_renouvellement}


@router.get("/detenteur/{asset_id}", dependencies=[Depends(require_roles("informatique"))])
def detenteur(asset_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Salarie qui detient actuellement ce materiel (pour lancer un renouvellement depuis la page Materiel).
    Un materiel ou un detenteur hors portee recoit la meme reponse qu'un materiel inexistant : son existence n'est pas revelee."""
    row = session.exec(
        select(User, Asset.entite_id)
        .join(Assignment, Assignment.user_id == User.id)
        .join(AssignmentAsset, AssignmentAsset.assignment_id == Assignment.id)
        .join(Asset, Asset.id == AssignmentAsset.asset_id)
        .where(AssignmentAsset.asset_id == asset_id, Assignment.statut == "en_cours", Asset.statut == AssetStatus.affecte,
               AssignmentAsset.date_retour.is_(None))
    ).first()
    if row is None or not scope.allows(row[1]) or not scope.allows(row[0].entite_id):
        raise HTTPException(404, "Ce matériel n'est détenu par aucun salarié")
    user = row[0]
    return {"user_id": user.id, "salarie": f"{user.prenom} {user.nom}".strip()}


@router.get("/echange/recap", dependencies=[Depends(require_roles("informatique"))])
def echange_recap(user_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Donnees de l'ecran d'echange : materiel detenu, charte applicable, acces applicatifs, besoins ouverts."""
    user = visible_user(session, scope, user_id)
    entite = session.get(Entite, user.entite_id) if user.entite_id else None
    policy = resolve_policy(session, user.entite_id)
    besoins = session.exec(select(Besoin).where(Besoin.user_id == user.id, Besoin.statut.in_(OUVERTS)).order_by(Besoin.id)).all()
    return {
        "signature_obligatoire": HANDWRITTEN_REQUIRED,
        "salarie": {"id": user.id, "prenom": user.prenom, "nom": user.nom, "matricule": user.matricule, "service": user.service,
                    "entite": entite.nom if entite else None,
                    "statut": user.statut.value if hasattr(user.statut, "value") else user.statut},
        "detenus": sorted((_fiche(a) for a, _ in _detenus(session, user.id).values()), key=lambda x: x["id"]),
        "charte": {"id": policy.id, "titre": policy.titre, "version": policy.version, "nb_pages": policy.nb_pages} if policy else None,
        "acces_remise": acces_remise.recap_view(session, user.id),
        "besoins": [{"id": b.id, "type": b.type, "gamme": b.gamme, "quantite": b.quantite, "commentaire": b.commentaire,
                     "date_souhaitee": b.date_souhaitee} for b in besoins],
    }


@router.post("/echange", response_model=Signature, status_code=201)
def echange(data: EchangeRequest, request: Request, session: Session = Depends(get_session),
            account: Account = Depends(get_current_account),
            scope: Scope = Depends(scope_dep)):
    """Renouvellement : le nouveau materiel est remis et l'ancien restitue dans une seule operation, un seul document signe
    et scelle, un seul numero. Tout ou rien : rien ne change tant que la signature n'est pas enregistree."""
    user = visible_user(session, scope, data.user_id)
    if user.statut != EmployeeStatus.actif:
        raise HTTPException(409, "L'échange concerne un salarié en poste (statut actif)")

    nouveaux_ids = list(dict.fromkeys(data.nouveaux_ids))
    destinations: dict[int, str] = {}
    for ancien in data.anciens:
        if destinations.setdefault(ancien.asset_id, ancien.destination) != ancien.destination:
            raise HTTPException(400, f"Deux devenirs différents pour le matériel {ancien.asset_id}")
    if set(nouveaux_ids) & set(destinations):
        raise HTTPException(400, "Un même matériel ne peut pas être remis et restitué dans le même échange")
    for bid in dict.fromkeys(data.besoin_ids):  # verifie les besoins avant de modifier quoi que ce soit
        b = session.get(Besoin, bid)
        if not b or b.user_id != user.id:
            raise HTTPException(400, "Besoin inconnu ou d'un autre salarié")
        if b.statut not in OUVERTS:
            raise HTTPException(409, f"Le besoin {bid} est déjà clos")

    # Verrous : le salarie d'abord, puis tout le materiel concerne dans l'ordre des identifiants (pas d'interblocage).
    session.exec(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)).first()
    if user.statut != EmployeeStatus.actif:  # relu apres le verrou : un depart enregistre entre-temps est vu
        raise HTTPException(409, "L'échange concerne un salarié en poste (statut actif)")
    ids = sorted(set(nouveaux_ids) | set(destinations))
    locked = {a.id: a for a in session.exec(select(Asset).where(Asset.id.in_(ids)).order_by(Asset.id).with_for_update()).all()}
    nouveaux: list[Asset] = []
    for aid in nouveaux_ids:
        asset = locked.get(aid)
        if not asset:
            raise HTTPException(404, f"Actif {aid} introuvable")
        if asset.statut == AssetStatus.affecte:
            raise HTTPException(409, f"Actif {aid} déjà affecté")
        if asset.statut == AssetStatus.reforme:
            raise HTTPException(409, f"Actif {aid} réformé : il ne peut pas être remis")
        if asset.statut == AssetStatus.non_restitue:
            etiq = asset.identifiant_interne if (scope.allows(asset.entite_id) and asset.identifiant_interne) else "selectionne"
            raise HTTPException(409, f"Matériel {etiq} non restitué : il ne peut pas être remis")
        nouveaux.append(asset)
    detenus = _detenus(session, user.id)
    anciens: list[Asset] = []
    for aid in destinations:
        if aid not in locked:
            raise HTTPException(404, f"Actif {aid} introuvable")
        if aid not in detenus:
            raise HTTPException(409, f"Le matériel {aid} n'est pas détenu par ce salarié")
        anciens.append(locked[aid])

    policy = None
    if data.joindre_charte:
        if data.policy_id is not None:
            policy = session.get(Policy, data.policy_id)
            if not policy or policy.statut != "active" or not policy.fichier_ref:
                raise HTTPException(400, "Charte inconnue ou archivée")
        else:
            policy = resolve_policy(session, user.entite_id)
            if not policy:
                raise HTTPException(400, "Aucune charte ne s'applique à ce salarié")
    try:
        signature_png, image_meta, methode = prepare_signature(data.consent, data.signature_image)
    except SignatureImageError as exc:
        raise HTTPException(400, str(exc)) from exc
    signataire = f"{user.prenom} {user.nom}".strip()  # deduit de la fiche, jamais saisi librement
    entite = session.get(Entite, user.entite_id) if user.entite_id else None
    charte_pdf = read_pdf(policy) if policy and policy.fichier_ref else None   # empreinte controlee a la lecture
    template = load_template(session)
    acces_items = acces_fp = None
    if acces_remise.include_access(session):
        acces_items = acces_remise.snapshot(session, user.id)
        acces_fp = acces_remise.fingerprint(acces_items)
        if data.acces_empreinte and data.acces_empreinte != acces_fp:
            raise HTTPException(409, "Les accès applicatifs ont changé depuis l'affichage : rechargez l'écran avant de signer")

    now = datetime.utcnow()
    assignment = Assignment(user_id=user.id, policy_id=policy.id if policy else None, cree_par=account.username,
                            statut="en_cours", type="echange")
    session.add(assignment)
    session.flush()   # pas de commit : les verrous sont gardes jusqu'au commit final

    # Nouveau materiel : affecte.
    for asset in nouveaux:
        asset.statut = AssetStatus.affecte
        asset.maj_le = now
        session.add(asset)
        session.add(AssignmentAsset(assignment_id=assignment.id, asset_id=asset.id))
    # Ancien materiel : rendu, remis en stock ou reforme (au choix), date de retour par actif, rattache a l'echange.
    ouvertes: set[int] = set()
    for asset in anciens:
        asset.statut = {"rendu": AssetStatus.rendu, "stock": AssetStatus.stock, "reforme": AssetStatus.reforme}[destinations[asset.id]]
        asset.maj_le = now
        if destinations[asset.id] == "stock" and asset.echeance_renouvellement is not None:
            # Remis en stock, l'ancien materiel vient d'etre remplace : son echeance ne doit pas le faire reapparaitre
            # comme a renouveler (rendu et reforme en sortent deja). La trace va dans l'historique des reports.
            session.add(EcheanceReport(asset_id=asset.id, ancienne=asset.echeance_renouvellement, nouvelle=None,
                                       motif="Échange de matériel : remis en stock", par=account.username))
            asset.echeance_renouvellement = None
        session.add(asset)
        for link in detenus[asset.id][1]:
            link.date_retour = now
            session.add(link)
            ouvertes.add(link.assignment_id)
        session.add(EchangeRetour(assignment_id=assignment.id, asset_id=asset.id, destination=destinations[asset.id]))
    session.flush()
    # Une affectation se cloture quand tout son materiel est parti.
    fermees = []
    for aid in sorted(ouvertes):
        liens = session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == aid)).all()
        if all(l.date_retour is not None or session.get(Asset, l.asset_id).statut != AssetStatus.affecte for l in liens):
            ancienne = session.get(Assignment, aid)
            ancienne.date_restitution = now
            ancienne.statut = "restitue"
            session.add(ancienne)
            fermees.append(aid)
    settled = settle(session, data.besoin_ids, user.id, assignment.id, account.username)

    pdf = build_receipt(
        user={"nom": user.nom, "prenom": user.prenom, "matricule": user.matricule},
        entite_nom=entite.nom if entite else None,
        assets=[_fiche(a) for a in nouveaux], restitues=[_fiche(a) for a in anciens],
        policy_text=policy.texte if policy and not charte_pdf else None,
        charte_info={"titre": policy.titre, "version": policy.version, "sha256": policy.sha256,
                     "nb_pages": policy.nb_pages} if charte_pdf else None,
        title="Accusé d'échange de matériel", kind="echange",
        signature_png=signature_png, signataire=signataire, temoin=account.username, signed_at=now,
        template=template, acces=acces_items,
    )
    if charte_pdf:
        pdf = append_annex(pdf, charte_pdf)
    sealed = seal_pdf(pdf, reason="Échange de matériel", name=signataire)
    reference = store_document(nom_document(session, user, now), sealed,
                               meta_for("Echange", heure_locale(now).year, assignment.id, entite, user, now))
    signature = Signature(
        assignment_id=assignment.id, signataire=signataire, methode=methode, horodatage=now,
        empreinte_doc=hashlib.sha256(sealed).hexdigest(),
        audit_json={
            "type": "echange", "note": data.note, "nb_actifs": len(nouveaux), "nb_restitues": len(anciens),
            "assets_restitues": [a.id for a in anciens], "devenirs": {str(k): v for k, v in destinations.items()},
            "affectations_cloturees": fermees,
            "temoin": account.username, "ip": client_ip(request),
            "user_agent": (request.headers.get("user-agent") or "")[:200],
            "image": image_meta, "traits": data.strokes, "duree_ms": data.duration_ms,
            "acces": None if acces_items is None else {"nb": len(acces_items), "sha256": acces_fp},
            "modele_pdf": None if template["vide"] else {"sha256": template["sha256"], "logo": bool(template["logo"])},
            "charte": {"id": policy.id, "titre": policy.titre, "version": policy.version,
                       "sha256": policy.sha256, "entite_id": policy.entite_id} if charte_pdf else None,
        },
        ged_reference=reference,
    )
    session.add(signature)
    session.commit()
    session.refresh(signature)
    audit(account.username, "echange", target=str(assignment.id), detail=f"{len(nouveaux)} remis, {len(anciens)} restitues")
    if settled:
        audit(account.username, "besoins_soldes", target=str(assignment.id), detail=f"{settled} besoin(s)")
    return signature


class AssignmentOut(SQLModel):
    id: int
    user_id: int
    date_remise: NaiveDatetime                      # creation de l'affectation
    date_restitution: Optional[NaiveDatetime] = None
    policy_id: Optional[int] = None
    statut: str
    cree_par: Optional[str] = None
    type: str = "remise"                            # remise | echange
    date_signature: Optional[NaiveDatetime] = None  # heure de signature de la remise (None tant qu'elle n'est pas signee)
    restitues: list[dict] = []                      # echange : ancien materiel rendu (avec son devenir)


@router.get("", response_model=list[AssignmentOut])
def list_assignments(session: Session = Depends(get_session), user_id: int | None = None, scope: Scope = Depends(scope_dep)):
    stmt = scope.assignments(select(Assignment))
    if user_id is not None:
        stmt = stmt.where(Assignment.user_id == user_id)
    rows = session.exec(stmt).all()
    signed: dict[int, datetime] = {}
    if rows:
        for sig in session.exec(select(Signature).where(Signature.assignment_id.in_([a.id for a in rows]))):
            if (sig.audit_json or {}).get("type") != "restitution" and sig.horodatage:
                signed[sig.assignment_id] = min(sig.horodatage, signed.get(sig.assignment_id, sig.horodatage))
    retours: dict[int, list[dict]] = {}
    if rows:
        for r, asset in session.exec(select(EchangeRetour, Asset).join(Asset, Asset.id == EchangeRetour.asset_id)
                                     .where(EchangeRetour.assignment_id.in_([a.id for a in rows]))):
            retours.setdefault(r.assignment_id, []).append({
                "id": asset.id, "type": asset.type, "marque": asset.marque, "modele": asset.modele,
                "identifiant_interne": asset.identifiant_interne, "destination": r.destination})
    return [AssignmentOut(**a.model_dump(), date_signature=signed.get(a.id), restitues=retours.get(a.id, [])) for a in rows]


@router.get("/{assignment_id}", response_model=Assignment)
def get_assignment(assignment_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    return visible_assignment(session, scope, assignment_id)


def _already_signed(session: Session, assignment_id: int) -> bool:
    """Une remise ne se signe qu'une fois (les restitutions partagent l'identifiant d'affectation)."""
    sigs = session.exec(select(Signature).where(Signature.assignment_id == assignment_id)).all()
    return any((s.audit_json or {}).get("type") != "restitution" for s in sigs)


@router.get("/{assignment_id}/recap")
def recap(assignment_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
          account: Account = Depends(get_current_account)):
    """Recapitulatif affiche sur la tablette avant signature. Role lecture : 404 comme une affectation inexistante (il ne
    signe pas, et le recapitulatif porte le service du salarie)."""
    refuser_sans_detail(account.role, "Affectation introuvable")
    assignment = visible_assignment(session, scope, assignment_id)
    user = session.get(User, assignment.user_id)
    entite = session.get(Entite, user.entite_id) if user and user.entite_id else None
    policy = session.get(Policy, assignment.policy_id) if assignment.policy_id else None
    return {
        "affectation_id": assignment.id,
        "deja_signe": _already_signed(session, assignment_id),
        "signature_obligatoire": HANDWRITTEN_REQUIRED,
        "salarie": {"prenom": user.prenom, "nom": user.nom, "matricule": user.matricule,
                    "service": user.service, "entite": entite.nom if entite else None},
        "materiel": [
            {"type": a.type, "marque": a.marque, "modele": a.modele,
             "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne}
            for a in _assets_of(session, assignment_id)
        ],
        "charte": {
            "id": policy.id, "titre": policy.titre, "version": policy.version, "nb_pages": policy.nb_pages,
            "sha256": policy.sha256, "texte": policy.texte,
        } if policy else None,
        "acces_remise": acces_remise.recap_view(session, user.id),
    }


@router.post("/{assignment_id}/sign", response_model=Signature, status_code=201)
def sign_assignment(
    assignment_id: int,
    data: SignRequest,
    request: Request,
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    assignment = visible_assignment(session, scope, assignment_id)
    # Verrou sur l'affectation : une seconde validation simultanee attend la fin de la premiere, puis recoit 409.
    session.exec(select(Assignment).where(Assignment.id == assignment_id).with_for_update()).first()
    if _already_signed(session, assignment_id):
        raise HTTPException(409, "Cette remise est déjà signée")
    try:
        signature_png, image_meta, methode = prepare_signature(data.consent, data.signature_image)
    except SignatureImageError as exc:
        raise HTTPException(400, str(exc)) from exc

    user = session.get(User, assignment.user_id)
    signataire = f"{user.prenom} {user.nom}".strip()  # deduit de la fiche, jamais saisi librement
    entite = session.get(Entite, user.entite_id) if user and user.entite_id else None
    assets = _assets_of(session, assignment_id)
    policy = session.get(Policy, assignment.policy_id) if assignment.policy_id else None

    user_d = {
        "nom": user.nom, "prenom": user.prenom, "matricule": user.matricule,
    }
    assets_d = [
        {
            "type": a.type, "marque": a.marque, "modele": a.modele,
            "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne,
        }
        for a in assets
    ]

    # La charte jointe est relue depuis le stockage et son empreinte controlee avant d'etre annexee.
    charte_pdf = read_pdf(policy) if policy and policy.fichier_ref else None
    template = load_template(session)
    acces_items = None
    acces_fp = None
    if acces_remise.include_access(session):
        acces_items = acces_remise.snapshot(session, user.id)
        acces_fp = acces_remise.fingerprint(acces_items)
        if data.acces_empreinte and data.acces_empreinte != acces_fp:
            raise HTTPException(409, "Les accès applicatifs ont changé depuis l'affichage : rechargez l'écran avant de signer")
    now = datetime.utcnow()
    pdf = build_receipt(
        user=user_d,
        entite_nom=entite.nom if entite else None,
        assets=assets_d,
        policy_text=policy.texte if policy and not charte_pdf else None,
        charte_info={"titre": policy.titre, "version": policy.version, "sha256": policy.sha256,
                     "nb_pages": policy.nb_pages} if charte_pdf else None,
        kind="remise",
        signature_png=signature_png,
        signataire=signataire,
        temoin=account.username,
        signed_at=now,
        template=template,
        acces=acces_items,
    )
    if charte_pdf:
        pdf = append_annex(pdf, charte_pdf)
    sealed = seal_pdf(pdf, reason="Remise de matériel", name=signataire)
    empreinte = hashlib.sha256(sealed).hexdigest()

    # Rangement par annee (AAAA/...) sur le stockage actif (volume, partage SMB ou WebDAV).
    reference = store_document(nom_document(session, user, now), sealed,
                               meta_for("Remise", heure_locale(now).year, assignment_id, entite, user, now))

    signature = Signature(
        assignment_id=assignment_id,
        signataire=signataire,
        methode=methode,
        horodatage=now,
        empreinte_doc=empreinte,
        # Faisceau de preuves : l'image elle-meme n'est PAS stockee en base (elle reste dans le PDF scelle).
        audit_json={
            "type": "remise", "note": data.note, "nb_actifs": len(assets),
            "temoin": account.username, "ip": client_ip(request),
            "user_agent": (request.headers.get("user-agent") or "")[:200],
            "image": image_meta, "traits": data.strokes, "duree_ms": data.duration_ms,
            "acces": None if acces_items is None else {"nb": len(acces_items), "sha256": acces_fp},
            "modele_pdf": None if template["vide"] else {"sha256": template["sha256"], "logo": bool(template["logo"])},
            "charte": {"id": policy.id, "titre": policy.titre, "version": policy.version,
                       "sha256": policy.sha256, "entite_id": policy.entite_id} if charte_pdf else None,
        },
        ged_reference=reference,
    )
    session.add(signature)
    session.commit()
    session.refresh(signature)
    return signature


@router.get("/{assignment_id}/document")
def get_document(assignment_id: int, type: str = Query("remise", pattern="^(remise|restitution|echange)$"),
                 session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """PDF scelle de la remise (par defaut), de la restitution rattachee a cette affectation (?type=restitution) ou de l'echange
    qui l'a creee (?type=echange).

    Une affectation peut porter deux signatures (remise, puis restitution) : le choix est explicite et deterministe."""
    visible_assignment(session, scope, assignment_id)
    sigs = session.exec(select(Signature).where(Signature.assignment_id == assignment_id).order_by(Signature.id)).all()

    def kind(sig):
        # Le type est dans le faisceau de preuves ; l'ancien nom de fichier (restitution_...) ne sert que de repli.
        known = (sig.audit_json or {}).get("type")
        if known in ("remise", "restitution", "echange"):
            return known
        name = (sig.ged_reference or "").rsplit("/", 1)[-1]
        return "restitution" if name.startswith("restitution_") else "remise"

    sig = next((x for x in sigs if kind(x) == type), None)
    if not sig or not sig.ged_reference:
        raise HTTPException(404, "Document scellé introuvable")
    data = read_document(sig.ged_reference)
    # Detection d'alteration du stockage : l'empreinte enregistree a la signature doit correspondre.
    if sig.empreinte_doc and sha256_hex(data) != sig.empreinte_doc:
        audit("systeme", "document_altere", target=sig.ged_reference, status=500)
        raise HTTPException(500, "Intégrité du document non vérifiée (empreinte différente)")
    # Nom propose au telechargement : celui du fichier range (AAAA_MM_JJ_NOM_PRENOM_ACR_NNN.pdf), sinon l'ancien nom.
    stored = sig.ged_reference.rsplit("/", 1)[-1]
    filename = stored if re.fullmatch(r"[A-Za-z0-9_.\-]+\.pdf", stored) else f"{type}_{assignment_id}.pdf"
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})
