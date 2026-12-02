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

"""Consultation du journal d'audit (lecture seule, role informatique)."""
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import case
from sqlmodel import Session, col, select

from .. import audit_chaine
from ..accents import echapper_like
from ..audit_revues_api import IntegriteAuditOut
from ..audit_revues_regles import PREFIXE_PSEUDONYME_DEMANDEUR, PSEUDONYME_DEMANDEUR_MASQUE
from ..auth import require_roles
from ..db import get_session
from ..models import AuditLog
from ..rules import count

router = APIRouter(
    prefix="/audit", tags=["audit"],
    dependencies=[Depends(require_roles("informatique"))],
)

# Colonnes triables : liste blanche (le nom vient de l'appelant, il ne doit jamais atteindre la requete tel quel).
TRIS = {
    "id": col(AuditLog.id), "ts": col(AuditLog.ts), "actor": col(AuditLog.actor),
    "action": col(AuditLog.action), "status": col(AuditLog.status), "ip": col(AuditLog.ip),
}


Tri = Literal["id", "ts", "actor", "action", "status", "ip"]


def _acteur_masque_sql():
    """Cle SQL d'acteur pour /v1 : regroupe tous les dem-* sous 'demandeur' pour ne pas reveler d'ordre relatif."""
    return case(
        (col(AuditLog.actor).ilike(f"{PREFIXE_PSEUDONYME_DEMANDEUR}%"), PSEUDONYME_DEMANDEUR_MASQUE),
        else_=col(AuditLog.actor),
    )


def lire_journal(session: Session, *, actor: str | None, action: str | None, confirme_par: str | None, confirmees: bool,
                 limit: int, offset: int, tri: str, sens: str,
                 masquer_demandeurs: bool = False) -> tuple[int, list[AuditLog]]:
    """Entrees filtrees et paginees du journal, et leur nombre total : ecran Journal et /v1."""
    conditions = []
    if actor:
        if masquer_demandeurs:
            if actor.lower().startswith(PREFIXE_PSEUDONYME_DEMANDEUR):
                return 0, []
            conditions.append(_acteur_masque_sql() == actor)
        else:
            conditions.append(AuditLog.actor == actor)
    if action:
        conditions.append(col(AuditLog.action).like(f"{echapper_like(action)}%", escape="!"))
    if confirme_par:
        conditions.append(AuditLog.confirme_par == confirme_par)
    if confirmees:
        conditions.append(col(AuditLog.confirme_par).is_not(None))
    total = count(session, AuditLog, *conditions)
    colonne = _acteur_masque_sql() if (masquer_demandeurs and tri == "actor") else TRIS[tri]
    ordre = colonne.asc() if sens == "asc" else colonne.desc()
    # Valeurs vides (statut, IP) toujours en fin ; a valeur egale, l'ordre d'insertion departage dans le meme sens.
    stmt = (select(AuditLog).where(*conditions)
            .order_by(ordre.nulls_last(), col(AuditLog.id).asc() if sens == "asc" else col(AuditLog.id).desc())
            .offset(offset).limit(limit))
    return total, session.exec(stmt).all()


@router.get("", response_model=list[AuditLog])
def list_audit(
    response: Response,
    session: Session = Depends(get_session),
    actor: str | None = None,
    action: str | None = Query(default=None, description="filtre sur le debut de l'action"),
    confirme_par: str | None = Query(default=None, description="compte qui a valide une ecriture proposee par un assistant"),
    confirmees: bool = Query(default=False, description="seulement les lignes confirmees par une personne (lot 0c)"),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0, le=2_147_483_647, description="nombre de lignes a sauter (pagination)"),
    tri: Tri = Query(default="id", description="colonne de tri"),
    sens: Literal["asc", "desc"] = Query(default="desc", description="sens du tri"),
):
    """Entrees du journal, les plus recentes d'abord par defaut. `X-Total-Count` donne le nombre total d'entrees
    qui verifient les filtres (toutes pages confondues), pour paginer avec `limit` et `offset`."""
    total, lignes = lire_journal(session, actor=actor, action=action, confirme_par=confirme_par, confirmees=confirmees,
                                 limit=limit, offset=offset, tri=tri, sens=sens)
    response.headers["X-Total-Count"] = str(total)
    return lignes


@router.get("/integrite", response_model=IntegriteAuditOut)
def integrite_audit(session: Session = Depends(get_session)):
    """Controle la chaine HMAC-SHA-256 du journal d'audit et des ancres de purge (aucune donnee personnelle)."""
    return audit_chaine.verifier_chaine(session)
