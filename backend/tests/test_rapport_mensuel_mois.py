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

"""Frontiere de mois du rapport mensuel : il coupe les mois dans le fuseau de l'organisation (Europe/Paris par defaut),
comme les statistiques des tickets, et non a minuit UTC. Heures UTC naives comme le stockage."""
import os
import secrets
from datetime import datetime

# app.auth refuse de se charger sans cle de session solide hors developpement : cle jetable propre a ce processus de test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app.reminders import debut_mois_local  # noqa: E402


@pytest.mark.parametrize("maintenant, debut_attendu", [
    # 1er decembre 00h03 UTC = 01h03 a Paris : decembre a commence a Paris le 30 novembre a 23h00 UTC
    (datetime(2026, 12, 1, 0, 3), datetime(2026, 11, 30, 23, 0)),
    # 30 novembre 23h30 UTC = 1er decembre 00h30 a Paris : deja decembre pour l'organisation
    (datetime(2026, 11, 30, 23, 30), datetime(2026, 11, 30, 23, 0)),
    # 30 novembre 22h30 UTC = 23h30 a Paris : encore novembre (1er novembre 00h00 a Paris = 31 octobre 23h00 UTC)
    (datetime(2026, 11, 30, 22, 30), datetime(2026, 10, 31, 23, 0)),
    # heure d'ete : 1er juillet 00h00 a Paris = 30 juin 22h00 UTC
    (datetime(2026, 7, 15, 12, 0), datetime(2026, 6, 30, 22, 0)),
    # janvier : changement d'annee
    (datetime(2026, 12, 31, 23, 30), datetime(2026, 12, 31, 23, 0)),
])
def test_debut_mois_dans_le_fuseau_de_l_organisation(monkeypatch, maintenant, debut_attendu):
    monkeypatch.delenv("KIKAN_TIMEZONE", raising=False)
    assert debut_mois_local(maintenant) == debut_attendu


def test_debut_mois_suit_le_fuseau_regle(monkeypatch):
    monkeypatch.setenv("KIKAN_TIMEZONE", "UTC")
    assert debut_mois_local(datetime(2026, 12, 1, 0, 3)) == datetime(2026, 12, 1, 0, 0)
