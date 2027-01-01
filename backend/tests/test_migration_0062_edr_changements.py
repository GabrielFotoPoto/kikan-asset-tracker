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
"""Migration 0062 : colonnes systeme sur edr_machines, tables edr_suivi et edr_decisions.
Verifie montee, descente (retour arriere), remontee, alignement SQLModel et minimisation RGPD
(aucune donnee de dernier utilisateur dans cette PR). SQLite memoire, ASCII strict."""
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
from app.models import EdrDecision, EdrMachine, EdrSuivi  # noqa: E402

DIR_MIGRATIONS = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions"
CHEMIN_0058 = DIR_MIGRATIONS / "0058_edr_socle.py"
CHEMIN_0062 = DIR_MIGRATIONS / "0062_edr_changements_socle.py"

COLONNES_INTERDITES = {
    "ip",
    "adresse_ip",
    "mac",
    "adresse_mac",
    "utilisateur",
    "last_user",
    "dernier_utilisateur",
    "dernier_utilisateur_id",
    "user_id",
    "salarie_id",
    "compte_utilisateur",
    "premiere_observation_le",
    "derniere_observation_le",
}


def _charger(nom: str, chemin: pathlib.Path):
    spec = importlib.util.spec_from_file_location(nom, chemin)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _colonnes(c, table: str) -> set[str]:
    return {col["name"] for col in sa.inspect(c).get_columns(table)}


def test_montee_descente_remontee_et_minimisation_0062():
    m0058 = _charger("migration_0058_ref", CHEMIN_0058)
    m0062 = _charger("migration_0062", CHEMIN_0062)
    assert m0062.revision == "0062"
    assert m0062.down_revision == "0061"

    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.begin() as c:
        # Tables parentes minimales pour les cles etrangeres
        c.execute(sa.text("CREATE TABLE assets (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE accounts (id INTEGER PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(c)):
            m0058.upgrade()
            m0062.upgrade()

            noms = set(sa.inspect(c).get_table_names())
            assert "edr_suivi" in noms
            assert "edr_decisions" in noms

            cols_machines = _colonnes(c, "edr_machines")
            assert {"os_type", "os_version"} <= cols_machines
            assert cols_machines == {col.name for col in EdrMachine.__table__.columns} - {"type_propose_id"}
            assert cols_machines.isdisjoint(COLONNES_INTERDITES)

            cols_suivi = _colonnes(c, "edr_suivi")
            assert cols_suivi == {col.name for col in EdrSuivi.__table__.columns} - {
                "derniere_vue_edr_le",
                "dernier_utilisateur_id",
                "dernier_utilisateur_premiere_vue_le",
                "dernier_utilisateur_derniere_vue_le",
            }
            assert cols_suivi.isdisjoint(COLONNES_INTERDITES)

            cols_decisions = _colonnes(c, "edr_decisions")
            assert cols_decisions == {col.name for col in EdrDecision.__table__.columns} - {"derniere_vue_edr_le"}
            assert cols_decisions.isdisjoint(COLONNES_INTERDITES)

            # Retour arriere
            m0062.downgrade()
            noms_apres = set(sa.inspect(c).get_table_names())
            assert "edr_suivi" not in noms_apres
            assert "edr_decisions" not in noms_apres
            cols_machines_apres = _colonnes(c, "edr_machines")
            assert "os_type" not in cols_machines_apres
            assert "os_version" not in cols_machines_apres

            # Remontee propre
            m0062.upgrade()
            noms_remontee = set(sa.inspect(c).get_table_names())
            assert "edr_suivi" in noms_remontee
            assert "edr_decisions" in noms_remontee
            assert {"os_type", "os_version"} <= _colonnes(c, "edr_machines")
