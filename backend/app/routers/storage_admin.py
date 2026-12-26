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

"""Supervision du stockage des PDF scelles (role informatique)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, literal, union_all
from sqlmodel import Session, func, select

from .. import attachments as att_svc, audit_attente, filestore as storage
from ..audit import audit, audit_en_file, audit_scelle
from ..auth import require_roles
from ..db import get_session
from ..depot_verrou import DEPOT_EN_COURS, depot_unique
from ..models import Account, Attachment

router = APIRouter(
    prefix="/storage", tags=["storage"],
    dependencies=[Depends(require_roles("informatique"))],
)


def _backend_et_cle(col, local_prefix: str):
    """Extrait (backend, cle) d'une colonne de reference en SQL, comme filestore.parse_reference."""
    backend_whens = [(func.substr(col, 1, len(b) + 1) == f"{b}:", literal(b)) for b in storage.BACKENDS]
    backend_whens.append((func.substr(col, 1, len(local_prefix)) == local_prefix, literal("local")))
    key_whens = [(func.substr(col, 1, len(b) + 1) == f"{b}:", func.substr(col, len(b) + 2)) for b in storage.BACKENDS]
    key_whens.append((func.substr(col, 1, len(local_prefix)) == local_prefix, func.substr(col, len(local_prefix) + 1)))
    return case(*backend_whens, else_=None), case(*key_whens, else_=None)


def _cle_valide_sql(key_expr, dialect_name: str):
    """Condition SQL equivalente a filestore.safe_key(key). PostgreSQL : "\n?$" reproduit le "$" de re.match, qui accepte
    un saut de ligne final (cle "x.pdf\n" valide en Python) ; SQLite (tests unitaires seulement) ne couvre pas ce cas."""
    if dialect_name == "postgresql":
        return (
            key_expr.is_not(None)
            & key_expr.op("~")(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*\n?$")
            & (~key_expr.op("~")(r"(^|/)\.\.?(/|$)"))
        )
    return (
        key_expr.is_not(None)
        & (key_expr != "")
        & (~key_expr.op("GLOB")("*[^A-Za-z0-9_./-]*"))
        & (func.substr(key_expr, 1, 1) != "/")
        & (func.substr(key_expr, func.length(key_expr), 1) != "/")
        & (func.instr(key_expr, "//") == 0)
        & (key_expr != ".")
        & (key_expr != "..")
        & (func.substr(key_expr, 1, 2) != "./")
        & (func.substr(key_expr, 1, 3) != "../")
        & (~key_expr.like("%/./%"))
        & (~key_expr.like("%/../%"))
        & (~key_expr.like("%/."))
        & (~key_expr.like("%/.."))
    )


def _compter_documents_scelles(session: Session, local_prefix: str, dialect_name: str) -> tuple[dict[str, int], int, int]:
    references = union_all(*(select(ref.label("ref")).where(ref.is_not(None), ref != "")
                             for ref, _, _ in storage.documents_scelles())).subquery()
    raw_backend, key_expr = _backend_et_cle(references.c.ref, local_prefix)
    backend_valide = case((raw_backend.is_not(None) & _cle_valide_sql(key_expr, dialect_name), raw_backend), else_=None)

    if storage.ACTIVE != "local" and storage.ACTIVE in storage.BACKENDS:
        pending_cond = backend_valide == "local"
        if storage.ACTIVE in storage.DOCUMENT_ONLY:
            for pfx in storage.LOCAL_ONLY_PREFIXES:
                pending_cond = pending_cond & (func.substr(key_expr, 1, len(pfx)) != pfx)
        pending_expr = case((pending_cond, 1), else_=0)
    else:
        pending_expr = literal(0)

    sub = select(backend_valide.label("backend"), pending_expr.label("pend")).subquery()
    rows = session.exec(
        select(sub.c.backend, func.count(), func.coalesce(func.sum(sub.c.pend), 0)).group_by(sub.c.backend)
    ).all()

    per_backend: dict[str, int] = {}
    pending = 0
    unreadable = 0
    for backend_name, cnt, pend in rows:
        if backend_name is None:
            unreadable += int(cnt)
        else:
            per_backend[backend_name] = int(cnt)
            pending += int(pend or 0)
    return per_backend, pending, unreadable


def _compter_pieces_jointes(session: Session, local_prefix: str, dialect_name: str, pj_active: str) -> tuple[dict[str, int], int, int, int]:
    att_ref = Attachment.storage_ref
    raw_backend, key_expr = _backend_et_cle(att_ref, local_prefix)
    valid_ref = att_ref.is_not(None) & (att_ref != "") & raw_backend.is_not(None) & _cle_valide_sql(key_expr, dialect_name)
    backend_valide = case((valid_ref, raw_backend), else_=None)

    sub = select(
        backend_valide.label("backend"),
        func.coalesce(Attachment.size_bytes, 0).label("size_bytes"),
    ).subquery()
    rows = session.exec(
        select(sub.c.backend, func.count(), func.coalesce(func.sum(sub.c.size_bytes), 0)).group_by(sub.c.backend)
    ).all()

    pj_per_backend: dict[str, int] = {}
    pj_total = 0
    volume_octets = 0
    for backend_name, cnt, vol in rows:
        pj_total += int(cnt)
        volume_octets += int(vol or 0)
        if backend_name is not None:
            pj_per_backend[backend_name] = int(cnt)
    pj_pending = pj_per_backend.get("local", 0) if pj_active != "local" else 0
    return pj_per_backend, pj_total, pj_pending, volume_octets


@router.get("/status")
def status(session: Session = Depends(get_session)):
    """Etat du stockage : backend actif et repartition des documents (sans connexion distante)."""
    local_prefix = storage.LOCAL_ROOT.rstrip("/") + "/"
    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    per_backend, pending, unreadable = _compter_documents_scelles(session, local_prefix, dialect_name)
    pj_active = storage.attachments_active_name()
    pj_per_backend, pj_total, pj_pending, volume_octets = _compter_pieces_jointes(session, local_prefix, dialect_name, pj_active)
    return {
        "active": storage.ACTIVE,
        "backends": list(storage.BACKENDS),
        "description": storage.describe_active(),
        "documents_seulement": storage.ACTIVE in storage.DOCUMENT_ONLY,
        "documents": {"par_backend": per_backend, "en_attente_de_depot": pending,
                      "references_illisibles": unreadable},
        "pieces_jointes": {
            "active": pj_active,
            "config_raw": storage.ATTACHMENTS_BACKEND_RAW,
            "description": storage.describe_attachments(),
            "par_backend": pj_per_backend,
            "total": pj_total,
            "en_attente_de_depot": pj_pending,
            "volume_octets": volume_octets,
            "plafond_octets": att_svc.plafond_global_mio(session) * 1024 * 1024,
            "espace_libre_octets": storage.archive_disk_free_bytes(),
        },
    }


@router.post("/test")
def test_connection():
    """Ecrit, relit et supprime un petit fichier de test sur le stockage actif."""
    return storage.check_active()


@router.post("/migrer")
def migrate(dry_run: bool = True, session: Session = Depends(get_session),
            admin: Account = Depends(require_roles("informatique"))):
    """Copie vers le moteur actif les documents rangés sur un autre moteur distant (simulation par defaut, aucune suppression)."""
    if dry_run:
        return storage.migrate_to_active(session)
    result = _depot_seul(lambda s: storage.migrate_to_active(s, dry_run=False), session)
    audit(admin.username, "stockage_copie", detail=f"{result['copies']} copie(s), {result['echecs']} echec(s)")
    return result


def _depot_seul(depot, session: Session) -> dict:
    """Un seul depot a la fois (ecran, demarrage, API /v1) : 409 neutre si un autre est en cours, jamais d'attente."""
    with depot_unique() as seul:
        if not seul:
            raise HTTPException(409, DEPOT_EN_COURS)
        return depot(session)


def _en_attente_pj(session: Session) -> int:
    if storage.attachments_active_name() == "local":
        return 0
    refs = session.exec(select(Attachment.storage_ref).where(Attachment.storage_ref.is_not(None))).all()
    return sum(1 for ref in refs if storage.is_attachment_pending(ref))


def _en_attente_documents(session: Session) -> int:
    if storage.ACTIVE == "local":
        return 0
    total = 0
    for ref_col, _, _ in storage.documents_scelles():
        refs = session.exec(select(ref_col).where(ref_col.is_not(None))).all()
        total += sum(1 for ref in refs if storage.is_pending(ref))
    return total + _en_attente_pj(session)


def _synchroniser_et_tracer(
    session: Session,
    acteur: str,
    action_demande: str,
    action_resultat: str,
    actif: str,
    compter,
    depot,
) -> dict:
    """Modele S5 sous depot_unique : rien a deposer = 0 trace ; sinon intention scellee et validee AVANT tout depot
    (503 si journal occupe, 0 fichier envoye), depot par document, puis resultat en file sans jamais renvoyer 503."""
    with depot_unique() as seul:
        if not seul:
            raise HTTPException(409, DEPOT_EN_COURS)
        en_attente = compter(session)
        if en_attente == 0:
            return {"active": actif, "pending": 0, "synced": 0, "failed": 0, "errors": []}
        audit_scelle(session, acteur, action_demande, detail=f"{en_attente} fichier(s) en attente")
        session.commit()
        result = depot(session)
        try:
            audit_en_file(
                session,
                acteur,
                action_resultat,
                detail=f"{result.get('synced', 0)} deplace(s), {result.get('failed', 0)} echec(s)",
            )
            session.commit()
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            audit_attente.compter_perte(exc)
        return result


@router.post("/sync")
def sync(session: Session = Depends(get_session), admin: Account = Depends(require_roles("informatique"))):
    """Depose sur le partage distant les documents restes dans le tampon local."""
    return _synchroniser_et_tracer(
        session,
        admin.username,
        "stockage_sync_demande",
        "stockage_sync",
        storage.ACTIVE,
        _en_attente_documents,
        storage.sync_pending,
    )


@router.post("/pieces-jointes/test")
def test_attachments_connection():
    """Teste ecriture, lecture et suppression sur le stockage dedie aux pieces jointes."""
    return storage.check_attachments()


@router.post("/pieces-jointes/sync")
def sync_attachments(session: Session = Depends(get_session), admin: Account = Depends(require_roles("informatique"))):
    """Depose sur le stockage PJ distant les pieces jointes restees dans le tampon local."""
    return _synchroniser_et_tracer(
        session,
        admin.username,
        "stockage_pj_sync_demande",
        "stockage_pj_sync",
        storage.attachments_active_name(),
        _en_attente_pj,
        storage.sync_pending_attachments,
    )
