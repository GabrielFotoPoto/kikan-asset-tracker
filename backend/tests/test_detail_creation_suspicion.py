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

"""Detail de l'entree d'audit ticket_creation (voie /v1) : suspicion stockee ou suspicion annoncee non stockee. Donnees fictives. ASCII strict."""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402

from app import tickets  # noqa: E402


@pytest.mark.parametrize("stockee,annoncee,attendu", [
    ("phishing", "phishing", "canal=email nature=autre suspicion=phishing"),   # non qualifie : inchange
    ("aucune", "aucune", "canal=email nature=autre"),
    ("aucune", "phishing", "canal=email nature=autre suspicion_annoncee=phishing"),   # qualifie : non stockee, tracee
    ("aucune", "vol", "canal=email nature=autre suspicion_annoncee=vol"),
])
def test_detail_creation(stockee, annoncee, attendu):
    assert tickets.detail_creation("email", "autre", stockee, annoncee) == attendu


def test_detail_creation_sans_donnee_personnelle():
    detail = tickets.detail_creation("email", "autre", "aucune", "phishing")
    assert "@" not in detail and "suspicion=" not in detail
