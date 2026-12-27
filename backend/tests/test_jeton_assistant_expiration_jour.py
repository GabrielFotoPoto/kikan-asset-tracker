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

"""Echeance d'un jeton assistant autour de minuit (issue #542, T2).

Une seule reference pour le jour d'echeance : le jour de l'organisation (docname.jour_local, KIKAN_TIMEZONE, Europe/Paris par
defaut), comme les autres echeances (#489). Entre 22h/23h et minuit UTC, le jour de l'organisation a deja change : un jeton
dont l'echeance est "aujourd'hui" (UTC) est echu pour l'organisation, et ce partout pareil : controle d'une delegation,
liste des assistants, delegations en cours, authentification /v1 et indicateur "expire" de l'ecran.
Horloge figee, base SQLite en memoire, donnees fictives (comptes *.demo@exemple.test, jetons DEMO-ASSIST-*).
"""
import datetime
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from starlette.requests import Request
from sqlmodel import Session, SQLModel, create_engine

from app import apitoken, docname
from app.models import Account, ApiDelegation, ApiToken, Confirmation, RevokedToken, Role, Setting

# 23h30 UTC : 01h30 le lendemain a Paris en ete (UTC+2), 00h30 en hiver (UTC+1).
ETE = datetime.datetime(2026, 6, 15, 23, 30)
HIVER = datetime.datetime(2026, 1, 15, 23, 30)
# 21h30 UTC en ete : 23h30 le meme jour a Paris, le jour UTC et le jour Paris sont identiques.
AVANT_MINUIT_PARIS = datetime.datetime(2026, 6, 15, 21, 30)


@pytest.fixture
def confirmations(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")
    from app import confirmations as module
    return module


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, ApiToken.__table__, ApiDelegation.__table__,
                                                 Confirmation.__table__, RevokedToken.__table__, Setting.__table__])
    with Session(moteur) as s:
        yield s


def _figer(monkeypatch, confirmations, instant_utc: datetime.datetime) -> None:
    class _Horloge(datetime.datetime):
        @classmethod
        def utcnow(cls):
            return instant_utc

    monkeypatch.setattr(docname, "datetime", _Horloge)
    monkeypatch.setattr(confirmations, "utcnow", lambda: instant_utc)


def _compte(session) -> Account:
    compte = Account(username="rh.demo@exemple.test", role=Role.rh, hashed_password="x")
    session.add(compte)
    session.commit()
    return compte


def _assistant(session, nom: str, expire_le: datetime.date) -> ApiToken:
    jeton = ApiToken(nom=nom, prefixe="kik_t", token_hash=nom.ljust(64, "h"), source="demo", droits="users_lecture",
                     portee_globale=True, confirmation_requise=True, roles_delegants="rh", mode_strict=True,
                     expire_le=expire_le, actif=True)
    session.add(jeton)
    session.commit()
    return jeton


def _delegation(session, compte: Account, jeton: ApiToken) -> ApiDelegation:
    maintenant = datetime.datetime.utcnow()
    d = ApiDelegation(secret_hash="s".ljust(64, "0"), token_id=jeton.id, account_id=compte.id, jti="j" * 32,
                      token_epoch=compte.token_epoch, cree_le=maintenant, expire_le=maintenant + datetime.timedelta(hours=1))
    session.add(d)
    session.commit()
    return d


@pytest.mark.parametrize("instant, jour_utc, jour_organisation", [
    (ETE, datetime.date(2026, 6, 15), datetime.date(2026, 6, 16)),
    (HIVER, datetime.date(2026, 1, 15), datetime.date(2026, 1, 16)),
])
def test_un_jeton_echu_pour_l_organisation_est_ecarte_partout(monkeypatch, confirmations, session, instant, jour_utc,
                                                              jour_organisation):
    _figer(monkeypatch, confirmations, instant)
    compte = _compte(session)
    echu = _assistant(session, "DEMO-ASSIST-ECHU", jour_utc)             # echeance = jour UTC : deja passee a Paris
    valide = _assistant(session, "DEMO-ASSIST-VALIDE", jour_organisation)  # echeance = jour de l'organisation : valable
    _delegation(session, compte, echu)

    assert confirmations.jeton_assistant_utilisable(echu, compte) is False
    assert confirmations.jeton_assistant_utilisable(valide, compte) is True
    assert [a["nom"] for a in confirmations.assistants_disponibles(session, compte)] == ["DEMO-ASSIST-VALIDE"]
    assert confirmations.delegations_en_cours(session, compte) == []


def test_avant_minuit_a_paris_le_jeton_du_jour_reste_utilisable(monkeypatch, confirmations, session):
    _figer(monkeypatch, confirmations, AVANT_MINUIT_PARIS)
    compte = _compte(session)
    du_jour = _assistant(session, "DEMO-ASSIST-DU-JOUR", datetime.date(2026, 6, 15))
    _delegation(session, compte, du_jour)

    assert confirmations.jeton_assistant_utilisable(du_jour, compte) is True
    assert [a["nom"] for a in confirmations.assistants_disponibles(session, compte)] == ["DEMO-ASSIST-DU-JOUR"]
    assert len(confirmations.delegations_en_cours(session, compte)) == 1


def test_le_controle_d_authentification_suit_le_meme_jour(monkeypatch, confirmations, session):
    _figer(monkeypatch, confirmations, ETE)
    brut = apitoken.PREFIX + "demo-expiration-jour-" + secrets.token_hex(8)

    def appeler(expire_le: datetime.date):
        session.add(ApiToken(nom=f"DEMO-AUTH-{expire_le}", prefixe=brut[:8], token_hash=apitoken.digest(brut), source="demo",
                             droits="users_lecture", portee_globale=True, expire_le=expire_le, actif=True))
        session.commit()
        requete = Request({"type": "http", "method": "GET", "path": "/v1/users", "query_string": b"",
                           "headers": [(b"authorization", f"Bearer {brut}".encode())], "client": ("127.0.0.1", 1)})
        try:
            return apitoken.api_auth(requete, session, None)
        finally:
            session.rollback()
            session.exec(ApiToken.__table__.delete())
            session.commit()

    with pytest.raises(HTTPException) as refus:
        appeler(datetime.date(2026, 6, 15))                                  # echu pour l'organisation : 401, jamais 200
    assert refus.value.status_code == 401
    assert appeler(datetime.date(2026, 6, 16)) is not None                   # jour de l'organisation : accepte
