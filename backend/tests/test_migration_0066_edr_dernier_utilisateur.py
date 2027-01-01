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
"""Migration 0066 (provisoire) : dernier utilisateur EDR sur edr_suivi et edr_decisions.
Verifie montee, descente (retour arriere), remontee, FK ON DELETE SET NULL et alignement SQLModel."""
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
from app.models import EdrSuivi  # noqa: E402

DIR_MIGRATIONS = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions"
CHEMIN_0058 = DIR_MIGRATIONS / "0058_edr_socle.py"
CHEMIN_0062 = DIR_MIGRATIONS / "0062_edr_changements_socle.py"
CHEMIN_0063 = DIR_MIGRATIONS / "0063_edr_suivi_conservation.py"
CHEMIN_0064 = DIR_MIGRATIONS / "0064_edr_type_propose.py"
CHEMIN_0066 = DIR_MIGRATIONS / "0066_edr_dernier_utilisateur.py"


def _charger(nom: str, chemin: pathlib.Path):
    spec = importlib.util.spec_from_file_location(nom, chemin)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _colonnes(c, table: str) -> set[str]:
    return {col["name"] for col in sa.inspect(c).get_columns(table)}


def test_montee_descente_remontee_0066():
    m0058 = _charger("migration_0058_ref66", CHEMIN_0058)
    m0062 = _charger("migration_0062_ref66", CHEMIN_0062)
    m0063 = _charger("migration_0063_ref66", CHEMIN_0063)
    m0064 = _charger("migration_0064_ref66", CHEMIN_0064)
    m0066 = _charger("migration_0066", CHEMIN_0066)
    assert m0066.revision == "0066"
    assert m0066.down_revision == "0064"

    eng = sa.create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with eng.begin() as conn:
        conn.execute(sa.text("PRAGMA foreign_keys = ON"))
        conn.execute(sa.text("CREATE TABLE assets (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE asset_types (id INTEGER PRIMARY KEY, nom VARCHAR(100))"))
        conn.execute(sa.text("CREATE TABLE accounts (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            m0058.upgrade()
            m0062.upgrade()
            m0063.upgrade()
            m0064.upgrade()
            assert "dernier_utilisateur_id" not in _colonnes(conn, "edr_suivi")

            m0066.upgrade()
            cols = _colonnes(conn, "edr_suivi")
            assert {
                "dernier_utilisateur_id",
                "dernier_utilisateur_premiere_vue_le",
                "dernier_utilisateur_derniere_vue_le",
            }.issubset(cols)
            fks = sa.inspect(conn).get_foreign_keys("edr_suivi")
            assert any(
                fk.get("referred_table") == "users"
                and fk.get("constrained_columns") == ["dernier_utilisateur_id"]
                for fk in fks
            )

            # Insertion d'une decision utilisateur_different + test FK ON DELETE SET NULL
            conn.execute(
                sa.text("INSERT INTO edr_sources (nom, mode, cree_le) VALUES ('src', 'api', '2026-01-01 00:00:00')")
            )
            sid = conn.execute(sa.text("SELECT id FROM edr_sources LIMIT 1")).scalar_one()
            conn.execute(sa.text("INSERT INTO users (id) VALUES (42)"))
            conn.execute(
                sa.text(
                    "INSERT INTO edr_suivi (source_id, id_edr, dernier_utilisateur_id, cree_le, maj_le) "
                    "VALUES (:sid, 'ep-1', 42, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                ),
                {"sid": sid},
            )
            conn.execute(
                sa.text(
                    "INSERT INTO edr_decisions (source_id, id_edr, genre, empreinte, decision, decide_le) "
                    "VALUES (:sid, 'ep-1', 'utilisateur_different', 'emp', 'ignore', '2026-01-01 00:00:00')"
                ),
                {"sid": sid},
            )
            conn.execute(sa.text("DELETE FROM users WHERE id = 42"))
            val = conn.execute(sa.text("SELECT dernier_utilisateur_id FROM edr_suivi WHERE id_edr = 'ep-1'")).scalar_one()
            assert val is None

            m0066.downgrade()
            assert "dernier_utilisateur_id" not in _colonnes(conn, "edr_suivi")
            assert "dernier_utilisateur_premiere_vue_le" not in _colonnes(conn, "edr_suivi")
            assert "dernier_utilisateur_derniere_vue_le" not in _colonnes(conn, "edr_suivi")

            m0066.upgrade()
            assert "dernier_utilisateur_id" in _colonnes(conn, "edr_suivi")

    assert "dernier_utilisateur_id" in EdrSuivi.__table__.columns
    assert "dernier_utilisateur_premiere_vue_le" in EdrSuivi.__table__.columns
    assert "dernier_utilisateur_derniere_vue_le" in EdrSuivi.__table__.columns
    eng.dispose()
