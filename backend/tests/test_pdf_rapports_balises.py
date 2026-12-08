# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Codex, OpenAI).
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

import io
import os
import secrets
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from pypdf import PdfReader

from app import revue_acces
from app.routers import previsions, reports, stats
from test_pdf_balise import _noeuds

JOUR = "2026-01-01"


def _detentions(nombre):
    return reports._pdf([{"id": f"DEMO-{i}"} for i in range(nombre)], JOUR,
                        template={"pied": "DEMO-pied"}, columns=[("id", "Identifiant")])


def _previsions(nombre):
    total = {"nombre": nombre, "montant": 0, "sans_estimation": nombre}
    return previsions._pdf({
        "filtres": {"entite": None}, "periode": {"du": JOUR, "au": JOUR}, "total": total,
        "par_mois": [dict(total, mois="2026-01")] if nombre else [], "par_annee": [],
        "par_type": [], "par_entite": [], "en_retard": {"nombre": 0}, "items": [],
    }, JOUR)


@pytest.mark.parametrize("rapport", ["detentions", "previsions", "statistiques", "revue"])
def test_structure_rapport(rapport, monkeypatch):
    if rapport == "detentions":
        pdf = _detentions(1)
    elif rapport == "previsions":
        pdf = _previsions(1)
    elif rapport == "statistiques":
        pdf = stats._pdf({
            "filtres": {"du": None, "au": None, "entite": None}, "actifs_total": 1,
            "taux_equipement": {"salaries_actifs": 1, "equipes": 1, "pourcentage": 100},
            "age_moyen_annees": None, "besoins_a_traiter": 0, "actifs_par_statut": {},
            "top_modeles": [], "par_entite": [], "par_service": [],
            "renouvellements": {"du": JOUR, "au": JOUR, "count": 0, "items": []},
        }, JOUR)
    else:
        monkeypatch.setattr(revue_acces, "load_template", lambda session: {})
        revue = SimpleNamespace(id=1, titre="DEMO-revue", perimetre={}, cree_par="DEMO-admin",
                                cree_le=datetime.fromisoformat(JOUR))
        ligne = SimpleNamespace(matricule="DEMO-1", application="DEMO-app", entite_id=1,
                                anomalie=None, decision="maintenu", decide_par=None,
                                decide_le=None, commentaire=None)
        pdf = revue_acces._rapport_pdf(None, revue, [ligne], {})
    lecteur = PdfReader(io.BytesIO(pdf))
    catalogue = lecteur.trailer["/Root"]
    assert "/StructTreeRoot" in catalogue
    assert catalogue["/MarkInfo"]["/Marked"].value
    assert catalogue["/Lang"] == "fr-FR"
    assert catalogue["/ViewerPreferences"]["/DisplayDocTitle"].value
    assert lecteur.metadata.title
    noeuds = _noeuds(pdf)
    assert {"H1", "Table", "TR", "TH", "TD"} <= {role for role, _ in noeuds}
    assert all(n["/A"]["/Scope"] == "/Column" for role, n in noeuds if role == "TH")


def test_tableau_coupe_garde_un_seul_entete():
    pdf = _detentions(120)
    assert len(PdfReader(io.BytesIO(pdf)).pages) > 1
    roles = [role for role, _ in _noeuds(pdf)]
    assert roles.count("Table") == roles.count("TH") == 1
    assert roles.count("TD") == 120


def test_previsions_vides():
    pdf = _previsions(0)
    assert "Aucune donn\xe9e." in PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert "Table" not in [role for role, _ in _noeuds(pdf)]
