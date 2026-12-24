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
from sqlalchemy import case, or_
from sqlmodel import Session, col, select

from .. import audit_attente, audit_chaine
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

# Recus des demandes d'assistant (lot E3) : les lignes ecrites au nom d'un jeton d'API (`api:<nom>`) et la suite d'une
# demande preparee (cycle `confirmation_*`, y compris la ligne systeme d'expiration). Aucune donnee nouvelle : c'est un
# filtre de lecture sur le journal existant, pour le panneau « Recus » de l'ecran Journal d'audit.
ACTEUR_ASSISTANT = "api:"
ACTIONS_CONFIRMATION = "confirmation!_%"


def _est_demande_assistant():
    return or_(
        col(AuditLog.actor).like(f"{ACTEUR_ASSISTANT}%"),
        col(AuditLog.action).like(ACTIONS_CONFIRMATION, escape="!"),
    )


def _acteur_masque_sql():
    """Cle SQL d'acteur pour /v1 : regroupe tous les dem-* sous 'demandeur' pour ne pas reveler d'ordre relatif."""
    return case(
        (col(AuditLog.actor).ilike(f"{PREFIXE_PSEUDONYME_DEMANDEUR}%"), PSEUDONYME_DEMANDEUR_MASQUE),
        else_=col(AuditLog.actor),
    )


def lire_journal(session: Session, *, actor: str | None, action: str | None, confirme_par: str | None, confirmees: bool,
                 limit: int, offset: int, tri: str, sens: str,
                 masquer_demandeurs: bool = False, assistant: bool = False) -> tuple[int, list[AuditLog]]:
    """Entrees filtrees et paginees du journal, et leur nombre total : ecran Journal et /v1.
    `assistant` restreint aux recus des demandes d'assistant (voir `_est_demande_assistant`)."""
    conditions = []
    if assistant:
        conditions.append(_est_demande_assistant())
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


def lire_journal_apres(session: Session, *, apres_seq: int, action: str | None, confirmees: bool,
                       limit: int) -> tuple[int, list[AuditLog], bool]:
    """Lecture incrementale pour la collecte par un SIEM : entrees de rang de chaine > `apres_seq`, par rang croissant.

    Rend le nombre d'entrees restantes, au plus `limit` entrees et `a_suite` (vrai s'il en reste apres la page). Les lignes
    d'avant la chaine (sans rang) ne sont pas servies. Sans filtre `action`, la premiere entree rendue doit avoir le rang
    `apres_seq + 1` : un rang superieur signale un trou (purge RGPD du journal ou perte), que le collecteur doit signaler.
    La continuite a l'ecriture (verrou de rang 8 tenu jusqu'au commit) empeche les doublons, pas les trous de purge."""
    conditions = [col(AuditLog.chaine_seq) > apres_seq]
    if action:
        conditions.append(col(AuditLog.action).like(f"{echapper_like(action)}%", escape="!"))
    if confirmees:
        conditions.append(col(AuditLog.confirme_par).is_not(None))
    total = count(session, AuditLog, *conditions)
    stmt = select(AuditLog).where(*conditions).order_by(col(AuditLog.chaine_seq).asc()).limit(limit + 1)
    lignes = session.exec(stmt).all()
    return total, lignes[:limit], len(lignes) > limit


@router.get("", response_model=list[AuditLog])
def list_audit(
    response: Response,
    session: Session = Depends(get_session),
    actor: str | None = None,
    action: str | None = Query(default=None, description="filtre sur le debut de l'action"),
    confirme_par: str | None = Query(default=None, description="compte qui a valide une ecriture proposee par un assistant"),
    confirmees: bool = Query(default=False, description="seulement les lignes confirmees par une personne (lot 0c)"),
    assistant: bool = Query(default=False, description="seulement les recus des demandes d'assistant et leur suite"),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0, le=2_147_483_647, description="nombre de lignes a sauter (pagination)"),
    tri: Tri = Query(default="id", description="colonne de tri"),
    sens: Literal["asc", "desc"] = Query(default="desc", description="sens du tri"),
):
    """Entrees du journal, les plus recentes d'abord par defaut. `X-Total-Count` donne le nombre total d'entrees
    qui verifient les filtres (toutes pages confondues), pour paginer avec `limit` et `offset`.
    `assistant=true` ne garde que les recus des demandes d'assistant (lignes `api:<nom>` et cycle `confirmation_*`),
    pour le panneau « Recus » : meme journal, meme chaine, aucune donnee supplementaire."""
    total, lignes = lire_journal(session, actor=actor, action=action, confirme_par=confirme_par, confirmees=confirmees,
                                 limit=limit, offset=offset, tri=tri, sens=sens, assistant=assistant)
    response.headers["X-Total-Count"] = str(total)
    return lignes


@router.get("/integrite", response_model=IntegriteAuditOut)
def integrite_audit(session: Session = Depends(get_session)):
    """Controle la chaine HMAC-SHA-256 du journal d'audit et des ancres de purge, et compte les entrees en attente ou perdues
    (aucune donnee personnelle)."""
    return audit_chaine.verifier_chaine(session) | {"attente": audit_attente.etat(session)}
