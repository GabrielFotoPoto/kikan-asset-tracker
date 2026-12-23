# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Migration 0047 : ticket_natures.suivi_correctif, nature correctif_securite et table ticket_correctifs.
SQLite memoire ; donnees fictives. ASCII strict.
"""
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
from app.models import TicketCorrectif, TicketNature  # noqa: E402

CHEMIN = (
    pathlib.Path(app.__file__).resolve().parent.parent
    / "migrations"
    / "versions"
    / "0047_correctifs_nature_delais.py"
)


def _migration():
    spec = importlib.util.spec_from_file_location("migration_0047", CHEMIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _colonnes(connexion, table: str) -> dict:
    return {c["name"]: c for c in sa.inspect(connexion).get_columns(table)}


def _setup_tables(c):
    c.execute(sa.text(
        "CREATE TABLE ticket_natures ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "code VARCHAR(40) UNIQUE NOT NULL, "
        "libelle VARCHAR(100) NOT NULL, "
        "signale_securite BOOLEAN NOT NULL DEFAULT 0, "
        "actif BOOLEAN NOT NULL DEFAULT 1, "
        "ordre INTEGER NOT NULL DEFAULT 0)"
    ))
    c.execute(sa.text(
        "CREATE TABLE tickets ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "reference VARCHAR(20) UNIQUE NOT NULL, "
        "nature_code VARCHAR(40) NOT NULL)"
    ))
    c.execute(sa.text(
        "INSERT INTO ticket_natures (code, libelle, signale_securite, actif, ordre) "
        "VALUES ('panne_materiel', 'Panne materiel', 0, 1, 10)"
    ))
    c.execute(sa.text(
        "INSERT INTO tickets (reference, nature_code) VALUES ('TKT-2026-0001', 'panne_materiel')"
    ))


def test_upgrade_downgrade_reupgrade_sur_base_peuplee():
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    migration = _migration()
    with moteur.begin() as c:
        _setup_tables(c)
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            cols_nat = _colonnes(c, "ticket_natures")
            assert "suivi_correctif" in cols_nat
            assert cols_nat["suivi_correctif"]["nullable"] is False
            cols_cor = _colonnes(c, "ticket_correctifs")
            for col in (
                "ticket_id", "actif", "importance_choisie",
                "delai_court_jours", "delai_long_jours", "alerte_avant_jours", "echeance_le",
            ):
                assert col in cols_cor
            panne = c.execute(sa.text(
                "SELECT suivi_correctif FROM ticket_natures WHERE code = 'panne_materiel'"
            )).one()[0]
            assert bool(panne) is False
            cor = c.execute(sa.text(
                "SELECT libelle, signale_securite, suivi_correctif, actif "
                "FROM ticket_natures WHERE code = 'correctif_securite'"
            )).one()
            assert bool(cor[1]) is False
            assert bool(cor[2]) is True
            assert bool(cor[3]) is True
            assert c.execute(sa.text("SELECT COUNT(*) FROM tickets")).one()[0] == 1

    with moteur.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            migration.downgrade()
            assert "suivi_correctif" not in _colonnes(c, "ticket_natures")
            assert "ticket_correctifs" not in sa.inspect(c).get_table_names()
            assert c.execute(sa.text("SELECT COUNT(*) FROM tickets")).one()[0] == 1
            actif_cor = c.execute(sa.text(
                "SELECT actif FROM ticket_natures WHERE code = 'correctif_securite'"
            )).one()[0]
            assert bool(actif_cor) is False

    with moteur.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            cor = c.execute(sa.text(
                "SELECT suivi_correctif, actif FROM ticket_natures WHERE code = 'correctif_securite'"
            )).one()
            # Apres 0047 -> 0046 -> 0047, correctif_securite reste inactive (actif=False) et suivi_correctif=False
            assert bool(cor[0]) is False
            assert bool(cor[1]) is False


def test_upgrade_coche_nature_existante_si_code_deja_present():
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    migration = _migration()
    with moteur.begin() as c:
        _setup_tables(c)
        c.execute(sa.text(
            "INSERT INTO ticket_natures (code, libelle, signale_securite, actif, ordre) "
            "VALUES ('correctif_securite', 'Correctif perso', 0, 1, 65)"
        ))
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            row = c.execute(sa.text(
                "SELECT libelle, signale_securite, suivi_correctif, actif "
                "FROM ticket_natures WHERE code = 'correctif_securite'"
            )).one()
            assert row[0] == "Correctif perso"
            assert bool(row[1]) is False
            assert bool(row[2]) is True
            assert bool(row[3]) is True


def test_upgrade_ne_touche_pas_nature_existante_desactivee():
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    migration = _migration()
    with moteur.begin() as c:
        _setup_tables(c)
        c.execute(sa.text(
            "INSERT INTO ticket_natures (code, libelle, signale_securite, actif, ordre) "
            "VALUES ('correctif_securite', 'Correctif inactif', 0, 0, 65)"
        ))
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            row = c.execute(sa.text(
                "SELECT signale_securite, suivi_correctif, actif "
                "FROM ticket_natures WHERE code = 'correctif_securite'"
            )).one()
            assert bool(row[0]) is False
            assert bool(row[1]) is False
            assert bool(row[2]) is False


def test_upgrade_ne_touche_pas_nature_existante_signale_securite():
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    migration = _migration()
    with moteur.begin() as c:
        _setup_tables(c)
        c.execute(sa.text(
            "INSERT INTO ticket_natures (code, libelle, signale_securite, actif, ordre) "
            "VALUES ('correctif_securite', 'Alerte secu perso', 1, 1, 65)"
        ))
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            row = c.execute(sa.text(
                "SELECT signale_securite, suivi_correctif, actif "
                "FROM ticket_natures WHERE code = 'correctif_securite'"
            )).one()
            assert bool(row[0]) is True
            assert bool(row[1]) is False
            assert bool(row[2]) is True


def _natures_avant_et_apres_retour_a_0046(preparation: str):
    """Monte en 0047, applique la preparation, puis redescend : natures, hors colonne de suivi, avant et apres le retour."""
    lire = sa.text("SELECT code, libelle, signale_securite, actif, ordre FROM ticket_natures")
    moteur = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    migration = _migration()
    with moteur.begin() as c:
        _setup_tables(c)
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
            c.execute(sa.text(preparation))
            avant = {n.code: n._asdict() for n in c.execute(lire)}
            migration.downgrade()
            return avant, {n.code: n._asdict() for n in c.execute(lire)}


def test_downgrade_desactive_toutes_les_natures_suivies_et_elles_seules():
    avant, apres = _natures_avant_et_apres_retour_a_0046(
        "INSERT INTO ticket_natures (code, libelle, signale_securite, suivi_correctif, actif, ordre) VALUES "
        "('zz_suivie_poste', 'Suivie poste', 0, 1, 1, 70), "
        "('zz_suivie_serveur', 'Suivie serveur', 0, 1, 1, 71), "
        "('zz_suivie_inactive', 'Suivie inactive', 0, 1, 0, 72), "
        "('zz_ordinaire_inactive', 'Ordinaire inactive', 0, 0, 0, 73), "
        "('zz_alerte', 'Alerte', 1, 0, 1, 74)"
    )
    desactivees = {"correctif_securite", "zz_suivie_poste", "zz_suivie_serveur"}
    assert all(avant[code]["actif"] for code in desactivees)
    assert apres == {code: {**n, "actif": 0} if code in desactivees else n for code, n in avant.items()}


def test_downgrade_desactive_correctif_securite_meme_decochee():
    # Le portail la cache par son code (est_nature_masquee_portail) : laissee active, elle serait publique en 0046.
    avant, apres = _natures_avant_et_apres_retour_a_0046(
        "UPDATE ticket_natures SET suivi_correctif = 0 WHERE code = 'correctif_securite'"
    )
    assert avant["correctif_securite"]["actif"]
    assert apres == {**avant, "correctif_securite": {**avant["correctif_securite"], "actif": 0}}


def test_downgrade_laisse_intacte_correctif_securite_signale_securite():
    avant, apres = _natures_avant_et_apres_retour_a_0046(
        "UPDATE ticket_natures SET suivi_correctif = 0, signale_securite = 1 WHERE code = 'correctif_securite'"
    )
    assert avant["correctif_securite"]["signale_securite"] and avant["correctif_securite"]["actif"]
    assert apres == avant


def test_modele_et_migration_alignes():
    assert TicketNature.__table__.c.suivi_correctif.nullable is False
    cols = set(TicketCorrectif.__table__.c.keys())
    attendues = {
        "ticket_id", "actif", "importance_choisie",
        "delai_court_jours", "delai_long_jours", "alerte_avant_jours", "echeance_le",
    }
    assert attendues.issubset(cols)
    index_names = {idx.name for idx in TicketCorrectif.__table__.indexes}
    assert "ix_ticket_correctifs_actif_echeance" in index_names
