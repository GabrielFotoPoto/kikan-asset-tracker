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

"""Trace obligatoire des exports a l'ecran (app/trace_export.py) : contenu, refus sans trace, journal ordinaire inchange.
Les routes, les droits et le verrou reel sont couverts par tests/exports_trace_check.py."""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import audit as journal, revue_acces, trace_export  # noqa: E402
from app.models import Account, AuditAncre, AuditLog, Role  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402

COMPTE = Account(username="zz-test-export", role=Role.rh)


@pytest.fixture
def moteur(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    monkeypatch.setattr(journal, "engine_annexe", moteur)
    return moteur


@pytest.mark.parametrize("scope, lignes, filtre, attendu", [
    (GLOBAL, 12, False, "format=csv lignes=12 filtre=non portee=globale"),
    (Scope(False, frozenset({12, 3})), 0, True, "format=csv lignes=0 filtre=oui portee=3,12"),
    (Scope(False), 0, False, "format=csv lignes=0 filtre=non portee=aucune"),
    (GLOBAL, None, False, "format=csv lignes=inconnu filtre=non portee=globale"),
])
def test_contenu_de_l_entree(moteur, scope, lignes, filtre, attendu):
    SQLModel.metadata.create_all(moteur, tables=[AuditLog.__table__, AuditAncre.__table__])
    trace_export.tracer_export(COMPTE, scope, "export_acces", format="csv", lignes=lignes, filtre=filtre)
    with Session(moteur) as session:
        [entree] = session.exec(select(AuditLog)).all()
    assert (entree.actor, entree.action, entree.target, entree.status, entree.ip) == ("zz-test-export", "export_acces", None, 200, None)
    assert entree.detail == attendu


def test_sans_trace_l_export_est_refuse_en_503(moteur):   # base sans table : l'ecriture echoue vraiment
    with pytest.raises(HTTPException) as refus:
        trace_export.tracer_export(COMPTE, GLOBAL, "export_acces", format="csv", lignes=1)
    assert refus.value.status_code == 503 and refus.value.detail == trace_export.EXPORT_NON_TRACE
    assert refus.value.headers == {"Retry-After": "5"}


def test_les_autres_entrees_ne_font_toujours_pas_echouer_l_action(moteur):
    journal.audit("zz-test-export", "essai")


@pytest.mark.parametrize("contenu", [b"", b"%PDF-1.7 illisible"])
def test_rapport_illisible_compte_inconnu(contenu):
    assert revue_acces.lignes_du_rapport(contenu) is None
