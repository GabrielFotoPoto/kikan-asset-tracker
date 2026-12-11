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

"""Migration 0045 : colonne motif_fin de api_delegations (issue #546). SQLite memoire ; donnees fictives. ASCII strict."""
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
from app.models import ApiDelegation  # noqa: E402

CHEMIN = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0045_delegation_motif_fin.py"


def _migration():
    spec = importlib.util.spec_from_file_location("migration_0045", CHEMIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _colonnes(connexion) -> dict:
    return {c["name"]: c for c in sa.inspect(connexion).get_columns("api_delegations")}


def test_la_colonne_est_ajoutee_puis_retiree_sans_toucher_aux_lignes():
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c:
        c.execute(sa.text("CREATE TABLE api_delegations (id INTEGER PRIMARY KEY, secret_hash VARCHAR(64), terminee_le DATETIME)"))
        c.execute(sa.text("INSERT INTO api_delegations (id, secret_hash, terminee_le) VALUES (1, 'x', '2026-12-11 10:00:00')"))
        migration = _migration()
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            assert _colonnes(c)["motif_fin"]["nullable"] is True
            assert c.execute(sa.text("SELECT motif_fin, terminee_le FROM api_delegations")).one() == (None, "2026-12-11 10:00:00")
    with moteur.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            _migration().downgrade()
            assert "motif_fin" not in _colonnes(c)


def test_le_modele_et_la_migration_disent_la_meme_colonne():
    colonne = ApiDelegation.__table__.c.motif_fin
    assert colonne.nullable is True and colonne.type.length == 20
