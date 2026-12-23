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

"""Lignes d'audit signees et chainees pour les tests de l'export SIEM, qui n'envoie aucune ligne non prouvee."""
from datetime import datetime

from sqlmodel import select

from app import audit_chaine, siem
from app.models import AuditLog, Setting

TS = datetime(2026, 12, 2, 10, 0, 0)


def ligne_signee(seq, precedent, *, action, actor="admin", ts=TS, **champs):
    contenu = {"target": None, "status": 200, "ip": None, "detail": None, "confirme_par": None} | champs
    empreinte = audit_chaine.calculer_empreinte(
        chaine_seq=seq, chaine_precedent=precedent, ts=ts, actor=actor, action=action, **contenu)
    return AuditLog(ts=ts, actor=actor, action=action, chaine_seq=seq, chaine_precedent=precedent, chaine_empreinte=empreinte, **contenu)


def poser_position_zero(session):
    """Export initialise avant la premiere ligne du journal."""
    position = audit_chaine.PointExport(0, 0, audit_chaine.GENESIS_HASH)
    session.merge(Setting(key=siem.CLE_POINT, value=audit_chaine.encoder_point_export(position)))
    session.commit()


def ajouter_a_la_suite(session, seq, **champs):
    precedent = session.exec(select(AuditLog.chaine_empreinte).where(AuditLog.chaine_seq == seq - 1)).first()
    session.add(ligne_signee(seq, precedent or audit_chaine.GENESIS_HASH, **champs))
    session.commit()
