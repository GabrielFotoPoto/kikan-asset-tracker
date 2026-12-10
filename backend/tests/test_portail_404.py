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

"""Portail salarie : une route hors de la liste blanche repond 404 (comme une route inconnue), et ce refus reste
journalise et plafonne comme l'etait le 403. Les roles agents gardent leurs reponses.

La garde est appelee directement (base SQLite en memoire) et le middleware d'audit avec une requete simulee, comme
test_session_prolongation.py et test_securite_durcissements.py. Donnees fictives uniquement."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, RevokedToken, Role

ROUTES_RESERVEES = (
    ("GET", "/tickets/compteurs"),
    ("GET", "/accueil"),
    ("DELETE", "/tickets/{ticket_id}/securite/suspicion"),
    ("GET", "/users"),
)


@pytest.fixture
def auth(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import auth as module
    monkeypatch.setattr(module, "_ttl_minutes", lambda: 240)
    return module


@pytest.fixture
def base():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, RevokedToken.__table__])
    with Session(moteur) as s:
        for role in Role:
            s.add(Account(username=f"zz-test-{role.value}", hashed_password="x", role=role))
        s.commit()
    return moteur


def _requete(methode, gabarit):
    chemin = gabarit.replace("{ticket_id}", "7")
    scope = {"type": "http", "method": methode, "path": chemin, "raw_path": chemin.encode("ascii"), "query_string": b"",
             "headers": [], "client": ("127.0.0.1", 12345), "scheme": "http", "server": ("testserver", 80),
             "route": SimpleNamespace(path=gabarit)}
    return Request(scope)


def _appeler(auth, base, role, methode, gabarit, avec_jeton=True):
    """Resultat de get_current_account pour le role donne sur la route (gabarit FastAPI) : (compte ou exception, requete)."""
    requete = _requete(methode, gabarit)
    jeton = auth.create_access_token(f"zz-test-{role.value}", role.value, epoch=0)
    cred = HTTPAuthorizationCredentials(scheme="Bearer", credentials=jeton) if avec_jeton else None
    with Session(base) as s:
        try:
            return auth.get_current_account(requete, cred, s), requete
        except HTTPException as exc:
            return exc, requete


@pytest.mark.parametrize("methode,gabarit", ROUTES_RESERVEES)
def test_salarie_hors_liste_blanche_recoit_404_comme_une_route_inconnue(auth, base, methode, gabarit):
    """Critere 1 : meme statut et meme corps ({"detail": "Not Found"}) que le routeur pour une route inconnue."""
    resultat, _ = _appeler(auth, base, Role.demandeur, methode, gabarit)
    assert isinstance(resultat, HTTPException)
    assert resultat.status_code == 404
    assert resultat.detail == "Not Found"
    assert not resultat.headers


@pytest.mark.parametrize("methode,gabarit", ROUTES_RESERVEES)
def test_refus_du_salarie_porte_le_marqueur_d_audit(auth, base, methode, gabarit):
    """Critere 3 : le refus est signale au middleware d'audit, qui ne journalise plus que 401 et 403."""
    _, requete = _appeler(auth, base, Role.demandeur, methode, gabarit)
    assert requete.scope.get(auth.SCOPE_REFUS_PORTAIL) is True


def test_liste_blanche_du_salarie_inchangee(auth, base):
    """Critere 4 : toute route de la liste blanche passe la garde du portail, sans marqueur."""
    assert len(auth.ALLOWED_FOR_DEMANDEUR) == 15
    for gabarit in sorted(auth.ALLOWED_FOR_DEMANDEUR):
        resultat, requete = _appeler(auth, base, Role.demandeur, "GET", gabarit)
        assert isinstance(resultat, Account) and resultat.role == Role.demandeur, gabarit
        assert auth.SCOPE_REFUS_PORTAIL not in requete.scope, gabarit


@pytest.mark.parametrize("role", [Role.rh, Role.lecture, Role.informatique])
@pytest.mark.parametrize("methode,gabarit", ROUTES_RESERVEES)
def test_roles_agents_passent_la_garde_du_portail_sans_marqueur(auth, base, role, methode, gabarit):
    """Criteres 5 a 7 : la regle du portail ne concerne que le role demandeur."""
    resultat, requete = _appeler(auth, base, role, methode, gabarit)
    assert isinstance(resultat, Account) and resultat.role == role
    assert auth.SCOPE_REFUS_PORTAIL not in requete.scope


@pytest.mark.parametrize("role", [Role.rh, Role.lecture])
def test_rh_et_lecture_gardent_le_403_de_la_garde_de_role(auth, base, role):
    """Critere 5 et 6 : RH et lecture restent en 403 (refus de role journalise par le statut), jamais 404."""
    compte, _ = _appeler(auth, base, role, "DELETE", "/tickets/{ticket_id}/securite/suspicion")
    with pytest.raises(HTTPException) as exc:
        auth.require_roles("informatique")(compte)
    assert exc.value.status_code == 403


def test_non_authentifie_reste_en_401(auth, base):
    """Critere 9 : sans jeton, 401 avec WWW-Authenticate, avant toute regle du portail."""
    resultat, requete = _appeler(auth, base, Role.demandeur, "GET", "/tickets/compteurs", avec_jeton=False)
    assert isinstance(resultat, HTTPException) and resultat.status_code == 401
    assert resultat.headers == {"WWW-Authenticate": "Bearer"}
    assert auth.SCOPE_REFUS_PORTAIL not in requete.scope


def test_mot_de_passe_provisoire_reste_en_403(auth, base):
    """Critere 10 : un salarie au mot de passe provisoire a 403 hors /auth/me et /auth/change-password."""
    with Session(base) as s:
        compte = s.exec(select(Account).where(Account.username == "zz-test-demandeur")).one()
        compte.must_change_password = True
        s.add(compte)
        s.commit()
    resultat, _ = _appeler(auth, base, Role.demandeur, "GET", "/tickets/compteurs")
    assert isinstance(resultat, HTTPException) and resultat.status_code == 403


# --- Journal d'audit : le 404 du salarie est journalise et plafonne comme l'etait le 403 ---

@pytest.fixture
def main_mod(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import main as module
    evenements = []
    monkeypatch.setattr(module, "audit", lambda *a, **k: evenements.append((a, k)))
    monkeypatch.setattr(module, "_denied", module.LoginLimiter(max_per_account=60, max_per_ip=10**9, window=60))
    module.evenements_test = evenements
    return module


def _passer_par_le_middleware(main_mod, statut, marquer):
    from app.auth import SCOPE_REFUS_PORTAIL
    requete = _requete("GET", "/tickets/compteurs")

    async def _suite(req):
        if marquer:
            req.scope[SCOPE_REFUS_PORTAIL] = True
        return Response(content=b"{}", status_code=statut)

    return asyncio.run(main_mod.audit_and_headers(requete, _suite))


def test_404_du_portail_est_journalise_avec_son_statut(main_mod):
    """Critere 3 : une ligne d'audit, statut 404, action = methode et chemin."""
    reponse = _passer_par_le_middleware(main_mod, 404, marquer=True)
    assert reponse.status_code == 404
    assert len(main_mod.evenements_test) == 1
    (acteur, action), details = main_mod.evenements_test[0]
    assert action == "GET /tickets/compteurs" and details["status"] == 404


def test_404_ordinaire_n_est_pas_journalise(main_mod):
    """Une route inconnue ou une ressource introuvable (404 sans marqueur) ne remplit pas le journal."""
    _passer_par_le_middleware(main_mod, 404, marquer=False)
    assert main_mod.evenements_test == []


def test_403_et_401_restent_journalises(main_mod):
    _passer_par_le_middleware(main_mod, 403, marquer=False)
    _passer_par_le_middleware(main_mod, 401, marquer=False)
    assert [d["status"] for _, d in main_mod.evenements_test] == [403, 401]


def test_refus_du_portail_plafonnes_comme_les_autres_refus(main_mod):
    """Critere 3 : au plus 60 entrees par minute et par couple (adresse, appelant), comme pour un 403."""
    for _ in range(80):
        _passer_par_le_middleware(main_mod, 404, marquer=True)
    assert len(main_mod.evenements_test) == 60
