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

"""Lot de comptes demandeurs : un conflit d'ecriture n'annule que son element (interblocage reel : tests/interblocage_409_check.py)."""
import asyncio
import json
import logging
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, FastAPI
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, select

from app.auth import get_current_account
from app.conflit_concurrence import CODE, MESSAGE
from app.db import get_session
from app.models import Account, PasswordResetToken, Role, User
from app.routers import portail

TOUCHE = 3  # rang, dans le lot de 6, du salarie dont l'ecriture est annulee


class _Orig(Exception):
    def __init__(self, pgcode):
        super().__init__("erreur fictive")
        self.pgcode = pgcode


def _erreur(pgcode):
    return OperationalError("ecriture fictive", {}, _Orig(pgcode))


@pytest.fixture
def lot(monkeypatch):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    journal = []
    monkeypatch.setattr(portail, "audit", lambda *args, **kwargs: journal.append((args, kwargs)))
    monkeypatch.setattr(portail.mailer, "load_config", lambda _s: SimpleNamespace(actif=True, pret=True))
    monkeypatch.setattr(portail.mailer, "public_url", lambda: "https://kikan.exemple.test")
    with Session(engine) as session:
        admin = Account(username="zz-admin", role=Role.informatique, hashed_password="x", actif=True)
        salaries = [User(nom=f"ZZ{i}", prenom="Demo", email=f"zz{i}@exemple.test") for i in range(1, 7)]
        session.add_all([admin, *salaries])
        session.commit()
        yield SimpleNamespace(session=session, admin=admin, ids=[u.id for u in salaries], journal=journal)


def _envoyer(lot, mode="mot_de_passe"):
    taches = BackgroundTasks()
    reponse = portail.provision_batch_demandeurs(
        portail.ProvisionBatchRequest(ids=lot.ids, mode=mode), taches, lot.session, lot.admin)
    return reponse, taches.tasks


def _annuler(lot, monkeypatch, etape, pgcode="40P01"):
    """La base annule l'ecriture du salarie TOUCHE, une seule fois, a l'envoi (flush) ou a la validation (commit)."""
    session, cible = lot.session, lot.ids[TOUCHE - 1]
    original = getattr(session, etape)
    fait, validations = [], []

    def annuler(*args, **kwargs):
        if etape == "flush":
            vise = any(isinstance(o, Account) and o.user_id == cible for o in session.new)
        else:
            validations.append(1)
            vise = len(validations) == TOUCHE
        if vise and not fait:
            fait.append(1)
            raise _erreur(pgcode)
        return original(*args, **kwargs)

    monkeypatch.setattr(session, etape, annuler)


def _comptes(lot):
    return sorted(c.user_id for c in lot.session.exec(select(Account).where(Account.role == Role.demandeur)).all())


@pytest.mark.parametrize("etape", ["flush", "commit"])
@pytest.mark.parametrize("pgcode", ["40P01", "40001"])
def test_un_conflit_ne_fait_perdre_aucun_mot_de_passe_et_le_second_envoi_complete(lot, monkeypatch, etape, pgcode):
    _annuler(lot, monkeypatch, etape, pgcode)
    reponse, _ = _envoyer(lot)
    cible = lot.ids[TOUCHE - 1]
    assert [c["user_id"] for c in reponse["crees"]] == [i for i in lot.ids if i != cible]
    assert all(c["mot_de_passe_provisoire"] for c in reponse["crees"])
    assert reponse["ignores"] == [{"user_id": cible, "raison": MESSAGE, "code": CODE}]
    assert cible not in _comptes(lot)

    second, _ = _envoyer(lot)
    assert [c["user_id"] for c in second["crees"]] == [cible]
    assert _comptes(lot) == sorted(lot.ids)


@pytest.mark.parametrize("etape", ["flush", "commit"])
def test_aucun_mail_ni_jeton_pour_le_compte_annule(lot, monkeypatch, etape):
    _annuler(lot, monkeypatch, etape)
    reponse, taches = _envoyer(lot, mode="lien")
    attendus = [f"zz{i}@exemple.test" for i in range(1, 7) if i != TOUCHE]
    assert [t.args[0] for t in taches] == attendus
    assert len(reponse["crees"]) == 5
    assert len(lot.session.exec(select(PasswordResetToken)).all()) == 5


def test_une_autre_erreur_de_base_reste_une_erreur(lot, monkeypatch):
    _annuler(lot, monkeypatch, "flush", pgcode="23505")
    with pytest.raises(OperationalError):
        _envoyer(lot)


@pytest.mark.parametrize("mode", ["mot_de_passe", "lien"])
def test_ni_mot_de_passe_ni_lien_dans_les_journaux(lot, monkeypatch, caplog, mode):
    _annuler(lot, monkeypatch, "commit")
    caplog.set_level(logging.DEBUG)
    reponse, taches = _envoyer(lot, mode=mode)
    secrets_emis = [c["mot_de_passe_provisoire"] for c in reponse["crees"] if "mot_de_passe_provisoire" in c]
    secrets_emis += [t.args[1] for t in taches] + [t.args[1].split("token=")[1] for t in taches]
    assert secrets_emis
    trace = caplog.text + repr(lot.journal)
    assert not [s for s in secrets_emis if s in trace]


def _appeler(app, corps):
    recu = []

    async def receive():
        return {"type": "http.request", "body": json.dumps(corps).encode(), "more_body": False}

    async def send(message):
        recu.append(message)

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": "/users/comptes-demandeurs-lot", "raw_path": b"/users/comptes-demandeurs-lot", "query_string": b"",
             "headers": [(b"content-type", b"application/json")], "server": ("testserver", 80), "client": ("127.0.0.1", 1)}
    asyncio.run(app(scope, receive, send))
    return recu[0]["status"], json.loads(b"".join(m.get("body", b"") for m in recu[1:]))


@pytest.mark.parametrize("role", [Role.rh, Role.lecture, Role.demandeur])
def test_sans_le_droit_reponse_inchangee_et_aucun_compte(lot, role):
    app = FastAPI()
    app.include_router(portail.router)
    app.dependency_overrides[get_session] = lambda: lot.session
    app.dependency_overrides[get_current_account] = lambda: Account(username="zz-autre", role=role, hashed_password="x")
    assert _appeler(app, {"ids": lot.ids}) == (403, {"detail": "Droits insuffisants"})
    assert _comptes(lot) == []


def _refus_unicite(contrainte, pgcode="23505"):
    orig = _Orig(pgcode)
    orig.diag = SimpleNamespace(constraint_name=contrainte)
    return IntegrityError("ecriture fictive", {}, orig)


def _refuser_a_lecriture(lot, monkeypatch, erreur):
    session, cible = lot.session, lot.ids[TOUCHE - 1]
    original = session.flush

    def flush(*args, **kwargs):
        if any(isinstance(o, Account) and o.user_id == cible for o in session.new):
            raise erreur
        return original(*args, **kwargs)

    monkeypatch.setattr(session, "flush", flush)


@pytest.mark.parametrize(("contrainte", "raison"), [
    ("uq_accounts_user_id", "Ce salari\u00e9 poss\u00e8de d\u00e9j\u00e0 un compte"),
    ("uq_accounts_username_lower", "Cet identifiant de connexion est d\u00e9j\u00e0 utilis\u00e9 par un autre compte"),
])
def test_un_compte_deja_cree_par_un_autre_envoi_ne_fait_perdre_aucun_mot_de_passe(lot, monkeypatch, contrainte, raison):
    _refuser_a_lecriture(lot, monkeypatch, _refus_unicite(contrainte))
    reponse, _ = _envoyer(lot)
    assert [c["user_id"] for c in reponse["crees"]] == [i for i in lot.ids if i != lot.ids[TOUCHE - 1]]
    assert reponse["ignores"] == [{"user_id": lot.ids[TOUCHE - 1], "raison": raison}]


@pytest.mark.parametrize(("contrainte", "pgcode"), [
    ("uq_accounts_sso_oid", "23505"), ("ix_password_reset_tokens_token_hash", "23505"), (None, "23505"),
    ("fk_accounts_user_id_users", "23503"),
])
def test_un_autre_refus_de_la_base_reste_une_erreur(lot, monkeypatch, contrainte, pgcode):
    _refuser_a_lecriture(lot, monkeypatch, _refus_unicite(contrainte, pgcode))
    with pytest.raises(IntegrityError):
        _envoyer(lot)


def test_le_lien_part_a_ladresse_du_compte_meme_si_la_fiche_change_apres_la_validation(lot, monkeypatch):
    valider = lot.session.commit

    def valider_puis_changer_les_fiches():
        valider()
        with Session(lot.session.get_bind()) as autre:
            for fiche in autre.exec(select(User)).all():
                fiche.email = f"nouvelle-{fiche.id}@exemple.test"
                autre.add(fiche)
            autre.commit()

    monkeypatch.setattr(lot.session, "commit", valider_puis_changer_les_fiches)
    lot.ids = lot.ids[:1]
    reponse, taches = _envoyer(lot, mode="lien")
    compte = lot.session.get(Account, reponse["crees"][0]["account_id"])
    assert [t.args[0] for t in taches] == [compte.email] == ["zz1@exemple.test"]
