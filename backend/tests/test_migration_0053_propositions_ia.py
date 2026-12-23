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
"""Migration 0053 (numero provisoire) : table des propositions de l'IA identique au modele, descente et remontee. SQLite
memoire, donnees fictives. ASCII strict."""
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
from app.models import TicketPropositionIA  # noqa: E402

CHEMIN = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0053_ticket_propositions_ia.py"
TABLE = "ticket_propositions_ia"


def test_montee_descente_remontee():
    spec = importlib.util.spec_from_file_location("migration_0053", CHEMIN)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "0052"
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c, Operations.context(MigrationContext.configure(c)):
        for parent in ("tickets", "accounts"):
            c.execute(sa.text(f"CREATE TABLE {parent} (id INTEGER PRIMARY KEY)"))
        migration.upgrade()
        colonnes = {col["name"]: col["nullable"] for col in sa.inspect(c).get_columns(TABLE)}
        assert colonnes == {col.name: col.nullable for col in TicketPropositionIA.__table__.columns}
        migration.downgrade()
        assert TABLE not in sa.inspect(c).get_table_names()
        migration.upgrade()
        assert TABLE in sa.inspect(c).get_table_names()
