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

"""Mot de passe oublie ne sert qu'aux comptes du portail salarie : pour un compte informatique, rh ou lecture, ni mail ni
changement, meme reponse qu'un inconnu. L'informatique reinitialise ces comptes. Donnees fictives."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, HTTPException, Response
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import sso_policy
from app.auth import hash_password
from app.models import Account, EmployeeStatus, PasswordResetToken, Role, User
from app.routers import auth as comptes

pytestmark = pytest.mark.usefixtures("origine_implicite")

ADRESSE = "zz.oubli@exemple.test"
INCONNU = "zz.inconnu@exemple.test"
MOT_DE_PASSE = "Zz-essai-Passw0rd-2030"
NOUVEAU = "Zz-autre-Passw0rd-2030"
JETON = "j" * 40
ROLES = [Role.informatique, Role.rh, Role.lecture]

traces: list = []
attentes: list = []


class SansLimite:
    def retry_after(self, *a):
        return 0

    def fail(self, *a):
        pass

    def success(self, *a):
        pass


@pytest.fixture
def session(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    for limiteur in ("reset_limiter", "login_limiter"):   # partages en base PostgreSQL : sans objet ici
        monkeypatch.setattr(comptes, limiteur, SansLimite())
    monkeypatch.setattr(comptes, "_reset_disponible", lambda session: True)
    monkeypatch.setattr(comptes, "client_ip", lambda request: "192.0.2.1")
    monkeypatch.setattr(comptes, "audit", lambda acteur, action, **k: traces.append(action))
    for nom in ("audit_en_file", "audit_scelle"):   # trace dans la transaction : meme releve
        monkeypatch.setattr(comptes, nom, lambda session, acteur, action, **k: traces.append(action))
    monkeypatch.setattr(comptes.mailer, "public_url", lambda: "https://kikan.exemple.test")
    monkeypatch.setattr(comptes.time, "sleep", attentes.append)
    monkeypatch.setattr(sso_policy, "is_active", lambda session: False)
    traces.clear()
    attentes.clear()
    with Session(moteur) as s:
        yield s


def ajouter(session, objet):
    session.add(objet)
    session.commit()
    session.refresh(objet)
    return objet


def compte(session, nom="zz-cible", role=Role.informatique, **champs):
    champs.setdefault("email", ADRESSE)
    champs.setdefault("hashed_password", hash_password(MOT_DE_PASSE))
    return ajouter(session, Account(username=nom, role=role, **champs))


def portail(session):
    fiche = ajouter(session, User(nom="Essai", prenom="Portail", matricule="ZZ-TEST-1", email=ADRESSE,
                                  statut=EmployeeStatus.actif))
    return compte(session, "zz-portail", Role.demandeur, user_id=fiche.id)


def lien(session, a):
    ajouter(session, PasswordResetToken(account_id=a.id, token_hash=comptes._empreinte(JETON),
                                        expire_le=datetime.utcnow() + timedelta(hours=1)))


def requete():
    return SimpleNamespace(scope={})


def demander(session, identifiant):
    envois = BackgroundTasks()
    connus = [o for o in session.identity_map.values() if isinstance(o, (Account, User))]
    reponse = comptes.forgot_password(comptes.ForgotRequest(identifiant=identifiant), requete(), envois, session)
    session.add_all(connus)   # la route ferme la session : les objets que l'essai tient y sont raccroches
    return reponse, envois.tasks


def utiliser(session):
    return comptes.reset_password_with_token(comptes.ResetRequest(token=JETON, new_password=NOUVEAU), requete(), session)


def etat(session, a):
    a = session.get(Account, a.id, populate_existing=True)
    return (a.actif, a.email, a.sso_upn, a.hashed_password, a.token_epoch, a.role, a.must_change_password)


@pytest.mark.parametrize("secours", [False, True])
@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("saisie", ["zz-cible", ADRESSE.upper()])
def test_compte_a_role_sans_mail_meme_reponse_qu_un_inconnu(session, role, saisie, secours):
    cible = compte(session, role=role, secours=secours)
    avant = etat(session, cible)
    reponse, envois = demander(session, saisie)
    inconnu, _ = demander(session, INCONNU)
    assert envois == [] and reponse == inconnu
    assert etat(session, cible) == avant
    assert session.exec(select(PasswordResetToken)).all() == []
    assert traces == ["reset_demande_ignoree", "reset_demande_ignoree"]


@pytest.mark.parametrize("role", ROLES)
def test_compte_a_role_refuse_avant_toute_lecture_de_reglage(session, monkeypatch, role):
    def interdit(*a, **k):
        raise AssertionError("aucune lecture de reglage")

    compte(session, role=role)
    monkeypatch.setattr(comptes, "_reset_disponible", interdit)
    monkeypatch.setattr(sso_policy, "local_login_allowed", interdit)
    assert demander(session, "zz-cible")[1] == []


@pytest.mark.parametrize("role", ROLES)
def test_lien_emis_avant_la_mise_a_jour_refuse(session, role):
    cible = compte(session, role=role)
    lien(session, cible)
    avant = etat(session, cible)
    with pytest.raises(HTTPException) as refus:
        utiliser(session)
    assert refus.value.status_code == 400 and refus.value.detail.startswith("Lien invalide")
    assert etat(session, cible) == avant
    assert traces == ["reset_lien_refuse"]


def test_compte_du_portail_inchange(session):
    cible = portail(session)
    assert len(demander(session, "zz-portail")[1]) == 1
    assert len(session.exec(select(PasswordResetToken)).all()) == 1
    session.delete(session.exec(select(PasswordResetToken)).one())
    session.commit()
    lien(session, cible)
    ancien = cible.hashed_password
    utiliser(session)
    assert session.get(Account, cible.id, populate_existing=True).hashed_password != ancien


def test_meme_duree_minimale_pour_toutes_les_demandes(session, monkeypatch):
    """Inconnu, compte a role, compte du portail : la reponse attend le meme plancher."""
    monkeypatch.setattr(comptes.time, "monotonic", lambda: 100.0)
    compte(session, email="zz.role@exemple.test")
    portail(session)
    for saisie in (INCONNU, "zz-cible", "zz-portail"):
        demander(session, saisie)
    assert attentes == [comptes.FORGOT_DUREE_MIN_SEC] * 3


def test_l_informatique_reinitialise_toujours_un_compte_a_role(session):
    admin = compte(session, "zz-admin", email=None)
    cible = compte(session, role=Role.rh)
    nouveau = comptes.reset_password(cible.id, session, admin).mot_de_passe_provisoire
    assert comptes.verify_password(nouveau, session.get(Account, cible.id, populate_existing=True).hashed_password)


def test_compte_de_secours_se_connecte_toujours_sans_microsoft(session, monkeypatch):
    compte(session, "zz-secours", secours=True)
    monkeypatch.setattr(sso_policy, "is_active", lambda session: True)
    monkeypatch.setattr(comptes, "set_session_cookie", lambda *a: None)
    jeton = comptes.login(comptes.LoginRequest(username="zz-secours", password=MOT_DE_PASSE), None, Response(), session)
    assert jeton.username == "zz-secours"
