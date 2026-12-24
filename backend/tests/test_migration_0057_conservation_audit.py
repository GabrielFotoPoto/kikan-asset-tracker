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

"""Migration 0057 : 12 mois de journal d'audit pour une installation neuve, rien de change pour une existante."""
import importlib.util
import os
import secrets
from pathlib import Path

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
import sqlalchemy as sa  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402
from sqlmodel import Session  # noqa: E402

import app  # noqa: E402
from app import purge  # noqa: E402
from app.models import Account, AuditLog, Setting  # noqa: E402
from app.routers.rgpd import reglages  # noqa: E402

VERSIONS = Path(app.__file__).resolve().parent.parent / "migrations" / "versions"
CLE = "retention_audit_mois"


def _migration():
    spec = importlib.util.spec_from_file_location("m0057", VERSIONS / "0057_conservation_audit_neuve.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _base():
    moteur = sa.create_engine("sqlite://")
    Setting.metadata.create_all(moteur)
    return moteur


def _jouer(moteur, sens: str) -> None:
    with moteur.begin() as c, Operations.context(MigrationContext.configure(c)):
        getattr(_migration(), sens)()


def _valeur(moteur):
    with Session(moteur) as s:
        ligne = s.get(Setting, CLE)
        return None if ligne is None else ligne.value


def _ajouter(moteur, *objets) -> None:
    with Session(moteur) as s:
        s.add_all(objets)
        s.commit()


def _compte():
    return Account(username="admin-essai", password_hash="x", role="informatique")


def test_suite_de_0056():
    assert _migration().down_revision == "0056"


def test_installation_neuve_12_mois_a_l_ecran_et_par_l_api():
    moteur = _base()
    # La migration 0040 a deja ecrit l'origine de la chaine : le journal d'une installation neuve n'est jamais vide.
    _ajouter(moteur, AuditLog(actor="systeme", action="audit_chaine_activee"))
    _jouer(moteur, "upgrade")
    with Session(moteur) as s:
        vus = reglages(s)  # reponse commune de l'ecran RGPD et de /v1
        assert vus["retention_audit_mois"] == 12
        assert vus["retention_reprise_audit_mois"] == 60
        assert vus["retention_reprise_audit_appliquee_mois"] == 60
        assert vus["purge_audit_planifiee"] is False


@pytest.mark.parametrize("trace", [_compte, lambda: AuditLog(actor="admin-essai", action="connexion")])
def test_base_existante_sans_reglage_reste_illimitee(trace):
    moteur = _base()
    _ajouter(moteur, trace())
    _jouer(moteur, "upgrade")
    assert _valeur(moteur) is None
    with Session(moteur) as s:
        assert purge.retention_audit_mois(s) == 0
        assert purge.candidats_audit_count(s) == (0, None)


@pytest.mark.parametrize("valeur", ["0", "24"])
@pytest.mark.parametrize("neuve", [True, False])
def test_reglage_deja_enregistre_inchange(valeur, neuve):
    moteur = _base()
    _ajouter(moteur, Setting(key=CLE, value=valeur), *([] if neuve else [_compte()]))
    _jouer(moteur, "upgrade")
    assert _valeur(moteur) == valeur


def test_retour_arriere_d_une_base_jamais_utilisee():
    moteur = _base()
    for _ in range(2):
        _jouer(moteur, "upgrade")
        assert _valeur(moteur) == "12"
        _jouer(moteur, "downgrade")
        assert _valeur(moteur) is None


def test_retour_arriere_garde_une_autre_duree_d_une_base_jamais_utilisee():
    moteur = _base()
    _ajouter(moteur, Setting(key=CLE, value="24"))
    _jouer(moteur, "downgrade")
    assert _valeur(moteur) == "24"


@pytest.mark.parametrize("valeur", ["12", "24"])
def test_retour_arriere_garde_le_reglage_d_une_base_utilisee(valeur):
    moteur = _base()
    _ajouter(moteur, _compte(), Setting(key=CLE, value=valeur))
    _jouer(moteur, "downgrade")
    assert _valeur(moteur) == valeur
