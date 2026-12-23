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
"""Migration 0049 : champs de la fiche du correctif sur ticket_correctifs. SQLite memoire, donnees fictives. ASCII strict."""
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
from app.models import TicketCorrectif  # noqa: E402

CHEMIN = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0049_correctifs_fiche.py"
CHAMPS = {"lien", "titre", "applicabilite", "analyse", "contournement", "correctif_disponible"}


def _colonnes(c) -> set[str]:
    return {col["name"] for col in sa.inspect(c).get_columns("ticket_correctifs")}


APRES_0049 = {"reference_certfr", "avis_copie", "avis_copie_le", "exploitation",
              "outil", "nb_appareils", "nb_corriges", "nb_corriges_a_temps"}


def test_montee_descente_remontee_sur_base_peuplee():
    spec = importlib.util.spec_from_file_location("migration_0049", CHEMIN)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c, Operations.context(MigrationContext.configure(c)):
        c.execute(sa.text(
            "CREATE TABLE ticket_correctifs (ticket_id INTEGER PRIMARY KEY, actif BOOLEAN NOT NULL, importance_choisie VARCHAR(16), "
            "delai_court_jours INTEGER NOT NULL, delai_long_jours INTEGER NOT NULL, alerte_avant_jours INTEGER NOT NULL, "
            "echeance_le DATE NOT NULL)"))
        c.execute(sa.text("INSERT INTO ticket_correctifs VALUES (1, 1, NULL, 14, 30, 4, '2027-01-01')"))
        initiales = _colonnes(c)
        migration.upgrade()
        # Les colonnes ajoutees apres 0049 sont verifiees par le test de leur propre migration.
        assert _colonnes(c) == initiales | CHAMPS == {col.name for col in TicketCorrectif.__table__.columns} - APRES_0049
        ligne = c.execute(sa.text("SELECT applicabilite, lien, correctif_disponible, echeance_le FROM ticket_correctifs")).one()
        assert tuple(ligne) == ("a_analyser", None, None, "2027-01-01")
        migration.downgrade()
        assert _colonnes(c) == initiales
        assert c.execute(sa.text("SELECT COUNT(*) FROM ticket_correctifs")).scalar_one() == 1
        migration.upgrade()
        assert _colonnes(c) == initiales | CHAMPS
