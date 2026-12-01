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

"""Alerte securite a la montee du niveau : meme regle et meme libelle pour l'ecran et pour /v1 (lot 1c)."""
import os
import secrets

# app.auth refuse de se charger sans cle de session solide hors developpement : cle jetable propre a ce processus de test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app.tickets import evenement_montee_securite  # noqa: E402


@pytest.mark.parametrize("avant, apres, attendu", [
    ("aucun", "signale", "\u00c9v\u00e9nement de s\u00e9curit\u00e9 signal\u00e9"),
    ("aucun", "incident", "Incident de s\u00e9curit\u00e9 confirm\u00e9"),
    ("signale", "incident", "Incident de s\u00e9curit\u00e9 confirm\u00e9"),
    ("sans_suite", "incident", "Incident de s\u00e9curit\u00e9 confirm\u00e9"),
])
def test_montee_alerte_avec_un_libelle_lisible(avant, apres, attendu):
    assert evenement_montee_securite(avant, apres) == attendu


@pytest.mark.parametrize("avant, apres", [
    ("incident", "signale"), ("incident", "sans_suite"), ("signale", "sans_suite"), ("incident", "incident"),
    ("signale", "signale"),
])
def test_retrogradation_ou_niveau_inchange_sans_alerte(avant, apres):
    assert evenement_montee_securite(avant, apres) is None
