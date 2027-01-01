# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Migration 0058 : tables tampons du socle EDR, minimisation RGPD, descente et remontee.
SQLite memoire, donnees fictives ZZ-TEST-*. ASCII strict."""
import importlib.util
import os
import pathlib
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import sqlalchemy as sa  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app  # noqa: E402
from app.models import EdrMachine, EdrMachineCve, EdrMachineLogiciel, EdrSource  # noqa: E402

CHEMIN = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0058_edr_socle.py"
TABLES = (
    ("edr_sources", EdrSource),
    ("edr_machines", EdrMachine),
    ("edr_machine_cves", EdrMachineCve),
    ("edr_machine_logiciels", EdrMachineLogiciel),
)
COLONNES_INTERDITES = {"ip", "adresse_ip", "mac", "adresse_mac", "utilisateur", "last_user", "compte_utilisateur"}
COLONNES_POST_0058 = {"edr_machines": {"os_type", "os_version", "type_propose_id"}}


def _colonnes(c, table) -> set[str]:
    return {col["name"] for col in sa.inspect(c).get_columns(table)}


def test_montee_descente_remontee_et_minimisation():
    spec = importlib.util.spec_from_file_location("migration_0058", CHEMIN)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c, Operations.context(MigrationContext.configure(c)):
        migration.upgrade()
        noms = set(sa.inspect(c).get_table_names())
        for nom, modele in TABLES:
            assert nom in noms
            cols = _colonnes(c, nom)
            assert cols == ({col.name for col in modele.__table__.columns} - COLONNES_POST_0058.get(nom, set()))
            assert cols.isdisjoint(COLONNES_INTERDITES)
        migration.downgrade()
        noms_apres = set(sa.inspect(c).get_table_names())
        for nom, _ in TABLES:
            assert nom not in noms_apres
        migration.upgrade()
        noms_remontee = set(sa.inspect(c).get_table_names())
        for nom, _ in TABLES:
            assert nom in noms_remontee
