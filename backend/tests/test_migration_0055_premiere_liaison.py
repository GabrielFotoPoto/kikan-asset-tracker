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

"""Migration 0055 : date de premiere connexion, fiches existantes liees et non liees, descente et remontee. SQLite memoire,
donnees fictives. ASCII strict."""
import importlib.util
import os
import pathlib
import secrets
from datetime import date, timedelta

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import sqlalchemy as sa  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402

import app  # noqa: E402

VERSIONS = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions"


def _migration(nom):
    spec = importlib.util.spec_from_file_location(nom, VERSIONS / (nom + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_montee_descente_remontee_sur_base_peuplee():
    liaison = _migration("0055_premiere_liaison")
    assert liaison.down_revision == _migration("0054_correctifs_traitement").revision
    with sa.create_engine("sqlite://").begin() as c, Operations.context(MigrationContext.configure(c)):
        c.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, statut VARCHAR, date_arrivee DATE)"))
        c.execute(sa.text("CREATE TABLE accounts (id INTEGER PRIMARY KEY, user_id INTEGER, external_uid VARCHAR, sso_oid VARCHAR)"))
        c.execute(sa.text("INSERT INTO users (id, statut) VALUES (1, 'actif'), (2, 'prevu'), (3, 'actif'), (4, 'actif'),"
                          " (5, 'actif'), (6, 'en_depart'), (7, 'sorti'), (8, 'prevu'), (9, 'prevu'), (10, 'prevu'),"
                          " (11, 'prevu'), (12, 'actif'), (13, 'prevu')"))
        aujourd_hui = date.today()
        arrivees = {8: aujourd_hui + timedelta(days=45), 9: aujourd_hui - timedelta(days=5), 10: aujourd_hui,
                    11: aujourd_hui + timedelta(days=45), 12: aujourd_hui + timedelta(days=45), 13: date.max}
        for uid, arrivee in arrivees.items():
            c.execute(sa.text("UPDATE users SET date_arrivee = :a WHERE id = :u"), {"a": arrivee.isoformat(), "u": uid})
        c.execute(sa.text("INSERT INTO accounts VALUES (1, 3, NULL, NULL), (2, 4, 'zz-guid', NULL), (3, 5, NULL, 'zz-oid'),"
                          " (4, NULL, NULL, NULL), (5, 11, 'zz-guid2', NULL)"))
        limite = (aujourd_hui + timedelta(days=30)).isoformat()
        attendu = {1: limite, 2: limite, 3: limite, 4: None, 5: None, 6: None, 7: None,
                   # Prevues : arrivee a venir, passee, du jour, a venir mais liee ; active a l'arrivee a venir ; fin du calendrier.
                   8: (aujourd_hui + timedelta(days=135)).isoformat(), 9: limite, 10: limite, 11: None, 12: limite,
                   13: date.max.isoformat()}
        for _ in range(2):
            liaison.upgrade()
            assert dict(c.execute(sa.text("SELECT id, premiere_liaison_jusqu_au FROM users")).all()) == attendu
            assert c.execute(sa.text("SELECT COUNT(*) FROM users WHERE premiere_liaison_autorisee")).scalar_one() == 0
            liaison.downgrade()
            assert [col["name"] for col in sa.inspect(c).get_columns("users")] == ["id", "statut", "date_arrivee"]
            assert c.execute(sa.text("SELECT COUNT(*) FROM users")).scalar_one() == 13
