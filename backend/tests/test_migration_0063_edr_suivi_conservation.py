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
"""Migration 0063 : colonne derniere_vue_edr_le sur edr_suivi et edr_decisions.
Verifie montee, descente (retour arriere), remontee et alignement SQLModel. SQLite memoire, ASCII strict."""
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
from app.models import EdrDecision, EdrSuivi  # noqa: E402

DIR_MIGRATIONS = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions"
CHEMIN_0058 = DIR_MIGRATIONS / "0058_edr_socle.py"
CHEMIN_0062 = DIR_MIGRATIONS / "0062_edr_changements_socle.py"
CHEMIN_0063 = DIR_MIGRATIONS / "0063_edr_suivi_conservation.py"


def _charger(nom: str, chemin: pathlib.Path):
    spec = importlib.util.spec_from_file_location(nom, chemin)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _colonnes(c, table: str) -> set[str]:
    return {col["name"] for col in sa.inspect(c).get_columns(table)}


def test_montee_descente_remontee_0063():
    m0058 = _charger("migration_0058_ref63", CHEMIN_0058)
    m0062 = _charger("migration_0062_ref63", CHEMIN_0062)
    m0063 = _charger("migration_0063", CHEMIN_0063)
    assert m0063.revision == "0063"
    assert m0063.down_revision == "0062"

    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c:
        c.execute(sa.text("CREATE TABLE assets (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE accounts (id INTEGER PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(c)):
            m0058.upgrade()
            m0062.upgrade()
            m0063.upgrade()

            cols_suivi = _colonnes(c, "edr_suivi")
            assert "derniere_vue_edr_le" in cols_suivi
            assert cols_suivi == {col.name for col in EdrSuivi.__table__.columns} - {
                "dernier_utilisateur_id",
                "dernier_utilisateur_premiere_vue_le",
                "dernier_utilisateur_derniere_vue_le",
            }

            cols_decisions = _colonnes(c, "edr_decisions")
            assert "derniere_vue_edr_le" in cols_decisions
            assert cols_decisions == {col.name for col in EdrDecision.__table__.columns}

            # Retour arriere
            m0063.downgrade()
            assert "derniere_vue_edr_le" not in _colonnes(c, "edr_suivi")
            assert "derniere_vue_edr_le" not in _colonnes(c, "edr_decisions")

            # Remontee propre
            m0063.upgrade()
            assert "derniere_vue_edr_le" in _colonnes(c, "edr_suivi")
            assert "derniere_vue_edr_le" in _colonnes(c, "edr_decisions")
