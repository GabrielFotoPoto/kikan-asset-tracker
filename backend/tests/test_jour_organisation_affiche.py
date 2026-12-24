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

"""Dates affichees au jour de l'organisation (KIKAN_TIMEZONE) : version d'une charte et dernier report d'echeance."""
import base64
import io
from datetime import date, datetime

import pytest
from fastapi import UploadFile
from reportlab.pdfgen import canvas
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import apparence_chartes_api, docname, parametrage_regles
from app.models import Account, Asset, AssetStatus, EcheanceReport, Role
from app.routers import policies, renouvellements
from app.scope import GLOBAL

# (fuseau, instant UTC, jour de l'organisation) : en avance ou en retard sur le jour UTC, et UTC lui-meme.
CAS = [
    ("Europe/Paris", datetime(2026, 12, 7, 23, 30), date(2026, 12, 8)),
    ("Pacific/Noumea", datetime(2026, 12, 7, 23, 30), date(2026, 12, 8)),
    ("Etc/UTC", datetime(2026, 12, 7, 23, 30), date(2026, 12, 7)),
    ("America/Martinique", datetime(2026, 12, 8, 2, 0), date(2026, 12, 7)),
]


@pytest.fixture(params=CAS, ids=[fuseau for fuseau, _, _ in CAS])
def cas(request, monkeypatch):
    fuseau, instant, jour = request.param
    monkeypatch.setenv("KIKAN_TIMEZONE", fuseau)

    class _Horloge(datetime):
        @classmethod
        def utcnow(cls):
            return instant

    for module in (docname, policies, apparence_chartes_api):
        monkeypatch.setattr(module, "datetime", _Horloge)
    for module in (policies, apparence_chartes_api):
        monkeypatch.setattr(module, "store_document", lambda chemin, _octets: "local:" + chemin)
    return instant, jour


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as s:
        yield s


def _pdf() -> bytes:
    tampon = io.BytesIO()
    page = canvas.Canvas(tampon)
    page.drawString(72, 780, "DEMO charte fictive")
    page.save()
    return tampon.getvalue()


def test_charte_deposee_a_l_ecran(cas, session):
    _, jour = cas
    vue = policies.upload_policy(file=UploadFile(file=io.BytesIO(_pdf()), filename="demo.pdf"), titre="DEMO charte",
                                 entite_id=None, session=session,
                                 account=Account(username="zz-it", role=Role.informatique), scope=GLOBAL)
    assert vue["date_version"] == jour


@pytest.mark.parametrize("simulation", [True, False], ids=["simulee", "deposee"])
def test_charte_deposee_par_l_api(cas, session, simulation):
    _, jour = cas
    item = {"titre": "DEMO charte", "nom_fichier": "demo.pdf", "contenu_base64": base64.b64encode(_pdf()).decode()}
    vue = apparence_chartes_api.deposer_charte(session, GLOBAL, item, profil=parametrage_regles.PROFILS_ADMIN[0],
                                               account=None, acteur="zz-api", simulation=simulation)
    assert vue["date_version"] == jour


def test_dernier_report(cas, session):
    instant, jour = cas
    materiel = Asset(identifiant_interne="ZZ-TEST-1", statut=AssetStatus.stock, echeance_renouvellement=jour)
    session.add(materiel)
    session.flush()
    session.add(EcheanceReport(asset_id=materiel.id, nouvelle=jour, par="zz-it", le=instant))
    session.commit()
    lu = renouvellements.lire_renouvellements(session, GLOBAL, 3, None)
    assert lu["items"][0]["dernier_report"]["le"] == jour.isoformat()
