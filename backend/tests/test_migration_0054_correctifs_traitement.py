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
"""Migration 0054 : colonnes du traitement cas par cas, descente et remontee, apres 0053. SQLite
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
from app.models import TicketCorrectifAppareil  # noqa: E402

VERSIONS = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions"
TABLE = "ticket_correctif_appareils"


def _migration(nom):
    spec = importlib.util.spec_from_file_location(nom, VERSIONS / (nom + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _colonnes(c) -> set[str]:
    return {col["name"] for col in sa.inspect(c).get_columns(TABLE)}


def test_montee_descente_remontee_sur_base_peuplee():
    appareils, traitement = _migration("0052_correctifs_appareils"), _migration("0054_correctifs_traitement")
    assert traitement.down_revision == _migration("0053_ticket_propositions_ia").revision
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c, Operations.context(MigrationContext.configure(c)):
        for parent in ("tickets", "assets", "accounts"):
            c.execute(sa.text(f"CREATE TABLE {parent} (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE ticket_correctifs (ticket_id INTEGER PRIMARY KEY)"))
        appareils.upgrade()
        initiales = _colonnes(c)
        c.execute(sa.text(f"INSERT INTO {TABLE} (ticket_id, libelle, etat) VALUES (1, 'ZZ Serveur', 'en_echec')"))
        traitement.upgrade()
        assert _colonnes(c) == {col.name for col in TicketCorrectifAppareil.__table__.columns}
        assert c.execute(sa.text(f"SELECT antecedent FROM {TABLE}")).scalar_one() == "en_echec"
        traitement.downgrade()
        assert _colonnes(c) == initiales
        assert c.execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one() == 1
        traitement.upgrade()
        assert _colonnes(c) > initiales
