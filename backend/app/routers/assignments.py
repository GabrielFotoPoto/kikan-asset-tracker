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

from ..audit import audit, audit_en_file
from ..auth import client_ip, get_current_account, require_roles, writer_guard
from ..db import get_session
from ..detentions import conditions_detention, ligne_soldee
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
    PreparationMouvement,
    Signature,
    User,
    utcnow,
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
from .. import acces_remise, preparations_service, remise_service, trace_export, webhooks
from ..arrivees import Refus
from ..arrivees import Refus
from ..charte import resolve_policy
from ..signing import seal_pdf
from ..filestore import meta_for, store_document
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


@router.post("", response_model=Assignment, status_code=201)
def create_assignment(data: AssignmentCreate, session: Session = Depends(get_session),
                      account: Account = Depends(get_current_account),
                      scope: Scope = Depends(scope_dep)):
    """Remise a signer (regles communes avec l'API /v1 : remise_service) ; salarie dans la portee (404 sinon), pas sorti (409)."""
    user = visible_user(session, scope, data.user_id)
    try:
        cree = remise_service.creer_remise(session, scope, user, data.asset_ids, data.besoin_ids, profil=account.role,
                                           cree_par=data.cree_par, acteur=account.username, policy_id=data.policy_id,
                                           sans_charte=data.sans_charte)
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    audit_en_file(session, account.username, "remise_creation", target=f"remises/{cree.assignment.id}",
                  detail=f"{len(data.asset_ids)} actif(s)")
    session.commit()
    if cree.besoins_soldes:
        audit(account.username, "besoins_soldes", target=str(cree.assignment.id), detail=f"{cree.besoins_soldes} besoin(s)")
    session.refresh(cree.assignment)
    return cree.assignment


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
        .where(Assignment.user_id == user_id, *conditions_detention())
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
        if all(ligne_soldee(l, session.get(Asset, l.asset_id)) for l in liens):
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
        charte_pdf=charte_pdf,
        title="Accusé d'échange de matériel", kind="echange",
        signature_png=signature_png, signataire=signataire, temoin=account.username, signed_at=now,
        template=template, acces=acces_items,
    )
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
    # Evenements sortants : la nouvelle remise, puis chaque ancienne remise restituee ; depose apres commit seulement.
    webhooks.declarer(session, "remise.signee", assignment.id)
    for ancienne_id in sorted(ouvertes):
        webhooks.declarer(session, "restitution.signee", ancienne_id)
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
    signed = remise_service.dates_signature(session, [a.id for a in rows])
    retours: dict[int, list[dict]] = {}
    if rows:
        for r, asset in session.exec(select(EchangeRetour, Asset).join(Asset, Asset.id == EchangeRetour.asset_id)
                                     .where(EchangeRetour.assignment_id.in_([a.id for a in rows]))):
            retours.setdefault(r.assignment_id, []).append({
                "id": asset.id, "type": asset.type, "marque": asset.marque, "modele": asset.modele,
                "identifiant_interne": asset.identifiant_interne, "destination": r.destination})
    return [AssignmentOut(**a.model_dump(), date_signature=signed.get(a.id), restitues=retours.get(a.id, [])) for a in rows]


class SignerPreparationRequest(BaseModel):
    consent: bool = False
    signature_image: str | None = Field(default=None, max_length=MAX_B64_CHARS)
    acces_empreinte: str | None = Field(default=None, max_length=64)
    strokes: int | None = Field(default=None, ge=0, le=1000)
    duration_ms: int | None = Field(default=None, ge=0, le=600000)


def _serialiser_preparation(session: Session, prep: PreparationMouvement, *, detail: bool = False) -> dict:
    user = session.get(User, prep.user_id)
    entite = session.get(Entite, user.entite_id) if user and user.entite_id else None
    now = utcnow()
    statut = "expiree" if prep.statut == "a_signer" and prep.expire_le <= now else prep.statut
    nouveaux_ids = list(prep.nouveaux_ids_json or [])
    anciens_cfg = list(prep.anciens_json or [])
    anciens_ids = [int(x["asset_id"]) for x in anciens_cfg]
    assets = {a.id: a for a in session.exec(select(Asset).where(Asset.id.in_(set(nouveaux_ids) | set(anciens_ids)))).all()} if (nouveaux_ids or anciens_ids) else {}
    dest_map = {int(x["asset_id"]): x.get("destination", "rendu") for x in anciens_cfg}
    res = {
        "id": prep.id,
        "type": prep.type,
        "statut": statut,
        "user_id": prep.user_id,
        "salarie": f"{user.prenom} {user.nom}".strip() if user else "",
        "matricule": user.matricule if user else None,
        "cree_par": prep.cree_par,
        "cree_le": prep.cree_le,
        "expire_le": prep.expire_le,
        "note": prep.note,
        "nouveaux": [_fiche(assets[aid]) for aid in nouveaux_ids if aid in assets],
        "anciens": [{**_fiche(assets[aid]), "destination": dest_map.get(aid, "rendu")} for aid in anciens_ids if aid in assets],
        "besoin_ids": list(prep.besoin_ids_json or []),
        "joindre_charte": prep.joindre_charte,
        "assignment_id": prep.assignment_id,
    }
    if detail and user is not None:
        policy = session.get(Policy, prep.policy_id) if prep.policy_id else (resolve_policy(session, user.entite_id) if prep.joindre_charte else None)
        besoins = session.exec(select(Besoin).where(Besoin.id.in_(prep.besoin_ids_json)).order_by(Besoin.id)).all() if prep.besoin_ids_json else []
        situation_valide = True
        erreur_situation = None
        try:
            preparations_service.verifier_situation_preparation(session, prep, now=now)
        except Refus as exc:
            situation_valide = False
            erreur_situation = exc.message
        res.update({
            "signature_obligatoire": HANDWRITTEN_REQUIRED,
            "situation_valide": situation_valide,
            "erreur_situation": erreur_situation,
            "salarie_detail": {
                "id": user.id, "prenom": user.prenom, "nom": user.nom, "matricule": user.matricule,
                "service": user.service, "entite": entite.nom if entite else None,
                "statut": user.statut.value if hasattr(user.statut, "value") else user.statut,
            },
            "charte": {"id": policy.id, "titre": policy.titre, "version": policy.version, "nb_pages": policy.nb_pages} if policy else None,
            "acces_remise": acces_remise.recap_view(session, user.id) if prep.type == "echange" else None,
            "besoins": [{"id": b.id, "type": b.type, "gamme": b.gamme, "quantite": b.quantite} for b in besoins],
        })
    return res


@router.get("/preparations", dependencies=[Depends(require_roles("informatique"))])
def list_preparations(session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Liste des preparations a signer ou recemment expirees du perimetre."""
    q = select(PreparationMouvement).join(User, User.id == PreparationMouvement.user_id).where(
        PreparationMouvement.statut.in_(("a_signer", "expiree"))
    )
    if not scope.globale:
        if not scope.ids:
            return []
        q = q.where(User.entite_id.in_(scope.ids))
    rows = session.exec(q.order_by(PreparationMouvement.id.desc())).all()
    return [_serialiser_preparation(session, p) for p in rows]


@router.get("/preparations/{prep_id}", dependencies=[Depends(require_roles("informatique"))])
def get_preparation(prep_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    prep = session.get(PreparationMouvement, prep_id)
    user = session.get(User, prep.user_id) if prep else None
    if prep is None or user is None or not scope.allows(user.entite_id):
        raise HTTPException(404, "Préparation introuvable")
    return _serialiser_preparation(session, prep, detail=True)


@router.post("/preparations/{prep_id}/annuler", dependencies=[Depends(require_roles("informatique"))])
def annuler_preparation(prep_id: int, session: Session = Depends(get_session),
                        account: Account = Depends(get_current_account), scope: Scope = Depends(scope_dep)):
    try:
        prep = preparations_service.annuler_preparation(session, scope, prep_id, acteur=account.username)
    except Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    session.commit()
    audit(account.username, "preparation_annulee", target=f"preparations/{prep.id}", detail=prep.type)
    return {"id": prep.id, "statut": prep.statut}


@router.post("/preparations/{prep_id}/signer", response_model=Signature, status_code=201,
             dependencies=[Depends(require_roles("informatique"))])
def signer_preparation(prep_id: int, data: SignerPreparationRequest, request: Request,
                       session: Session = Depends(get_session), account: Account = Depends(get_current_account),
                       scope: Scope = Depends(scope_dep)):
    """Execute et signe une preparation d'echange ou de restitution sous verrous."""
    prep_init = session.get(PreparationMouvement, prep_id)
    user_init = session.get(User, prep_init.user_id) if prep_init else None
    if prep_init is None or user_init is None or not scope.allows(user_init.entite_id):
        raise HTTPException(404, "Préparation introuvable")

    session.exec(select(User).where(User.id == prep_init.user_id).with_for_update().execution_options(populate_existing=True)).first()
    prep = session.exec(select(PreparationMouvement).where(PreparationMouvement.id == prep_id).with_for_update().execution_options(populate_existing=True)).first()
    if prep is None:
        raise HTTPException(404, "Préparation introuvable")
    try:
        user, nouveaux, anciens, detenus, besoins, policy = preparations_service.verifier_situation_preparation(session, prep)
    except Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc

    try:
        signature_png, image_meta, methode = prepare_signature(data.consent, data.signature_image)
    except SignatureImageError as exc:
        raise HTTPException(400, str(exc)) from exc

    signataire = f"{user.prenom} {user.nom}".strip()
    entite = session.get(Entite, user.entite_id) if user.entite_id else None
    template = load_template(session)
    now = utcnow()

    if prep.type == "echange":
        destinations = {int(x["asset_id"]): x.get("destination", "rendu") for x in (prep.anciens_json or [])}
        charte_pdf = read_pdf(policy) if policy and policy.fichier_ref else None
        acces_items = acces_fp = None
        if acces_remise.include_access(session):
            acces_items = acces_remise.snapshot(session, user.id)
            acces_fp = acces_remise.fingerprint(acces_items)
            if data.acces_empreinte and data.acces_empreinte != acces_fp:
                raise HTTPException(409, "Les accès applicatifs ont changé depuis l'affichage : rechargez l'écran avant de signer")

        assignment = Assignment(user_id=user.id, policy_id=policy.id if policy else None, cree_par=account.username,
                                statut="en_cours", type="echange")
        session.add(assignment)
        session.flush()
        for asset in nouveaux:
            asset.statut = AssetStatus.affecte
            asset.maj_le = now
            session.add(asset)
            session.add(AssignmentAsset(assignment_id=assignment.id, asset_id=asset.id))
        ouvertes: set[int] = set()
        for asset in anciens:
            dest = destinations[asset.id]
            asset.statut = {"rendu": AssetStatus.rendu, "stock": AssetStatus.stock, "reforme": AssetStatus.reforme}[dest]
            asset.maj_le = now
            if dest == "stock" and asset.echeance_renouvellement is not None:
                session.add(EcheanceReport(asset_id=asset.id, ancienne=asset.echeance_renouvellement, nouvelle=None,
                                           motif="Échange de matériel : remis en stock", par=account.username))
                asset.echeance_renouvellement = None
            session.add(asset)
            for link in detenus[asset.id][1]:
                link.date_retour = now
                session.add(link)
                ouvertes.add(link.assignment_id)
            session.add(EchangeRetour(assignment_id=assignment.id, asset_id=asset.id, destination=dest))
        session.flush()
        fermees = []
        for aid in sorted(ouvertes):
            liens = session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == aid)).all()
            if all(ligne_soldee(l, session.get(Asset, l.asset_id)) for l in liens):
                ancienne = session.get(Assignment, aid)
                ancienne.date_restitution = now
                ancienne.statut = "restitue"
                session.add(ancienne)
                fermees.append(aid)
        settled = settle(session, list(prep.besoin_ids_json or []), user.id, assignment.id, account.username)
        pdf = build_receipt(
            user={"nom": user.nom, "prenom": user.prenom, "matricule": user.matricule},
            entite_nom=entite.nom if entite else None,
            assets=[_fiche(a) for a in nouveaux], restitues=[_fiche(a) for a in anciens],
            policy_text=policy.texte if policy and not charte_pdf else None,
            charte_info={"titre": policy.titre, "version": policy.version, "sha256": policy.sha256,
                         "nb_pages": policy.nb_pages} if charte_pdf else None,
            charte_pdf=charte_pdf,
            title="Accusé d'échange de matériel", kind="echange",
            signature_png=signature_png, signataire=signataire, temoin=account.username, signed_at=now,
            template=template, acces=acces_items,
        )
        sealed = seal_pdf(pdf, reason="Échange de matériel", name=signataire)
        reference = store_document(nom_document(session, user, now), sealed,
                                   meta_for("Echange", heure_locale(now).year, assignment.id, entite, user, now))
        signature = Signature(
            assignment_id=assignment.id, signataire=signataire, methode=methode, horodatage=now,
            empreinte_doc=hashlib.sha256(sealed).hexdigest(),
            audit_json={
                "type": "echange", "note": prep.note, "preparation_id": prep.id,
                "nb_actifs": len(nouveaux), "nb_restitues": len(anciens),
                "assets_restitues": [a.id for a in anciens], "devenirs": {str(k): v for k, v in destinations.items()},
                "affectations_cloturees": fermees, "temoin": account.username, "ip": client_ip(request),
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
        prep.statut = "signee"
        prep.assignment_id = assignment.id
        prep.traite_le = now
        prep.traite_par = account.username
        session.add(prep)
        webhooks.declarer(session, "remise.signee", assignment.id)
        for ancienne_id in sorted(ouvertes):
            webhooks.declarer(session, "restitution.signee", ancienne_id)
        session.commit()
        session.refresh(signature)
        audit(account.username, "echange", target=str(assignment.id), detail=f"preparation={prep.id}, {len(nouveaux)} remis, {len(anciens)} restitues")
        if settled:
            audit(account.username, "besoins_soldes", target=str(assignment.id), detail=f"{settled} besoin(s)")
        return signature

    from ..depart_service import cloturer_si_vide
    assignment_ids: set[int] = set()
    for asset in anciens:
        asset.statut = AssetStatus.rendu
        asset.maj_le = now
        session.add(asset)
        for link in detenus[asset.id][1]:
            link.date_retour = now
            session.add(link)
            assignment_ids.add(link.assignment_id)
    for aid in sorted(assignment_ids):
        links = session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == aid)).all()
        if all(ligne_soldee(l, session.get(Asset, l.asset_id)) for l in links):
            ancienne = session.get(Assignment, aid)
            ancienne.date_restitution = now
            ancienne.statut = "restitue"
            session.add(ancienne)
    pdf = build_receipt(
        user={"nom": user.nom, "prenom": user.prenom, "matricule": user.matricule},
        entite_nom=entite.nom if entite else None,
        assets=[_fiche(a) for a in anciens],
        title="Accusé de restitution de matériel", kind="restitution",
        signature_png=signature_png, signataire=signataire, temoin=account.username, signed_at=now,
        template=template,
    )
    sealed = seal_pdf(pdf, reason="Restitution de matériel", name=signataire)
    reference = store_document(nom_document(session, user, now), sealed,
                               meta_for("Restitution", heure_locale(now).year, None, entite, user, now))
    cible_aid = sorted(assignment_ids)[0]
    signature = Signature(
        assignment_id=cible_aid, signataire=signataire, methode=methode, horodatage=now,
        empreinte_doc=hashlib.sha256(sealed).hexdigest(),
        audit_json={
            "type": "restitution", "preparation_id": prep.id,
            "assignments": sorted(assignment_ids), "assets": [a.id for a in anciens],
            "temoin": account.username, "ip": client_ip(request),
            "user_agent": (request.headers.get("user-agent") or "")[:200],
            "image": image_meta, "traits": data.strokes, "duree_ms": data.duration_ms,
        },
        ged_reference=reference,
    )
    session.add(signature)
    prep.statut = "signee"
    prep.assignment_id = cible_aid
    prep.traite_le = now
    prep.traite_par = account.username
    session.add(prep)
    session.flush()
    cloturer_si_vide(session, user)
    for ancienne_id in sorted(assignment_ids):
        webhooks.declarer(session, "restitution.signee", ancienne_id)
    session.commit()
    session.refresh(signature)
    audit(account.username, "restitution", target=str(cible_aid), detail=f"preparation={prep.id}, {len(anciens)} restitue(s)")
    return signature


@router.get("/{assignment_id}", response_model=Assignment)
def get_assignment(assignment_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    return visible_assignment(session, scope, assignment_id)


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
        "deja_signe": remise_service.deja_signee(session, assignment_id),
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
    # Ordre canonique des verrous (ordre_verrous.py) : salarie (rang 3), puis actifs, lignes d'affectation et affectation
    # (rang 7, par identifiant croissant). Evite tout interblocage avec une restitution, un echange ou un constat simultane
    # (qui verrouillent User puis les actifs/affectations) et garantit que le recu ne liste jamais du materiel deja rendu.
    user = session.exec(
        select(User).where(User.id == assignment.user_id).with_for_update().execution_options(populate_existing=True)
    ).first()
    if user is None:
        raise HTTPException(404, "Affectation introuvable")
    asset_ids = sorted(set(session.exec(
        select(AssignmentAsset.asset_id).where(AssignmentAsset.assignment_id == assignment_id)
    ).all()))
    assets = list(session.exec(
        select(Asset).where(Asset.id.in_(asset_ids)).order_by(Asset.id)
        .with_for_update().execution_options(populate_existing=True)
    ).all()) if asset_ids else []
    liens = list(session.exec(
        select(AssignmentAsset).where(AssignmentAsset.assignment_id == assignment_id)
        .order_by(AssignmentAsset.asset_id).with_for_update().execution_options(populate_existing=True)
    ).all())
    assignment = session.exec(
        select(Assignment).where(Assignment.id == assignment_id)
        .with_for_update().execution_options(populate_existing=True)
    ).first()
    if assignment is None:
        raise HTTPException(404, "Affectation introuvable")
    if remise_service.deja_signee(session, assignment_id):
        raise HTTPException(409, "Cette remise est déjà signée")
    if (
        assignment.statut != "en_cours"
        or not liens
        or len(assets) != len(liens)
        or any(l.date_retour is not None or l.non_restitue_le is not None for l in liens)
        or any(a.statut != AssetStatus.affecte for a in assets)
    ):
        raise HTTPException(409, "Cette remise ne peut plus être signée : tout ou partie du matériel a déjà été restitué ou modifié")
    try:
        signature_png, image_meta, methode = prepare_signature(data.consent, data.signature_image)
    except SignatureImageError as exc:
        raise HTTPException(400, str(exc)) from exc

    signataire = f"{user.prenom} {user.nom}".strip()  # deduit de la fiche, jamais saisi librement
    entite = session.get(Entite, user.entite_id) if user.entite_id else None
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
        charte_pdf=charte_pdf,
        kind="remise",
        signature_png=signature_png,
        signataire=signataire,
        temoin=account.username,
        signed_at=now,
        template=template,
        acces=acces_items,
    )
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
    session.flush()
    audit_en_file(session, account.username, "remise_signee", target=f"remises/{assignment_id}",
                  detail=f"signature={signature.id}")
    # Evenement sortant : depose seulement apres le commit ci-dessous (jamais si la transaction echoue).
    webhooks.declarer(session, "remise.signee", assignment_id)
    session.commit()
    session.refresh(signature)
    return signature


@router.get("/{assignment_id}/document")
def get_document(assignment_id: int, type: str = Query("remise", pattern="^(remise|restitution|echange)$"),
                 session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                 account: Account = Depends(get_current_account)):
    """PDF scelle de la remise (par defaut), de la restitution rattachee a cette affectation (?type=restitution) ou de l'echange
    qui l'a creee (?type=echange).

    Une affectation peut porter deux signatures (remise, puis restitution) : le choix est explicite et deterministe."""
    visible_assignment(session, scope, assignment_id)
    try:
        data, sig = remise_service.document_scelle(session, assignment_id, type)
    except Refus as exc:
        if exc.code == 404:
            raise HTTPException(404, remise_service.DOCUMENT_INTROUVABLE) from exc
        raise HTTPException(500, remise_service.DOCUMENT_ALTERE) from exc
    # Nom propose au telechargement : celui du fichier range (AAAA_MM_JJ_NOM_PRENOM_ACR_NNN.pdf), sinon l'ancien nom.
    stored = sig.ged_reference.rsplit("/", 1)[-1]
    filename = stored if re.fullmatch(r"[A-Za-z0-9_.\-]+\.pdf", stored) else f"{type}_{assignment_id}.pdf"
    trace_export.tracer_export(session, account, scope, "export_remise_document", format="pdf", lignes=1, cible=f"remises/{assignment_id}")
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})
