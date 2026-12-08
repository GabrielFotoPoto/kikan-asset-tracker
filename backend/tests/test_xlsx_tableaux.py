# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Tests d'accessibilite des exports Excel (objet tableau, titre et langue, RGAA 13.3 / S17)."""
import io
import re
from datetime import date, datetime

import openpyxl
import pytest

from app import xlsx_io

DISPLAY_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _load(raw: bytes) -> openpyxl.Workbook:
    return openpyxl.load_workbook(io.BytesIO(raw))


def test_build_table_objet_tableau_proprietes_et_types():
    headers = ["Matricule", "Formule", "Date", "Montant"]
    rows = [
        ["DEMO-001", "=1+1", "2026-12-08", 1234.5],
        ["DEMO-002", "+cmd|calc", "2026-12-09", 0],
    ]
    raw = xlsx_io.build_table("Detentions", headers, rows, date_columns={2}, amount_columns={3})
    wb = _load(raw)
    ws = wb["Detentions"]

    # (a) Objet tableau couvrant A1:D3 avec colonnes et filtre integre
    assert len(ws.tables) == 1
    table = next(iter(ws.tables.values()))
    assert table.ref == "A1:D3"
    assert [col.name for col in table.tableColumns] == headers
    assert table.autoFilter is not None
    assert table.autoFilter.ref == "A1:D3"
    assert table.tableStyleInfo is not None

    # (b) Pas de double filtre automatique au niveau de la feuille ; volets figes conserves
    assert ws.auto_filter.ref is None
    assert ws.freeze_panes == "A2"

    # (c) Titre, langue et createur du classeur
    assert wb.properties.title == "Detentions"
    assert wb.properties.language == "fr-FR"
    assert wb.properties.creator == "Kikan"

    # (d) Neutralisation des formules preservee
    cell_formule = ws["B2"]
    assert cell_formule.value == "=1+1"
    assert cell_formule.data_type == "s"
    assert cell_formule.number_format == "@"

    # (e) Dates et montants types et formates
    cell_date = ws["C2"]
    assert isinstance(cell_date.value, (date, datetime))
    assert (cell_date.value.year, cell_date.value.month, cell_date.value.day) == (2026, 12, 8)
    assert cell_date.number_format == "yyyy-mm-dd"

    cell_montant = ws["D2"]
    assert cell_montant.value == 1234.5
    assert cell_montant.number_format == "#,##0.00"


def test_build_table_sans_ligne_garde_comportement_actuel():
    raw = xlsx_io.build_table("Detentions", ["Matricule", "Libelle"], [])
    wb = _load(raw)
    ws = wb["Detentions"]

    assert len(ws.tables) == 0
    assert ws.auto_filter.ref is None
    assert ws.freeze_panes == "A2"
    assert wb.properties.title == "Detentions"
    assert wb.properties.language == "fr-FR"


@pytest.mark.parametrize(
    "headers",
    [
        ["Matricule", ""],
        ["Matricule", "   "],
        ["Matricule", "Matricule"],
        ["Matricule", "matricule"],
    ],
)
def test_build_table_entetes_invalides_repli_sans_tableau(headers):
    raw = xlsx_io.build_table("Detentions", headers, [["DEMO-001", "DEMO-002"]])
    wb = _load(raw)
    ws = wb["Detentions"]

    assert len(ws.tables) == 0
    assert ws.auto_filter.ref == "A1:B2"
    assert ws.freeze_panes == "A2"
    assert wb.properties.title == "Detentions"
    assert wb.properties.language == "fr-FR"


def test_build_table_display_name_espaces_accents_et_repli():
    raw = xlsx_io.build_table("Statistiques tickets", ["Rubrique", "Valeur"], [["DEMO-1", "1"]])
    ws = _load(raw)["Statistiques tickets"]
    assert len(ws.tables) == 1
    assert next(iter(ws.tables.values())).displayName == "Statistiques_tickets"

    titre_accent = "Pr" + chr(0xE9) + "visions acc" + chr(0xE8) + "s"
    raw_acc = xlsx_io.build_table(titre_accent, ["Rubrique", "Valeur"], [["DEMO-1", "1"]])
    wb_acc = _load(raw_acc)
    ws_acc = wb_acc[titre_accent]
    table_acc = next(iter(ws_acc.tables.values()))
    assert table_acc.displayName == "Previsions_acces"
    assert DISPLAY_NAME_RE.fullmatch(table_acc.displayName)
    assert wb_acc.properties.title == ws_acc.title

    for titre_piege in ("2026 bilan", "---", "A1"):
        raw_p = xlsx_io.build_table(titre_piege, ["Rubrique", "Valeur"], [["DEMO-1", "1"]])
        wb_p = _load(raw_p)
        ws_p = wb_p.active
        table_p = next(iter(ws_p.tables.values()))
        assert DISPLAY_NAME_RE.fullmatch(table_p.displayName)
        assert not re.fullmatch(r"[A-Za-z]{1,3}\d+", table_p.displayName)


def test_build_table_titre_long_tronque_coherent():
    titre_long = "Statistiques detaillees des detentions 2026"
    raw = xlsx_io.build_table(titre_long, ["Rubrique", "Valeur"], [["DEMO-1", "1"]])
    wb = _load(raw)
    ws = wb.active

    assert len(ws.title) == 31
    assert wb.properties.title == ws.title
    assert wb.properties.language == "fr-FR"
    assert len(ws.tables) == 1
