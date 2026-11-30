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

"""Le rapport mensuel (reminders.py) appelle des fonctions des routeurs : un renommage ne doit pas le casser en silence."""
import ast
from pathlib import Path

from app import reminders
from app.routers import reports


def test_reminders_n_appelle_que_des_fonctions_existantes_du_rapport_de_detention():
    arbre = ast.parse(Path(reminders.__file__).read_text(encoding="utf-8"))
    appels = {noeud.attr for noeud in ast.walk(arbre)
              if isinstance(noeud, ast.Attribute) and isinstance(noeud.value, ast.Name) and noeud.value.id == "reports"}
    assert appels, "le rapport mensuel n'utilise plus le rapport de detention : adapter ce test"
    assert {nom for nom in appels if not hasattr(reports, nom)} == set()
