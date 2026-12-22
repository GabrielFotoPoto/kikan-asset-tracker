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

"""Fixtures communes aux tests unitaires du backend."""
import pytest
from sqlmodel import Session

import garde_reseau

garde_reseau.installer()


def pytest_terminal_summary(terminalreporter):
    if garde_reseau.REFUS:
        terminalreporter.section("connexions externes refusees par la garde reseau")
        for test, hote in dict.fromkeys(garde_reseau.REFUS):
            terminalreporter.line(f"{hote} : {test}")


@pytest.fixture
def origine_implicite(monkeypatch):
    """La premiere ecriture porte l'origine signee, comme dans les bases activees avant `activer_chaine`."""
    from app import audit_chaine
    ecrire = audit_chaine.ecrire_entree

    def ecrire_avec_origine(session, *args, **kwargs):
        sans_chaine = isinstance(session, Session) and audit_chaine._tete_chaine(session)[1] == audit_chaine.ORIGINE_ABSENTE
        return ecrire(session, *args, activation=sans_chaine, **kwargs)

    monkeypatch.setattr(audit_chaine, "ecrire_entree", ecrire_avec_origine)
