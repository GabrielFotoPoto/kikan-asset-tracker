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

"""Chartes informatiques : depot par l'informatique (globale ou par entite), versions, apercu."""
from datetime import datetime
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlmodel import Session, select

from .. import charte
from ..audit import audit_en_file
from ..auth import get_current_account, writer_guard
from ..db import get_session
from ..docname import jour_local
from ..filestore import StorageError, delete_document, is_pending, read_document, refs_charte_en_base, sha256_hex, store_document
from ..models import Account, Entite, Policy
from ..scope import Scope, scope_dep

router = APIRouter(
    prefix="/policies", tags=["policies"],
    dependencies=[Depends(writer_guard("informatique"))],
)

MEDIA = {"pdf": "application/pdf", "markdown": "text/markdown", "docx":
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
EXT = {"pdf": "pdf", "markdown": "md", "docx": "docx"}


def view(session: Session, p: Policy) -> dict:
    ent = session.get(Entite, p.entite_id) if p.entite_id else None
    return {
        "id": p.id, "titre": p.titre, "version": p.version, "statut": p.statut,
        "entite_id": p.entite_id, "portee": f"Entité : {ent.nom}" if ent else "Globale (toutes les entités)",
        "format_source": p.format_source, "source_nom": p.source_nom, "nb_pages": p.nb_pages,
        "sha256": p.sha256, "depose_par": p.depose_par, "depose_le": p.depose_le,
        "date_version": p.date_version, "en_attente_depot": is_pending(p.fichier_ref),
    }


def _get(session: Session, policy_id: int, scope: Scope) -> Policy:
    p = session.get(Policy, policy_id)
    if not p or not p.fichier_ref or not scope.allows_policy(p.entite_id):
        raise HTTPException(404, "Charte introuvable")
    return p


def _saturation() -> HTTPException:
    """503 neutre quand PDFium est occupe (verrou ou places d'extraction) : on ne fait jamais attendre sans fin."""
    return HTTPException(503, charte.MESSAGE_SATURATION, headers={"Retry-After": charte.RETRY_AFTER_S})


def read_pdf(p: Policy) -> bytes:
    """PDF normalise de la charte, avec controle d'integrite (empreinte enregistree au depot)."""
    try:
        data = read_document(p.fichier_ref)
    except StorageError as exc:
        raise HTTPException(503, f"Charte inaccessible sur le stockage : {exc}") from exc
    if sha256_hex(data) != p.sha256:
        raise HTTPException(500, "Intégrité de la charte compromise (empreinte différente)")
    return data


@router.get("")
def list_policies(session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    rows = [p for p in session.exec(select(Policy).where(Policy.fichier_ref.is_not(None))).all() if scope.allows_policy(p.entite_id)]
    rows.sort(key=lambda p: (p.statut != "active", p.entite_id is not None, -(p.id or 0)))
    return [view(session, p) for p in rows]


@router.get("/applicable")
def applicable(entite_id: int | None = None, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Charte qui serait jointe a une remise pour cette entite (entite, puis parents, puis globale)."""
    if entite_id is not None and not scope.allows(entite_id):
        return None  # entite hors perimetre : rien n'est revele
    p = charte.resolve_policy(session, entite_id)
    return view(session, p) if p else None


_RE_CHARTE_TROP_VOLUMINEUSE = re.compile(r"^Fichier trop volumineux \(maximum (\d+) Mo\)\.$")
_RE_PDF_TROP_DE_PAGES = re.compile(r"^Le PDF compte trop de pages \(maximum (\d+)\)\.$")
_CHARTE_FORMAT_NON_PRIS_EN_CHARGE = (
    "Format non pris en charge : déposez un PDF, un document Word (.docx) ou un fichier Markdown (.md)."
)


def _erreur_charte(exc: charte.CharteError) -> HTTPException:
    """Convertit une CharteError connue en HTTPException 400 tracable par l'AST (ferme par defaut)."""
    detail = str(exc)
    if detail == _CHARTE_FORMAT_NON_PRIS_EN_CHARGE:
        return HTTPException(400, _CHARTE_FORMAT_NON_PRIS_EN_CHARGE)
    if detail == "Format non reconnu : déposez un PDF, un document Word (.docx) ou un fichier Markdown (.md).":
        return HTTPException(400, "Format non reconnu : déposez un PDF, un document Word (.docx) ou un fichier Markdown (.md).")
    if detail == "Le PDF est protégé par mot de passe : déposez une version non chiffrée.":
        return HTTPException(400, "Le PDF est protégé par mot de passe : déposez une version non chiffrée.")
    if detail == "Le PDF ne contient aucune page.":
        return HTTPException(400, "Le PDF ne contient aucune page.")
    if detail == "PDF illisible ou corrompu.":
        return HTTPException(400, "PDF illisible ou corrompu.")
    if detail == "PDF incohérent (nombre de pages).":
        return HTTPException(400, "PDF incohérent (nombre de pages).")
    if detail == "Texte de la charte indisponible.":
        return HTTPException(400, "Texte de la charte indisponible.")
    if detail == "Le fichier Markdown doit être encodé en UTF-8.":
        return HTTPException(400, "Le fichier Markdown doit être encodé en UTF-8.")
    if detail == "Le fichier Markdown est trop volumineux.":
        return HTTPException(400, "Le fichier Markdown est trop volumineux.")
    if detail == "Le fichier est vide.":
        return HTTPException(400, "Le fichier est vide.")
    if detail == "Document Word refusé (archive anormalement volumineuse).":
        return HTTPException(400, "Document Word refusé (archive anormalement volumineuse).")
    if detail == "Document Word illisible ou corrompu.":
        return HTTPException(400, "Document Word illisible ou corrompu.")
    if detail == "Ce fichier n'est pas un document Word (.docx).":
        return HTTPException(400, "Ce fichier n'est pas un document Word (.docx).")
    if detail == "Les documents contenant des macros sont refusés : enregistrez-les en .docx sans macro.":
        return HTTPException(400, "Les documents contenant des macros sont refusés : enregistrez-les en .docx sans macro.")
    if detail == (
        "La conversion des documents Word est indisponible : exportez la charte en PDF depuis Word "
        "(Fichier, Enregistrer sous, PDF) ou demandez à l'administrateur de démarrer le service de conversion."
    ):
        return HTTPException(
            400,
            "La conversion des documents Word est indisponible : exportez la charte en PDF depuis Word "
            "(Fichier, Enregistrer sous, PDF) ou demandez à l'administrateur de démarrer le service de conversion.",
        )
    if detail == "Ce document Word n'a pas pu être converti : vérifiez qu'il s'ouvre dans Word, ou exportez-le en PDF.":
        return HTTPException(
            400,
            "Ce document Word n'a pas pu être converti : vérifiez qu'il s'ouvre dans Word, ou exportez-le en PDF.",
        )
    if detail == "La conversion du document Word a pris trop de temps : exportez-le en PDF.":
        return HTTPException(400, "La conversion du document Word a pris trop de temps : exportez-le en PDF.")
    if detail == "Conversion du document Word invalide.":
        return HTTPException(400, "Conversion du document Word invalide.")
    m = _RE_CHARTE_TROP_VOLUMINEUSE.match(detail)
    if m:
        return HTTPException(400, f"Fichier trop volumineux (maximum {m.group(1)} Mo).")
    m = _RE_PDF_TROP_DE_PAGES.match(detail)
    if m:
        return HTTPException(400, f"Le PDF compte trop de pages (maximum {m.group(1)}).")
    return HTTPException(400, _CHARTE_FORMAT_NON_PRIS_EN_CHARGE)


@router.post("", status_code=201)
def upload_policy(
    file: UploadFile = File(...),
    titre: str = Form("Charte informatique"),
    entite_id: int | None = Form(None),
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    titre = (titre or "").strip()[:120] or "Charte informatique"
    if entite_id is None:
        if not scope.globale:
            raise HTTPException(403, "Une portée globale est requise pour déposer une charte globale")
    elif not scope.allows(entite_id) or not session.get(Entite, entite_id):
        raise HTTPException(404, "Entité introuvable")
    raw = file.file.read(charte.MAX_BYTES + 1)
    try:
        fmt, pdf, pages = charte.normalize(file.filename or "", raw, titre)
    except charte.CharteError as exc:
        raise _erreur_charte(exc) from exc

    now = datetime.utcnow()
    # La version precedente de la meme portee est archivee dans la meme transaction.
    for old in session.exec(charte._scope(select(Policy).where(Policy.statut == "active"), entite_id)).all():
        old.statut = "archivee"
        session.add(old)
    session.flush()
    p = Policy(
        version=charte.next_version(session, entite_id), titre=titre, entite_id=entite_id,
        format_source=fmt, statut="active", sha256=sha256_hex(pdf), source_sha256=sha256_hex(raw),
        source_nom=charte.nom_fichier_propre(file.filename) or None, nb_pages=pages,
        depose_par=account.username, depose_le=now, date_version=jour_local(now),
    )
    session.add(p)
    session.flush()
    refs = []
    try:
        p.fichier_ref = store_document(f"chartes/{p.id}/charte.pdf", pdf)
        refs.append(p.fichier_ref)
        p.source_ref = store_document(f"chartes/{p.id}/origine.{EXT[fmt]}", raw)
        refs.append(p.source_ref)
        session.add(p)
        audit_en_file(session, account.username, "charte_deposee", target=f"chartes/{p.id}",
                      detail=f"version={p.version} format={fmt} pages={pages} portee={entite_id or 'globale'}")
        session.commit()
    except Exception as exc:  # noqa: BLE001  (echec de stockage : rien n'est conserve, l'ancienne charte reste active)
        session.rollback()
        if not getattr(exc, "connection_invalidated", False):
            en_base = refs_charte_en_base(session, refs)
            if en_base is not None:
                for ref in refs:
                    if ref not in en_base:
                        delete_document(ref)
        if isinstance(exc, StorageError):   # message redige par Kikan (filestore), sans detail interne
            raise HTTPException(503, f"Dépôt de la charte impossible : {exc}") from exc
        raise   # autre erreur (SQL...) : gestionnaires globaux (409 sur doublon, sinon 500 sans le texte de l'exception)
    session.refresh(p)
    # Information pour la personne qui depose, jamais bloquante ni enregistree (le texte n'est pas conserve).
    return {**view(session, p), "avertissement": charte.avertissement_depot(pdf)}


@router.get("/{policy_id}/page/{page}")
def page_image(policy_id: int, page: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    p = _get(session, policy_id, scope)
    if page < 1 or page > (p.nb_pages or 0):
        raise HTTPException(404, "Page introuvable")
    session.close()   # la connexion retourne au pool avant l'attente du verrou PDFium et le rendu
    try:
        return Response(charte.render_page_png(read_pdf(p), page - 1), media_type="image/png")
    except charte.ServiceSature as exc:
        raise _saturation() from exc


@router.get("/{policy_id}/texte")
def texte_charte(policy_id: int, response: Response, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Texte extrait du PDF normalise de la charte (aide a la lecture), en plus des images : lecture seule, rien n'est stocke.

    Memes droits et meme controle d'empreinte que page_image. Le document signe reste le PDF.
    """
    p = _get(session, policy_id, scope)
    session.close()   # la connexion retourne au pool avant la lecture du stockage et l'extraction (p reste lisible)
    pdf = read_pdf(p)
    try:
        extrait = charte.extraire_texte(pdf)
    except charte.ServiceSature as exc:
        raise _saturation() from exc
    except charte.CharteError as exc:
        raise HTTPException(500, "Texte de la charte indisponible") from exc
    response.headers["Cache-Control"] = "private, no-store"
    return {"policy_id": p.id, "sha256": p.sha256, **extrait}


@router.get("/{policy_id}/fichier")
def download_pdf(policy_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    p = _get(session, policy_id, scope)
    return Response(read_pdf(p), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="charte_{p.id}_{p.version}.pdf"'})


@router.get("/{policy_id}/source")
def download_source(policy_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    p = _get(session, policy_id, scope)
    try:
        data = read_document(p.source_ref)
    except StorageError as exc:
        raise HTTPException(503, f"Fichier inaccessible sur le stockage : {exc}") from exc
    if sha256_hex(data) != p.source_sha256:
        raise HTTPException(500, "Intégrité du fichier compromise (empreinte différente)")
    return Response(data, media_type=MEDIA.get(p.format_source, "application/octet-stream"),
                    headers={"Content-Disposition": f'attachment; filename="charte_{p.id}_{p.version}_origine.{EXT.get(p.format_source, "bin")}"'})


@router.post("/{policy_id}/archiver")
def archive_policy(policy_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                   account: Account = Depends(get_current_account)):
    """Retire la charte : la portee retombe sur la charte de l'entite parente, ou sur la charte globale."""
    # Des archivages simultanes se suivent : le second relit la charte archivee (409) au lieu de la tracer une seconde fois.
    # NO KEY UPDATE : les remises qui referencent la charte (KEY SHARE) ne sont pas bloquees.
    p = session.get(Policy, policy_id, with_for_update={"key_share": True})
    if not p or not p.fichier_ref:
        raise HTTPException(404, "Charte introuvable")
    if p.entite_id is None:
        if not scope.globale:
            raise HTTPException(403, "Une portée globale est requise pour archiver une charte globale")
    elif not scope.allows(p.entite_id):
        raise HTTPException(404, "Charte introuvable")
    if p.statut != "active":
        raise HTTPException(409, "Cette charte est déjà archivée")
    p.statut = "archivee"
    session.add(p)
    audit_en_file(session, account.username, "charte_archivee", target=f"chartes/{p.id}", detail=f"version={p.version}")
    session.commit()
    return view(session, p)
