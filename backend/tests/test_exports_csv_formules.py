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

"""Exports CSV du serveur : une formule precedee d'espaces, d'une tabulation, d'un saut de ligne ou de U+FEFF est
neutralisee dans les quatre exports, et les valeurs ordinaires restent inchangees. Donnees fictives."""
import csv
import io
import os
import secrets
from types import SimpleNamespace

# app.auth refuse de se charger sans cle de session : cle jetable propre a ce processus de test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app.csv_io import cellule_sure  # noqa: E402
from app.routers import previsions, reports, revues, stats  # noqa: E402

FORMULES = ["=1+1", "+1+1", "-1+1", "@x", " =1+1", "  -1+1", "\t=1+1", "\n=1+1", "\r\n=1+1", "\r=1+1",
            "\ufeff=1+1", " \ufeff @x", "\u00a0=1+1", "\tDEMO", "\rDEMO", "\nDEMO"]
ORDINAIRES = ["", "DEMO", " DEMO", "\ufeffDEMO", "O'Brien", "'=deja", "A=B", "12", "3,5", "ZZ-TEST-01", "Dupont - Martin"]
# Deja prefixees avant ce correctif (premier caractere) : le resultat ne change pas.
NUMERIQUES = [(-5, "'-5"), ("-12,50", "'-12,50"), ("+33 1 23 45 67 89", "'+33 1 23 45 67 89"), (0, "0"), (7, "7"),
              (None, "")]


def cellules(brut: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(brut.decode("utf-8-sig"), newline=""), delimiter=";"))[1:]


def export_detentions(valeur, monkeypatch):
    return cellules(reports._csv([{"nom": valeur}], [("nom", "Nom")]))[0][0]


def export_previsions(valeur, monkeypatch):
    ligne = ["2026-01", "2026-01-31", valeur, "PC", "DEMO", "DEMO", "ZZ-TEST-1", None, "type"]
    return cellules(previsions.ecrire_csv([previsions.COLONNES, previsions._ligne_csv(ligne)]))[0][2]


def export_statistiques(valeur, monkeypatch):
    monkeypatch.setattr(stats, "_sections", lambda s: [("Rubrique", [], [[valeur, 1]])])
    return cellules(stats._csv({}))[0][1]


def export_statistiques_tickets(valeur, monkeypatch):
    monkeypatch.setattr(stats, "_sections_tickets", lambda s: [("Rubrique", [[valeur, 1]])])
    return cellules(stats._csv_tickets({}))[0][1]


def export_acces(valeur, monkeypatch):
    ligne = {cle: valeur for cle, _ in revues.COLONNES}
    monkeypatch.setattr(revues, "lire_acces", lambda *a, **k: (1, [ligne]))
    monkeypatch.setattr(revues, "tracer_export", lambda *a, **k: None)   # sans base ici : la trace a ses propres tests
    reponse = revues.get_acces(format="csv", entite_id=None, application_id=None, limit=None, offset=0,
                               session=None, scope=None, account=SimpleNamespace(role="informatique"))
    return cellules(reponse.body)[0][0]


EXPORTS = [export_detentions, export_previsions, export_statistiques, export_statistiques_tickets, export_acces]


@pytest.mark.parametrize("export", EXPORTS)
@pytest.mark.parametrize("valeur", FORMULES)
def test_formule_neutralisee(export, valeur, monkeypatch):
    assert export(valeur, monkeypatch) == "'" + valeur


@pytest.mark.parametrize("export", EXPORTS)
@pytest.mark.parametrize("valeur", ORDINAIRES)
def test_valeur_ordinaire_inchangee(export, valeur, monkeypatch):
    assert export(valeur, monkeypatch) == valeur


@pytest.mark.parametrize("valeur,attendu", NUMERIQUES)
def test_nombres_et_telephones_comme_avant(valeur, attendu):
    assert cellule_sure(valeur) == attendu
