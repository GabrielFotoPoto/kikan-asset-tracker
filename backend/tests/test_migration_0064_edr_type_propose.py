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
"""Migration 0064 (provisoire) : colonne type_propose_id sur edr_machines.
Verifie montee, descente (retour arriere), remontee, FK ON DELETE SET NULL et alignement SQLModel.
SQLite memoire, ASCII strict."""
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
from app.models import EdrMachine  # noqa: E402

DIR_MIGRATIONS = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions"
CHEMIN_0058 = DIR_MIGRATIONS / "0058_edr_socle.py"
CHEMIN_0062 = DIR_MIGRATIONS / "0062_edr_changements_socle.py"
CHEMIN_0063 = DIR_MIGRATIONS / "0063_edr_suivi_conservation.py"
CHEMIN_0064 = DIR_MIGRATIONS / "0064_edr_type_propose.py"


def _charger(nom: str, chemin: pathlib.Path):
    spec = importlib.util.spec_from_file_location(nom, chemin)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _colonnes(c, table: str) -> set[str]:
    return {col["name"] for col in sa.inspect(c).get_columns(table)}


def _index(c, table: str) -> set[str]:
    return {idx["name"] for idx in sa.inspect(c).get_indexes(table)}


def test_montee_descente_remontee_0064():
    m0058 = _charger("migration_0058_ref64", CHEMIN_0058)
    m0062 = _charger("migration_0062_ref64", CHEMIN_0062)
    m0063 = _charger("migration_0063_ref64", CHEMIN_0063)
    m0064 = _charger("migration_0064", CHEMIN_0064)
    assert m0064.revision == "0064"
    assert m0064.down_revision == "0063"

    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c:
        c.execute(sa.text("PRAGMA foreign_keys = ON"))
        c.execute(sa.text("CREATE TABLE assets (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE asset_types (id INTEGER PRIMARY KEY, nom TEXT)"))
        c.execute(sa.text("CREATE TABLE accounts (id INTEGER PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(c)):
            m0058.upgrade()
            m0062.upgrade()
            m0063.upgrade()
            m0064.upgrade()

            cols_machines = _colonnes(c, "edr_machines")
            assert "type_propose_id" in cols_machines
            assert cols_machines == {col.name for col in EdrMachine.__table__.columns}
            assert "ix_edr_machines_type_propose_id" in _index(c, "edr_machines")

            # Verification FK ON DELETE SET NULL
            c.execute(sa.text("INSERT INTO asset_types (id, nom) VALUES (10, 'Ordinateur portable')"))
            c.execute(sa.text("INSERT INTO edr_sources (id, nom, mode, cree_le) VALUES (1, 'API EDR', 'api', '2026-12-31 00:00:00')"))
            c.execute(sa.text(
                "INSERT INTO edr_machines (id, source_id, id_edr, nom_hote, derniere_vue_le, cree_le, type_propose_id) "
                "VALUES (1, 1, 'id-1', 'POSTE-TEST-01', '2026-12-31 00:00:00', '2026-12-31 00:00:00', 10)"
            ))
            c.execute(sa.text("DELETE FROM asset_types WHERE id = 10"))
            val = c.execute(sa.text("SELECT type_propose_id FROM edr_machines WHERE id = 1")).scalar()
            assert val is None

            # Retour arriere
            m0064.downgrade()
            assert "type_propose_id" not in _colonnes(c, "edr_machines")
            assert "ix_edr_machines_type_propose_id" not in _index(c, "edr_machines")

            # Remontee propre
            m0064.upgrade()
            assert "type_propose_id" in _colonnes(c, "edr_machines")
            assert "ix_edr_machines_type_propose_id" in _index(c, "edr_machines")
