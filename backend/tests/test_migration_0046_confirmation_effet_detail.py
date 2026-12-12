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

"""Migration 0046 : colonne effet_detail de confirmations (revue PR #571). SQLite memoire ; donnees fictives. ASCII strict."""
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
from app.models import Confirmation  # noqa: E402

CHEMIN = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0046_confirmation_effet_detail.py"


def _migration():
    spec = importlib.util.spec_from_file_location("migration_0046", CHEMIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _colonnes(connexion) -> dict:
    return {c["name"]: c for c in sa.inspect(connexion).get_columns("confirmations")}


def test_la_colonne_est_ajoutee_puis_retiree_sans_toucher_aux_lignes():
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c:
        c.execute(sa.text("CREATE TABLE confirmations (id VARCHAR(32) PRIMARY KEY, resultat VARCHAR(16))"))
        c.execute(sa.text("INSERT INTO confirmations (id, resultat) VALUES ('DEMO-1', 'modifie')"))
        migration = _migration()
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            assert _colonnes(c)["effet_detail"]["nullable"] is True
            assert c.execute(sa.text("SELECT resultat, effet_detail FROM confirmations")).one() == ("modifie", None)
    with moteur.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            _migration().downgrade()
            assert "effet_detail" not in _colonnes(c)


def test_le_modele_et_la_migration_disent_la_meme_colonne():
    colonne = Confirmation.__table__.c.effet_detail
    assert colonne.nullable is True
