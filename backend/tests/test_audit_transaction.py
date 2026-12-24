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

"""Trace dans la transaction de l'action (app/audit.py) et arret du lot de comptes du portail au premier refus du journal. Le
journal reellement bloque et les routes sont couverts par tests/audit_transaction_check.py."""
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import BackgroundTasks  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import audit, audit_attente  # noqa: E402
from app.models import Account, AuditAttente, Role, User  # noqa: E402
from app.routers import portail, sso  # noqa: E402


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as s:
        yield s


def test_entree_en_file_annulee_avec_la_transaction(session):
    audit.audit_en_file(session, "zz-test", "zz_action")
    session.rollback()
    audit.audit_en_file(session, "zz-test", "zz_validee")
    session.commit()
    assert [ligne.action for ligne in session.exec(select(AuditAttente))] == ["zz_validee"]


class Refus(Exception):
    pgcode = audit_attente.VERROU_REFUSE


class Panne(Exception):
    pgcode = "08006"


@pytest.mark.parametrize("erreur, attendue", [(Refus(), audit.JournalOccupe), (Panne(), OperationalError)],
                         ids=["verrou refuse : 503", "autre erreur : inchangee"])
def test_trace_scellee_refusee(session, monkeypatch, erreur, attendue):
    def refuser(*args, **kwargs):
        raise OperationalError("zz", {}, erreur)

    monkeypatch.setattr(audit, "ecrire_dans_session", refuser)
    monkeypatch.setattr(audit_attente, "_direct_jusqu_a", 0.0)
    with pytest.raises(attendue):
        audit.audit_scelle(session, "zz-test", "zz_action")


class SessionPostgres:
    """Releve, dans l'ordre, ce que la trace scellee demande a la base."""

    def __init__(self):
        self.releve = []

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

    def flush(self):
        self.releve.append("flush")

    def begin_nested(self):
        return SimpleNamespace(commit=lambda: None)

    def execute(self, requete, parametres):
        self.releve.append(parametres["delai"])


@pytest.mark.parametrize("direct_jusqu_a, delai", [(0.0, "2000ms"), (float("inf"), "100ms")],
                         ids=["journal libre : 2 s", "refus recent : 100 ms"])
def test_trace_scellee_attente_bornee_apres_les_ecritures(monkeypatch, direct_jusqu_a, delai):
    session = SessionPostgres()
    monkeypatch.setattr(audit, "ecrire_dans_session", lambda s, *a, **k: s.releve.append("chaine"))
    monkeypatch.setattr(audit_attente, "_direct_jusqu_a", direct_jusqu_a)
    audit.audit_scelle(session, "zz-test", "zz_action")
    assert session.releve == ["flush", delai, "chaine"]


def test_trace_scellee_refusee_ouvre_le_passage_direct(session, monkeypatch):
    def refuser(*args, **kwargs):
        raise OperationalError("zz", {}, Refus())

    monkeypatch.setattr(audit, "ecrire_dans_session", refuser)
    monkeypatch.setattr(audit_attente, "_direct_jusqu_a", 0.0)
    with pytest.raises(audit.JournalOccupe):
        audit.audit_scelle(session, "zz-test", "zz_action")
    assert audit_attente.passage_direct()


def test_lien_du_portail_jamais_programme_avant_la_validation(session, monkeypatch):
    fiche = User(id=1, matricule="ZZ-TEST-1", nom="ZZ", prenom="Test", email="zz.lien@exemple.test")
    session.add(fiche)
    session.commit()
    monkeypatch.setattr(portail.mailer, "load_config", lambda session: SimpleNamespace(actif=True, pret=True))
    monkeypatch.setattr(portail.mailer, "public_url", lambda: "https://kikan.exemple.test")
    monkeypatch.setattr(portail, "_activation_heures", lambda session: 24)
    monkeypatch.setattr(portail, "audit_scelle", lambda *a, **k: None)
    envois = BackgroundTasks()

    def refuser():
        raise RuntimeError("validation refusee")

    monkeypatch.setattr(session, "commit", refuser)
    admin = Account(id=9, username="zz-admin", role=Role.informatique, hashed_password="x")
    with pytest.raises(RuntimeError):
        portail._creer_compte_demandeur(session, admin, fiche, "lien", envois)
    assert envois.tasks == []


@pytest.mark.parametrize("role", [Role.rh])
def test_compte_cree_par_microsoft_365_trace_dans_sa_transaction(session, role):
    claims = {"oid": "zz-oid", "preferred_username": "zz.sso@exemple.test"}
    sso._resolve_account(session, claims, role, {"creation_auto": True})
    sso._resolve_account(session, claims, Role.lecture, {"creation_auto": True})
    session.rollback()   # deja valide : la trace l'est avec le compte
    assert [ligne.action for ligne in session.exec(select(AuditAttente).order_by(AuditAttente.id))] == [
        "sso_compte_cree", "sso_role_modifie"]


@pytest.mark.parametrize("refus_au_rang", [1, 2], ids=["des le premier : 503", "au deuxieme : le premier est rendu"])
def test_lot_de_comptes_arrete_au_premier_refus(session, monkeypatch, refus_au_rang):
    for i in (1, 2, 3):
        session.add(User(id=i, matricule=f"ZZ-TEST-{i}", nom="ZZ", prenom="Test"))
    session.commit()
    appels = []

    def creer(session, admin, user, mode, background):
        appels.append(user.id)
        if len(appels) == refus_au_rang:
            raise audit.JournalOccupe()
        return {"user_id": user.id}

    monkeypatch.setattr(portail, "_creer_compte_demandeur", creer)
    monkeypatch.setattr(portail, "_verifier_creation_locale_autorisee", lambda session: None)
    lot = portail.ProvisionBatchRequest(ids=[1, 2, 3])
    if refus_au_rang == 1:
        with pytest.raises(audit.JournalOccupe):
            portail.provision_batch_demandeurs(lot, None, session, None)
    else:
        rendu = portail.provision_batch_demandeurs(lot, None, session, None)
        assert rendu["crees"] == [{"user_id": 1}]
        assert [(i["user_id"], i["code"]) for i in rendu["ignores"]] == [(2, "journal_occupe"), (3, "journal_occupe")]
    assert appels == [1, 2][:refus_au_rang]
