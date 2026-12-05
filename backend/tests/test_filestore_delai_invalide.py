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
"""KIKAN_STORAGE_TIMEOUT_SEC invalide : repli sur 15 s, jamais d'echec au demarrage."""
import logging

import pytest

from app import filestore


@pytest.mark.parametrize("brut", ["abc", "1.5", "", "   ", "0", "-3", "100000", "1e3"])
def test_delai_invalide_ou_hors_bornes_replie_sur_le_defaut(monkeypatch, caplog, brut):
    monkeypatch.setenv("KIKAN_STORAGE_TIMEOUT_SEC", brut)
    with caplog.at_level(logging.WARNING, logger="kikan.filestore"):
        assert filestore._delai_stockage() == 15
    if brut.strip():
        assert "KIKAN_STORAGE_TIMEOUT_SEC" in caplog.text
        # la valeur fautive n'est pas recopiee dans le journal (pas d'autre configuration)
        assert len(brut) < 3 or brut not in caplog.text


@pytest.mark.parametrize("brut,attendu", [("1", 1), ("30", 30), (" 45 ", 45), ("3600", 3600)])
def test_delai_valide_est_conserve(monkeypatch, brut, attendu):
    monkeypatch.setenv("KIKAN_STORAGE_TIMEOUT_SEC", brut)
    assert filestore._delai_stockage() == attendu


def test_delai_absent_vaut_15(monkeypatch):
    monkeypatch.delenv("KIKAN_STORAGE_TIMEOUT_SEC", raising=False)
    assert filestore._delai_stockage() == 15


def test_import_ne_leve_pas_avec_une_valeur_invalide():
    """Processus separe : recharger le module ici changerait l'identite de StorageError."""
    import os
    import subprocess
    import sys
    env = dict(os.environ, KIKAN_STORAGE_TIMEOUT_SEC="abc")
    res = subprocess.run([sys.executable, "-c", "from app import filestore; print(filestore.TIMEOUT)"],
                         env=env, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-300:]
    assert res.stdout.strip() == "15"
