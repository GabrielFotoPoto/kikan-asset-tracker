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

"""Depart d'un salarie et restitution signee du materiel (A.5.11).

Accessible aux roles RH et informatique (la restitution peut etre conduite par
l'un ou l'autre ; la remise a l'arrivee reste reservee a l'informatique).
La declaration et la cloture d'un depart suivent les regles communes avec l'API /v1 (depart_service, depart_regles).
"""
import hashlib
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session, select

from ..arrivees import Refus
from ..audit import audit_en_file
from ..resultats import MODIFIE
from .. import webhooks
from ..depart_comptes import comptes_a_desactiver
from ..depart_service import cloturer, cloturer_si_vide, declarer, detenus
from ..detentions import ligne_soldee
from ..remise_service import constater_non_restitution
from ..auth import client_ip, get_current_account, require_roles, writer_guard
from ..scope import Scope, scope_dep, visible_user, visible_user_verrouille
from ..db import get_session
from ..lecture_minimisee import refuser_sans_detail
from ..models import (
    Account,
    Asset,
    AssetStatus,
    Assignment,
    AssignmentAsset,
    Entite,
    MOTIFS_NON_RESTITUTION,
    Signature,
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
from ..signing import seal_pdf
from ..filestore import meta_for, store_document
from ..notes_materiel import AssetLu, actifs_lus

router = APIRouter(
    prefix="/lifecycle", tags=["lifecycle"],
    dependencies=[Depends(writer_guard("rh", "informatique"))],
)


class DepartRequest(BaseModel):
    date_sortie: date


class RestitutionRequest(BaseModel):
    """Le signataire n'est PAS fourni par le client : il est deduit de la fiche du salarie."""
    user_id: int
    asset_ids: list[int] | None = None  # None = tout le materiel detenu
    consent: bool = False
    signature_image: str | None = Field(default=None, max_length=MAX_B64_CHARS)
    strokes: int | None = Field(default=None, ge=0, le=1000)
    duration_ms: int | None = Field(default=None, ge=0, le=600000)


class NonRestitueRequest(BaseModel):
    user_id: int
    asset_ids: list[int] = Field(min_length=1, max_length=50)
    motif: str

    @field_validator("motif")
    @classmethod
    def _valider_motif(cls, v: str) -> str:
        if v not in MOTIFS_NON_RESTITUTION:
            raise ValueError(f"Motif invalide : doit être parmi {', '.join(MOTIFS_NON_RESTITUTION)}")
        return v


@router.get("/holdings/{user_id}", response_model=list[AssetLu], response_model_exclude_unset=True)
def holdings(user_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
             account: Account = Depends(get_current_account)):
    visible_user(session, scope, user_id)
    return actifs_lus([a for a, _ in detenus(session, user_id)], account)


@router.post("/depart/{user_id}")
def declarer_depart(user_id: int, data: DepartRequest, session: Session = Depends(get_session),
                    account: Account = Depends(get_current_account), scope: Scope = Depends(scope_dep)):
    # Verrou sur le salarie : une cloture de depart simultanee est vue avant de le repasser en depart.
    user = visible_user_verrouille(session, scope, user_id)
    try:
        resultat = declarer(session, user, data.date_sortie, account.role)
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    if resultat == MODIFIE:
        audit_en_file(session, account.username, "depart_declare", target=f"user:{user.id}")
    session.commit()
    held = [a for a, _ in detenus(session, user_id)]
    return {
        "user_id": user_id,
        "statut": user.statut,
        "date_sortie": str(user.date_sortie),
        "materiel_a_recuperer": [
            {"id": a.id, "identifiant_interne": a.identifiant_interne,
             "type": a.type, "marque": a.marque, "modele": a.modele}
            for a in held
        ],
    }


@router.get("/comptes-a-desactiver", dependencies=[Depends(require_roles("informatique"))])
def lister_comptes_a_desactiver(session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Comptes a role encore actifs d'un salarie en depart ou sorti (informatique seule)."""
    return comptes_a_desactiver(session, scope)


@router.get("/recap/{user_id}")
def recap(user_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
          account: Account = Depends(get_current_account)):
    """Recapitulatif affiche sur la tablette avant la signature de la restitution. Role lecture : 404 comme un salarie
    inexistant (il ne signe pas, et le recapitulatif porte le service du salarie)."""
    refuser_sans_detail(account.role, "Utilisateur introuvable")
    user = visible_user(session, scope, user_id)
    entite = session.get(Entite, user.entite_id) if user.entite_id else None
    return {
        "signature_obligatoire": HANDWRITTEN_REQUIRED,
        "salarie": {"prenom": user.prenom, "nom": user.nom, "matricule": user.matricule,
                    "service": user.service, "entite": entite.nom if entite else None,
                    "statut": user.statut.value if hasattr(user.statut, "value") else user.statut},
        "materiel": [
            {"id": a.id, "type": a.type, "marque": a.marque, "modele": a.modele,
             "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne}
            for a, _ in detenus(session, user_id)
        ],
    }


@router.post("/restituer", response_model=Signature, status_code=201)
def restituer(
    data: RestitutionRequest,
    request: Request,
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    # Verrou sur le salarie : deux restitutions simultanees se suivent, la seconde ne voit plus que le materiel restant.
    user = visible_user_verrouille(session, scope, data.user_id)

    held = detenus(session, data.user_id)
    if data.asset_ids is not None:
        held = [(a, aid) for a, aid in held if a.id in data.asset_ids]
    if not held:
        raise HTTPException(400, "Aucun matériel à restituer pour ce salarié")
    try:
        signature_png, image_meta, methode = prepare_signature(data.consent, data.signature_image)
    except SignatureImageError as exc:
        raise _erreur_signature(exc) from exc
    signataire = f"{user.prenom} {user.nom}".strip()  # deduit de la fiche, jamais saisi librement

    entite = session.get(Entite, user.entite_id) if user.entite_id else None
    assets = [a for a, _ in held]
    assignment_ids = {aid for _, aid in held}

    now = datetime.utcnow()
    template = load_template(session)
    pdf = build_receipt(
        user={"nom": user.nom, "prenom": user.prenom, "matricule": user.matricule},
        entite_nom=entite.nom if entite else None,
        assets=[{"type": a.type, "marque": a.marque, "modele": a.modele,
                 "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne}
                for a in assets],
        title="Accusé de restitution de matériel",
        kind="restitution",
        signature_png=signature_png,
        signataire=signataire,
        temoin=account.username,
        signed_at=now,
        template=template,
    )
    sealed = seal_pdf(pdf, reason="Restitution de matériel", name=signataire)
    empreinte = hashlib.sha256(sealed).hexdigest()

    # Rangement par annee (AAAA/...) sur le stockage actif (volume, partage SMB ou WebDAV).
    reference = store_document(nom_document(session, user, now), sealed,
                               meta_for("Restitution", heure_locale(now).year, None, entite, user, now))

    # Marque les actifs rendus, avec leur date de retour (par actif : l'affectation ne se cloture que si tout est rendu).
    for asset, aid in held:
        asset.statut = AssetStatus.rendu
        asset.maj_le = now
        session.add(asset)
        link = session.get(AssignmentAsset, (aid, asset.id))
        if link is not None:
            link.date_retour = now
            session.add(link)

    # Cloture les affectations entierement restituees (ordre deterministe des identifiants).
    for aid in sorted(assignment_ids):
        links = session.exec(
            select(AssignmentAsset).where(AssignmentAsset.assignment_id == aid)
        ).all()
        if all(ligne_soldee(l, session.get(Asset, l.asset_id)) for l in links):
            assignment = session.get(Assignment, aid)
            assignment.date_restitution = now
            assignment.statut = "restitue"
            session.add(assignment)

    signature = Signature(
        assignment_id=sorted(assignment_ids)[0],
        signataire=signataire,
        methode=methode,
        horodatage=now,
        empreinte_doc=empreinte,
        # Faisceau de preuves : l'image n'est PAS stockee en base (elle reste dans le PDF scelle).
        audit_json={"type": "restitution", "assignments": sorted(assignment_ids),
                    "assets": [a.id for a in assets], "temoin": account.username,
                    "ip": client_ip(request), "user_agent": (request.headers.get("user-agent") or "")[:200],
                    "image": image_meta, "traits": data.strokes, "duree_ms": data.duration_ms},
        ged_reference=reference,
    )
    session.add(signature)

    session.flush()
    cloturer_si_vide(session, user)

    # Evenements sortants : une remise concernee par restitution, depose apres commit seulement
    # (la cloture automatique d'un depart, elle, est declaree par depart_service.cloturer_si_vide).
    for ancienne_id in sorted(assignment_ids):
        webhooks.declarer(session, "restitution.signee", ancienne_id)

    session.commit()
    session.refresh(signature)
    return signature


@router.post("/non-restitue", dependencies=[Depends(require_roles("informatique"))])
def constat_non_restitue(
    data: NonRestitueRequest,
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    """Constat d'impossibilite de restitution d'actifs (reserve a l'informatique seule ; regles communes avec l'API /v1 :
    remise_service)."""
    user = visible_user_verrouille(session, scope, data.user_id)
    try:
        constat = constater_non_restitution(session, scope, user, data.asset_ids, data.motif, profil=account.role)
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    audit_en_file(session, account.username, "constat_non_restitution", target=f"user:{user.id}",
                  detail=f"{len(constat['actifs'])} actif(s), motif:{data.motif}")
    session.commit()
    return {
        "user_id": user.id,
        "statut_salarie": constat["statut"],
        "actifs_constates": constat["actifs"],
        "non_restitue_le": constat["le"].isoformat(),
    }


@router.post("/depart/{user_id}/cloturer")
def cloturer_depart(
    user_id: int,
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    """Cloture d'un depart sans materiel (ou dont tout le materiel a ete traite). RH ou informatique."""
    user = visible_user_verrouille(session, scope, user_id)
    try:
        cloturer(session, user, account.role)
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    audit_en_file(session, account.username, "depart_cloture", target=f"user:{user.id}", detail="sans materiel")
    session.commit()

    statut_str = user.statut.value if hasattr(user.statut, "value") else str(user.statut)

    return {
        "user_id": user.id,
        "statut": statut_str,
    }


def _erreur_signature(exc: SignatureImageError) -> HTTPException:
    """Refus 400 d'une signature : chaque message possible de signature_image.py est relaye par un texte litteral.

    L'analyse statique des codes d'erreur (issue #539, lot L25d3) prouve ainsi que chaque refus a un code stable.
    Un message absent de cette liste serait remplace par le message neutre : le test
    tests/test_codes_erreurs_l25d3.py compare cette liste aux messages leves par signature_image.py et echoue
    si l'un manque.
    """
    message = str(exc)
    if message == "Format attendu : PNG":
        return HTTPException(400, "Format attendu : PNG")
    if message == "Signature manquante":
        return HTTPException(400, "Signature manquante")
    if message == "Image de signature trop volumineuse":
        return HTTPException(400, "Image de signature trop volumineuse")
    if message == "Image de signature illisible":
        return HTTPException(400, "Image de signature illisible")
    if message == "Dimensions de la signature trop grandes":
        return HTTPException(400, "Dimensions de la signature trop grandes")
    if message == "Dimensions de la signature trop petites":
        return HTTPException(400, "Dimensions de la signature trop petites")
    if message == "Signature vide ou trop courte":
        return HTTPException(400, "Signature vide ou trop courte")
    if message == "L'acceptation du document est requise":
        return HTTPException(400, "L'acceptation du document est requise")
    if message == "La signature manuscrite est obligatoire":
        return HTTPException(400, "La signature manuscrite est obligatoire")
    return HTTPException(400, "Image de signature illisible")
