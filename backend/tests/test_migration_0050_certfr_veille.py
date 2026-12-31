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

"""Migration 0050 : table certfr_avis_proposes, identique au modele. SQLite memoire ; donnees fictives. ASCII strict."""
import importlib.util
import os
import pathlib
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
import sqlalchemy as sa  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app  # noqa: E402
from app.models import CertfrAvisPropose  # noqa: E402

CHEMIN = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0050_certfr_veille.py"
CHEMIN_0061 = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0061_certfr_avis_edr_fiches.py"
TABLE = "certfr_avis_proposes"


def _migration(nom="migration_0050", chemin=CHEMIN):
    spec = importlib.util.spec_from_file_location(nom, chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ajouter(connexion, reference):
    connexion.execute(sa.text(
        f"INSERT INTO {TABLE} (reference, type, titre, resume, publie_le, lu_le, statut) "
        "VALUES (:r, 'avis', 'DEMO', '', '2026-12-22', '2026-12-22 09:00:00', 'a_valider')"
    ), {"r": reference})


def test_upgrade_egal_au_modele_puis_downgrade_et_reprise():
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    migration = _migration()
    migration_0061 = _migration("migration_0061", CHEMIN_0061)
    with moteur.begin() as c:
        c.execute(sa.text("CREATE TABLE accounts (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE tickets (id INTEGER PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            migration_0061.upgrade()
            inspecteur = sa.inspect(c)
            colonnes = {col["name"]: col for col in inspecteur.get_columns(TABLE)}
            modele = CertfrAvisPropose.__table__
            assert set(colonnes) == {col.name for col in modele.columns}
            assert {n: col["nullable"] for n, col in colonnes.items() if n != "id"} == {
                col.name: col.nullable for col in modele.columns if col.name != "id"}
            assert {i["name"] for i in inspecteur.get_indexes(TABLE)} == {i.name for i in modele.indexes}
            assert {f["options"].get("ondelete") for f in inspecteur.get_foreign_keys(TABLE)} == {"SET NULL"}
            _ajouter(c, "CERTFR-2026-AVI-9001")
            with pytest.raises(sa.exc.IntegrityError):
                _ajouter(c, "CERTFR-2026-AVI-9001")
            migration_0061.downgrade()
            assert "fiche_cves" not in {col["name"] for col in sa.inspect(c).get_columns(TABLE)}
            migration.downgrade()
            assert not sa.inspect(c).has_table(TABLE)
            migration.upgrade()
            migration_0061.upgrade()
            assert sa.inspect(c).has_table(TABLE)
            assert {col["name"] for col in sa.inspect(c).get_columns(TABLE)} == {col.name for col in modele.columns}


def test_parente_provisoire_est_la_tete_presente():
    assert _migration().down_revision == "0049"
