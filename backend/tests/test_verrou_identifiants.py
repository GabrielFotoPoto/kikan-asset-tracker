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

"""Cles du verrou d'unicite des salaries (integration.identifiants_a_verrouiller) : valeurs nettoyees comme a l'ecriture,
sans doublon, e-mail avant matricule. Sans base de donnees ; les ecritures simultanees sont dans tests/verrou_identifiants_check.py.
"""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app import integration  # noqa: E402
from app.integration import MAX_VERROUS_PAR_VALEUR, VERROUS_UNICITE, identifiants_a_verrouiller  # noqa: E402

EMAIL, MATRICULE = (classe for _, classe, _ in VERROUS_UNICITE)


def test_email_puis_matricule_quel_que_soit_l_ordre_du_lot():
    cles = identifiants_a_verrouiller([{"matricule": "M2", "email": "b@exemple.test"}, {"matricule": "M1", "email": "a@exemple.test"}])
    assert [c for _, c, _ in cles] == [EMAIL, EMAIL, MATRICULE, MATRICULE]
    assert identifiants_a_verrouiller(reversed([{"matricule": "M2", "email": "b@exemple.test"},
                                                {"matricule": "M1", "email": "a@exemple.test"}])) == cles


def test_valeurs_nettoyees_comme_a_l_ecriture_et_sans_doublon():
    cles = identifiants_a_verrouiller([{"email": "  a@exemple.test "}, {"email": "a@exemple.test"}, {"email": "a@exemple.test\t"}])
    assert [v for _, _, v in cles] == ["a@exemple.test"]
    long = "M" * 80
    assert identifiants_a_verrouiller([{"matricule": long}]) == [(1, MATRICULE, "M" * 50)]


def test_valeurs_vides_ou_absentes_ignorees():
    assert identifiants_a_verrouiller([{}, {"email": None, "matricule": ""}, {"email": "   "}]) == []


def test_un_lot_d_api_garde_ses_verrous_par_valeur():
    from app.apitoken import MAX_BATCH
    assert 2 * MAX_BATCH <= MAX_VERROUS_PAR_VALEUR


class _SessionEspion:
    def __init__(self, ordre=()):
        self.requetes, self.ordre = [], list(ordre)

    def execute(self, requete, params=None):
        self.requetes.append((str(requete), params))
        return self

    def all(self):
        return self.ordre


def test_rien_a_verrouiller_aucune_requete():
    espion = _SessionEspion()
    integration.verrouiller_identifiants(espion, [{"email": None}])
    assert espion.requetes == []


def test_gros_lot_un_seul_verrou_exclusif():
    espion = _SessionEspion()
    integration.verrouiller_identifiants(espion, [{"email": "p%d@exemple.test" % n} for n in range(MAX_VERROUS_PAR_VALEUR + 1)])
    assert len(espion.requetes) == 1
    requete, params = espion.requetes[0]
    assert "pg_advisory_xact_lock(" in requete and params == {"classe": integration.VERROU_DES_LOTS}


def test_petit_lot_partage_puis_une_cle_par_valeur_dans_l_ordre_de_la_base():
    espion = _SessionEspion(ordre=[(0, EMAIL, -5), (0, EMAIL, 7), (1, MATRICULE, 3)])
    integration.verrouiller_identifiants(espion, [{"email": "a@exemple.test", "matricule": "M1"}, {"email": "b@exemple.test"}])
    assert "pg_advisory_xact_lock_shared" in espion.requetes[0][0]
    assert "ORDER BY r, h" in espion.requetes[1][0]
    assert [p for _, p in espion.requetes[2:]] == [{"classe": EMAIL, "cle": -5}, {"classe": EMAIL, "cle": 7},
                                                   {"classe": MATRICULE, "cle": 3}]
