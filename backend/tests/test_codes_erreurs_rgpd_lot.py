# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Codes d'erreur 503 des lots de purge (suppression et restauration) quand le journal bloque en cours de lot."""
import pytest

from app.codes_erreurs import code_pour_message


@pytest.mark.parametrize("nombre", [1, 2, 42])
def test_codes_journal_occupe_lot_suppression_et_restauration(nombre):
    msg_sup = f"Journal d'audit occup\u00e9 : {nombre} document(s) d\u00e9j\u00e0 supprim\u00e9(s), relancez pour la suite"
    msg_rest = f"Journal d'audit occup\u00e9 : {nombre} document(s) d\u00e9j\u00e0 restaur\u00e9(s), relancez pour la suite"
    assert code_pour_message(msg_sup) == "journal_occupe_lot_supprimes"
    assert code_pour_message(msg_rest) == "journal_occupe_lot_restaures"
    assert code_pour_message(msg_sup) != "journal_occupe"
    assert code_pour_message(msg_rest) != "journal_occupe"
