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
"""Migration 0052 (numero provisoire) : table des appareils et colonnes identiques au modele, descente et remontee. SQLite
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
from app.models import TicketCorrectif, TicketCorrectifAppareil  # noqa: E402

CHEMIN = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0052_correctifs_appareils.py"
TABLE = "ticket_correctif_appareils"


def _colonnes(c, table) -> set[str]:
    return {col["name"] for col in sa.inspect(c).get_columns(table)}


def test_montee_descente_remontee_sur_base_peuplee():
    spec = importlib.util.spec_from_file_location("migration_0052", CHEMIN)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c, Operations.context(MigrationContext.configure(c)):
        for parent in ("tickets", "assets", "accounts"):
            c.execute(sa.text(f"CREATE TABLE {parent} (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE ticket_correctifs (ticket_id INTEGER PRIMARY KEY, echeance_le DATE NOT NULL)"))
        c.execute(sa.text("INSERT INTO ticket_correctifs VALUES (1, '2027-01-01')"))
        initiales = _colonnes(c, "ticket_correctifs")
        ajoutees = {nom for nom, _ in migration.COLONNES}
        migration.upgrade()
        assert _colonnes(c, TABLE) == {col.name for col in TicketCorrectifAppareil.__table__.columns}
        assert _colonnes(c, "ticket_correctifs") == initiales | ajoutees
        assert ajoutees <= {col.name for col in TicketCorrectif.__table__.columns}
        migration.downgrade()
        assert TABLE not in sa.inspect(c).get_table_names()
        assert _colonnes(c, "ticket_correctifs") == initiales
        assert c.execute(sa.text("SELECT COUNT(*) FROM ticket_correctifs")).scalar_one() == 1
        migration.upgrade()
        assert TABLE in sa.inspect(c).get_table_names()
