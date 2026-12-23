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

"""Migration 0044 : rattrapage des tickets deja qualifies (signale, incident, sans suite) qui portent encore une suspicion active
(phishing, vol), avec une entree d'audit chainee par ticket. Sans PostgreSQL (SQLite memoire) : la migration sur la vraie base est dans
tests/tickets_suspicion_check.py (section C14). Donnees fictives uniquement. ASCII strict."""
import importlib.util
import os
import pathlib
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
import sqlalchemy as sa  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, create_engine, select  # noqa: E402

import app  # noqa: E402
from app import audit_chaine, tickets  # noqa: E402
from app.models import AuditAncre, AuditLog, Setting  # noqa: E402

pytestmark = pytest.mark.usefixtures("origine_implicite")

# Les migrations sont a cote du paquet app (depot : backend/migrations ; image de l'API : /app/migrations), pas a cote des tests.
CHEMIN = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0044_suspicion_tickets_qualifies.py"


def charger_migration():
    spec = importlib.util.spec_from_file_location("migration_0044", CHEMIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def moteur():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AuditLog.__table__.create(moteur)
    AuditAncre.__table__.create(moteur)
    Setting.__table__.create(moteur)
    with moteur.begin() as c:
        c.execute(sa.text("CREATE TABLE tickets (id INTEGER PRIMARY KEY, reference VARCHAR(20), niveau_securite VARCHAR(16), "
                          "suspicion_securite VARCHAR(16), anonymise_le DATETIME)"))
        for ident, ref, niveau, suspicion in (
            (1, "TKT-ZZ-0001", "signale", "phishing"),
            (2, "TKT-ZZ-0002", "incident", "vol"),
            (3, "TKT-ZZ-0003", "sans_suite", "phishing"),
            (4, "TKT-ZZ-0004", "aucun", "phishing"),
            (5, "TKT-ZZ-0005", "signale", "ecartee"),
            (6, "TKT-ZZ-0006", "signale", "aucune"),
            (7, "TKT-ZZ-0007", "aucun", "ecartee"),
        ):
            c.execute(sa.text("INSERT INTO tickets (id, reference, niveau_securite, suspicion_securite) VALUES (:i, :r, :n, :s)"),
                      {"i": ident, "r": ref, "n": niveau, "s": suspicion})
    return moteur


def suspicions(moteur):
    with moteur.connect() as c:
        return dict(c.execute(sa.text("SELECT reference, suspicion_securite FROM tickets")).all())


def appliquer(moteur):
    migration = charger_migration()
    with moteur.begin() as c:
        return migration.rattraper(c)


def test_la_migration_suit_la_derniere_revision():
    migration = charger_migration()
    assert migration.revision == "0044" and migration.down_revision == "0043"
    assert len(list(CHEMIN.parent.glob("0044_*.py"))) == 1


def test_un_ticket_qualifie_perd_sa_suspicion_active_et_les_autres_restent(moteur):
    appliquer(moteur)
    apres = suspicions(moteur)
    assert apres["TKT-ZZ-0001"] == apres["TKT-ZZ-0002"] == apres["TKT-ZZ-0003"] == "aucune"
    assert apres["TKT-ZZ-0004"] == "phishing"  # pas qualifie : la suspicion attend sa decision
    assert apres["TKT-ZZ-0005"] == "ecartee" and apres["TKT-ZZ-0007"] == "ecartee"  # decision de l'informatique (#522)
    assert apres["TKT-ZZ-0006"] == "aucune"


def test_une_entree_d_audit_par_ticket_avec_l_ancienne_valeur_et_sans_donnee_personnelle(moteur):
    appliquer(moteur)
    with Session(moteur) as s:
        lignes = s.exec(select(AuditLog).order_by(AuditLog.id)).all()
    assert [(l.actor, l.action, l.target, l.detail) for l in lignes] == [
        ("systeme", "ticket_suspicion_effacee", "TKT-ZZ-0001", "suspicion=phishing->aucune"),
        ("systeme", "ticket_suspicion_effacee", "TKT-ZZ-0002", "suspicion=vol->aucune"),
        ("systeme", "ticket_suspicion_effacee", "TKT-ZZ-0003", "suspicion=phishing->aucune"),
    ]
    assert all(l.ip is None and l.status is None for l in lignes)
    assert lignes[0].detail == tickets.detail_suspicion_effacee("phishing", "aucune")  # meme format que la qualification et #530


def test_la_chaine_d_audit_reste_valide_apres_la_migration(moteur):
    with Session(moteur) as s:
        s.add(AuditLog(actor="admin", action="login_ok", detail="historique non chaine"))
        s.commit()
        audit_chaine.ecrire_entree(s, "admin", "POST /users", target="users/1", status=201)
        s.commit()
    appliquer(moteur)
    with Session(moteur) as s:
        rapport = audit_chaine.verifier_chaine(s)
        derniere = s.exec(select(AuditLog).order_by(AuditLog.id.desc())).first()
    assert rapport["statut"] == "ok", rapport
    assert rapport["total"] == 5 and rapport["chainees"] == 4 and rapport["non_chainees_avant"] == 1
    assert derniere.chaine_seq == 4 and derniere.chaine_empreinte


def test_la_chaine_demarre_aussi_sur_un_journal_sans_entree_chainee(moteur):
    appliquer(moteur)
    with Session(moteur) as s:
        rapport = audit_chaine.verifier_chaine(s)
    assert rapport["statut"] == "ok" and rapport["chainees"] == 3


def test_rejouer_la_migration_ne_trace_rien_de_plus(moteur):
    assert len(appliquer(moteur)) == 3
    assert appliquer(moteur) == []
    with Session(moteur) as s:
        assert len(s.exec(select(AuditLog)).all()) == 3


def test_le_retour_arriere_ne_supprime_aucune_ligne_ni_ne_remet_la_suspicion(moteur):
    appliquer(moteur)
    charger_migration().downgrade()
    with Session(moteur) as s:
        assert len(s.exec(select(AuditLog)).all()) == 3
    assert suspicions(moteur)["TKT-ZZ-0001"] == "aucune"
