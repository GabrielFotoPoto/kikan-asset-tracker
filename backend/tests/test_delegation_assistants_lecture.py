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

"""Lecture personnelle des assistants et des delegations en cours (issue #486, PR 1, criteres 1, 2, 4 et 12).

Base SQLite en memoire : seules les regles de selection et la forme reduite des reponses sont verifiees ici ; les droits
d'acces HTTP (401, 404, jeton d'API) le sont dans tests/confirmation_check.py et tests/security_check.py (pile Docker).
Donnees fictives seulement (comptes *.demo@exemple.test, jetons DEMO-ASSIST-*).
"""
import datetime

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.docname import jour_local
from app.models import Account, ApiDelegation, AuditAttente, ApiToken, Confirmation, RevokedToken, Role, Setting, utcnow

AUJOURDHUI = jour_local()   # jour de Paris, comme le code (date.today() est en UTC : faux entre 23h et minuit UTC)


@pytest.fixture
def confirmations(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import confirmations as module
    return module


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, ApiToken.__table__, ApiDelegation.__table__,
                                                 Confirmation.__table__, RevokedToken.__table__, AuditAttente.__table__, Setting.__table__])
    with Session(moteur) as s:
        yield s


def _compte(session, nom: str, role: Role = Role.rh, **champs) -> Account:
    compte = Account(username=f"{nom}.demo@exemple.test", role=role, hashed_password="x", **champs)
    session.add(compte)
    session.commit()
    return compte


def _assistant(session, nom: str, roles: str = "rh", **champs) -> ApiToken:
    valeurs = dict(nom=nom, prefixe="kik_t", token_hash=f"{nom}".ljust(64, "h"), source="demo", droits="users_lecture",
                   portee_globale=True, confirmation_requise=True, roles_delegants=roles, mode_strict=True,
                   expire_le=AUJOURDHUI + datetime.timedelta(days=30), actif=True)
    valeurs.update(champs)
    jeton = ApiToken(**valeurs)
    session.add(jeton)
    session.commit()
    return jeton


def _delegation(session, compte: Account, jeton: ApiToken, *, minutes: int = 20, **champs) -> ApiDelegation:
    maintenant = utcnow()
    valeurs = dict(secret_hash=f"s{jeton.id}-{compte.id}-{minutes}".ljust(64, "0"), token_id=jeton.id, account_id=compte.id,
                   jti="j" * 32, token_epoch=compte.token_epoch, cree_le=maintenant,
                   expire_le=maintenant + datetime.timedelta(minutes=minutes))
    valeurs.update(champs)
    d = ApiDelegation(**valeurs)
    session.add(d)
    session.commit()
    return d


# --- Critere 1 : liste personnelle reduite a id et nom ---

def test_rh_ne_recoit_que_les_assistants_autorises_pour_son_role_avec_id_et_nom_seulement(confirmations, session):
    rh = _compte(session, "rh")
    autorise = _assistant(session, "DEMO-ASSIST-RH", roles="rh")
    _assistant(session, "DEMO-ASSIST-DSI", roles="informatique")
    assert confirmations.assistants_disponibles(session, rh) == [{"id": autorise.id, "nom": "DEMO-ASSIST-RH"}]


# --- Critere 2 : profil lecture ---

def test_lecture_ne_voit_que_les_assistants_qui_incluent_lecture(confirmations, session):
    lecture = _compte(session, "lecture", Role.lecture)
    voulu = _assistant(session, "DEMO-ASSIST-LEC", roles="rh,lecture")
    _assistant(session, "DEMO-ASSIST-RH", roles="rh")
    assert confirmations.assistants_disponibles(session, lecture) == [{"id": voulu.id, "nom": "DEMO-ASSIST-LEC"}]


def test_un_jeton_outil_n_est_jamais_propose(confirmations, session):
    rh = _compte(session, "rh")
    _assistant(session, "DEMO-OUTIL", roles="rh", confirmation_requise=False)
    assert confirmations.assistants_disponibles(session, rh) == []


# --- Critere 3 (cote service) : un role qui ne delegue pas, un compte desactive ---

def test_un_role_non_delegant_ou_un_compte_inactif_ne_recoit_rien(confirmations, session):
    _assistant(session, "DEMO-ASSIST-RH", roles="rh,demandeur")
    demandeur = _compte(session, "demandeur", Role.demandeur)
    inactif = _compte(session, "inactif", actif=False)
    assert confirmations.assistants_disponibles(session, demandeur) == []
    assert confirmations.assistants_disponibles(session, inactif) == []
    assert confirmations.delegations_en_cours(session, inactif) == []


# --- Critere 4 : revoque, desactive ou expire ---

@pytest.mark.parametrize("champs", [{"actif": False}, {"expire_le": AUJOURDHUI - datetime.timedelta(days=1)}],
                         ids=["revoque-ou-desactive", "expire"])
def test_un_jeton_inactif_ou_expire_disparait_de_la_liste(confirmations, session, champs):
    rh = _compte(session, "rh")
    _assistant(session, "DEMO-ASSIST-RH", **champs)
    assert confirmations.assistants_disponibles(session, rh) == []


def test_un_jeton_qui_expire_aujourdhui_reste_propose(confirmations, session, monkeypatch):
    # AUJOURDHUI date de l'import : la suite peut passer minuit (Paris) avant cet essai.
    monkeypatch.setattr(confirmations, "jour_local", lambda *_: AUJOURDHUI)
    rh = _compte(session, "rh")
    jeton = _assistant(session, "DEMO-ASSIST-RH", expire_le=AUJOURDHUI)
    assert confirmations.assistants_disponibles(session, rh) == [{"id": jeton.id, "nom": "DEMO-ASSIST-RH"}]


def test_a_23h30_utc_le_jour_est_celui_de_paris_pas_celui_d_utc(confirmations, session, monkeypatch):
    """Entre 23h et minuit UTC, Paris est deja le lendemain : un jeton qui expirait hier (a Paris) n'est plus propose."""
    monkeypatch.setattr(confirmations, "utcnow", lambda: datetime.datetime(2026, 7, 1, 23, 30))
    rh = _compte(session, "rh")
    _assistant(session, "DEMO-ASSIST-HIER", expire_le=datetime.date(2026, 7, 1))
    jeton = _assistant(session, "DEMO-ASSIST-AUJOURDHUI", expire_le=datetime.date(2026, 7, 2))
    assert confirmations.assistants_disponibles(session, rh) == [{"id": jeton.id, "nom": "DEMO-ASSIST-AUJOURDHUI"}]


def test_la_liste_est_triee_par_nom(confirmations, session):
    rh = _compte(session, "rh")
    _assistant(session, "DEMO-ASSIST-B")
    _assistant(session, "DEMO-ASSIST-A")
    assert [a["nom"] for a in confirmations.assistants_disponibles(session, rh)] == ["DEMO-ASSIST-A", "DEMO-ASSIST-B"]


# --- Critere 12 : delegations en cours, sans le secret ---

def test_delegation_en_cours_avec_assistant_et_heure_de_fin_sans_secret(confirmations, session):
    rh = _compte(session, "rh")
    jeton = _assistant(session, "DEMO-ASSIST-RH")
    d = _delegation(session, rh, jeton)
    vue = confirmations.delegations_en_cours(session, rh)
    assert vue == [{"id": d.id, "assistant": {"id": jeton.id, "nom": "DEMO-ASSIST-RH"}, "expire_le": d.expire_le}]
    assert d.secret_hash not in repr(vue)


def test_delegation_d_un_autre_compte_jamais_visible(confirmations, session):
    rh, autre = _compte(session, "rh"), _compte(session, "autre")
    _delegation(session, autre, _assistant(session, "DEMO-ASSIST-RH"))
    assert confirmations.delegations_en_cours(session, rh) == []


@pytest.mark.parametrize("fin", ["terminee", "expiree", "session_fermee", "mot_de_passe_change", "jeton_revoque",
                                 "assistant_plus_autorise"])
def test_delegation_finie_ou_coupee_n_est_plus_listee(confirmations, session, fin):
    rh = _compte(session, "rh")
    jeton = _assistant(session, "DEMO-ASSIST-RH")
    d = _delegation(session, rh, jeton)
    if fin == "terminee":
        d.terminee_le = utcnow()
    elif fin == "expiree":
        d.expire_le = utcnow() - datetime.timedelta(seconds=1)
    elif fin == "session_fermee":
        session.add(RevokedToken(jti=d.jti, expire_le=utcnow() + datetime.timedelta(hours=1)))
    elif fin == "mot_de_passe_change":
        rh.token_epoch += 1
        session.add(rh)
    elif fin == "jeton_revoque":
        jeton.actif = False
        session.add(jeton)
    else:
        jeton.roles_delegants = "informatique"
        session.add(jeton)
    session.add(d)
    session.commit()
    assert confirmations.delegations_en_cours(session, rh) == []
    assert confirmations.delegations_actives(session, rh) == 0


def test_le_compteur_et_la_liste_comptent_les_memes_delegations(confirmations, session):
    rh = _compte(session, "rh")
    _delegation(session, rh, _assistant(session, "DEMO-ASSIST-A"), minutes=10)
    _delegation(session, rh, _assistant(session, "DEMO-ASSIST-B"), minutes=25)
    liste = confirmations.delegations_en_cours(session, rh)
    assert [d["assistant"]["nom"] for d in liste] == ["DEMO-ASSIST-A", "DEMO-ASSIST-B"]
    assert confirmations.delegations_actives(session, rh) == len(liste) == 2


# --- Critere 17 (cote serveur) : le compteur dit combien d'assistants sont disponibles ---

def test_le_compteur_donne_le_nombre_d_assistants_disponibles_sans_les_nommer(confirmations, session, monkeypatch):
    monkeypatch.setattr(confirmations, "a_valider", lambda *_: [])   # la liste des demandes a ses propres tests
    rh = _compte(session, "rh")
    assert confirmations.compteur(session, rh) == {"en_attente": 0, "delegations_actives": 0, "assistants_disponibles": 0}
    _assistant(session, "DEMO-ASSIST-RH")
    _assistant(session, "DEMO-ASSIST-DSI", roles="informatique")
    assert confirmations.compteur(session, rh) == {"en_attente": 0, "delegations_actives": 0, "assistants_disponibles": 1}
