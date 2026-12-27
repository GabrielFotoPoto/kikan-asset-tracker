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

"""Ecritures des revues et du RGPD (lot 1f, partie 3) : verrous des durees de conservation dans l'ordre de l'ecran."""
from types import SimpleNamespace

from app import postes_demandes, purge, tickets, vm_service
from app import revues_rgpd_actions as actions
from app import revues_rgpd_actions_regles as regles


class _Enregistreuse:
    def __init__(self):
        self.requetes = []

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

    def execute(self, requete, *_args):
        self.requetes.append(str(requete))

    def exec(self, requete):
        self.requetes.append(str(requete.compile(compile_kwargs={"literal_binds": True})))
        return self

    def all(self):
        return []


def test_cles_de_conservation_identiques_a_l_ecran():
    ecran = {purge.RETENTION_KEY, purge.GRACE_KEY, tickets.RETENTION_TICKETS_CLOS_KEY, tickets.RETENTION_VIOLATIONS_KEY,
             tickets.RETENTION_STATS_TICKETS_KEY, purge.AUDIT_RETENTION_KEY, purge.REPRISE_RETENTION_KEY,
             vm_service.RETENTION_KEY, postes_demandes.RETENTION_KEY, purge.HEURE_PURGE_KEY}
    assert set(regles.CLES_CONSERVATION) == ecran
    assert list(regles.CLES_CONSERVATION) == sorted(regles.CLES_CONSERVATION)
    assert regles.AUDIT_RETENTION_BORNES == (6, 120)
    assert purge.AUDIT_RETENTION_BORNES is regles.AUDIT_RETENTION_BORNES
    assert regles.AUDIT_RETENTION_MIN == purge.AUDIT_RETENTION_MIN
    assert regles.AUDIT_RETENTION_MAX == purge.AUDIT_RETENTION_MAX


def test_durees_verrouillees_dans_l_ordre_de_l_ecran():
    session = _Enregistreuse()
    actions._verrouiller(session, regles.RGPD_CONSERVATION)
    assert "pg_advisory_xact_lock" in session.requetes[0]
    assert "pg_advisory_xact_lock" in session.requetes[1]
    verrou = session.requetes[2]
    assert "FOR UPDATE" in verrou and "ORDER BY settings.key" in verrou and "'retention_audit_mois'" in verrou
    autre = _Enregistreuse()
    actions._verrouiller(autre, regles.REVUE_PERIODE)
    assert len(autre.requetes) == 1
