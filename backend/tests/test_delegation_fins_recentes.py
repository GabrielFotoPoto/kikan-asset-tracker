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

"""Fins de delegation lisibles apres un rechargement (issue #546, critere 16 de #486).

Base SQLite en memoire : le motif de fin enregistre par le serveur, la fenetre de lecture et le cloisonnement par compte.
Les droits d'acces HTTP (401, 404 neutre du demandeur) sont dans tests/confirmation_check.py et tests/security_check.py.
Donnees fictives seulement (comptes *.demo@exemple.test, jetons DEMO-ASSIST-*).
"""
import datetime

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import durees_jetons_assistant
from app.models import Account, ApiDelegation, AuditAttente, AuditLog, ApiToken, Confirmation, RevokedToken, Role, Setting, utcnow

AUJOURDHUI = datetime.date.today()


@pytest.fixture
def confirmations(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import confirmations as module
    monkeypatch.setattr(module, "audit", lambda *a, **k: None)   # l'audit a ses propres tests
    return module


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, ApiToken.__table__, ApiDelegation.__table__,
                                                 Confirmation.__table__, RevokedToken.__table__, AuditAttente.__table__,
                                                 AuditLog.__table__, Setting.__table__])
    with Session(moteur) as s:
        yield s


def _compte(session, nom: str, role: Role = Role.rh, **champs) -> Account:
    compte = Account(username=f"{nom}.demo@exemple.test", role=role, hashed_password="x", **champs)
    session.add(compte)
    session.commit()
    return compte


def _assistant(session, nom: str, **champs) -> ApiToken:
    valeurs = dict(nom=nom, prefixe="kik_t", token_hash=f"{nom}".ljust(64, "h"), source="demo", droits="users_lecture",
                   portee_globale=True, confirmation_requise=True, roles_delegants="rh", mode_strict=True,
                   expire_le=AUJOURDHUI + datetime.timedelta(days=30), actif=True)
    valeurs.update(champs)
    jeton = ApiToken(**valeurs)
    session.add(jeton)
    session.commit()
    return jeton


def _delegation(session, compte: Account, jeton: ApiToken, *, minutes: int = 20, jti: str = "j" * 32) -> ApiDelegation:
    maintenant = utcnow()
    d = ApiDelegation(secret_hash=f"s{jeton.id}-{compte.id}-{minutes}-{jti[:3]}".ljust(64, "0"), token_id=jeton.id,
                      account_id=compte.id, jti=jti, token_epoch=compte.token_epoch, cree_le=maintenant,
                      expire_le=maintenant + datetime.timedelta(minutes=minutes))
    session.add(d)
    session.commit()
    return d


def _vieillir(session, d: ApiDelegation, minutes: int) -> None:
    """Recule toutes les heures de la delegation : comme si elle avait fini il y a `minutes` minutes."""
    decalage = datetime.timedelta(minutes=minutes)
    d.cree_le -= decalage
    d.expire_le -= decalage
    if d.terminee_le is not None:
        d.terminee_le -= decalage
    session.add(d)
    session.commit()


def _motifs(confirmations, session, compte) -> list[str]:
    return [f["motif"] for f in confirmations.fins_recentes(session, compte)]


# --- Motif de fin ---

def test_fin_demandee_par_la_personne_se_lit_terminee(confirmations, session):
    rh = _compte(session, "rh")
    jeton = _assistant(session, "DEMO-ASSIST-RH")
    d = _delegation(session, rh, jeton)
    confirmations.terminer_delegation(session, rh, d.id)
    assert confirmations.fins_recentes(session, rh) == [
        {"id": d.id, "assistant": {"id": jeton.id, "nom": "DEMO-ASSIST-RH"}, "motif": "terminee", "fin_le": d.terminee_le}]


def test_echeance_atteinte_se_lit_expiree_a_l_heure_de_fin(confirmations, session):
    rh = _compte(session, "rh")
    d = _delegation(session, rh, _assistant(session, "DEMO-ASSIST-RH"))
    _vieillir(session, d, 25)   # 20 minutes de delegation : finie depuis 5 minutes
    vue = confirmations.fins_recentes(session, rh)
    assert [(f["id"], f["motif"], f["fin_le"]) for f in vue] == [(d.id, "expiree", d.expire_le)]


def test_delegation_encore_en_cours_n_est_pas_une_fin(confirmations, session):
    rh = _compte(session, "rh")
    _delegation(session, rh, _assistant(session, "DEMO-ASSIST-RH"))
    assert confirmations.fins_recentes(session, rh) == []


@pytest.mark.parametrize("coupure", ["session_fermee", "mot_de_passe_change", "jeton_revoque", "compte_desactive"])
def test_coupure_par_kikan_se_lit_coupee(confirmations, session, coupure):
    rh = _compte(session, "rh")
    jeton = _assistant(session, "DEMO-ASSIST-RH")
    d = _delegation(session, rh, jeton)
    if coupure == "session_fermee":
        session.add(RevokedToken(jti=d.jti, expire_le=utcnow() + datetime.timedelta(hours=1)))
    elif coupure == "mot_de_passe_change":
        rh.token_epoch += 1
        session.add(rh)
    elif coupure == "jeton_revoque":
        jeton.actif = False
        session.add(jeton)
    else:
        rh.actif = False
        session.add(rh)
    session.commit()
    session.refresh(d)
    assert d.motif_fin == "coupee"
    if coupure != "compte_desactive":   # un compte desactive ne lit plus rien
        assert _motifs(confirmations, session, rh) == ["coupee"]


def test_la_delegation_remplacee_par_une_nouvelle_n_est_pas_annoncee_comme_fin(confirmations, session):
    rh = _compte(session, "rh")
    jeton = _assistant(session, "DEMO-ASSIST-RH")
    ancienne = _delegation(session, rh, jeton)
    nouvelle, _secret = confirmations.creer_delegation(session, rh, "k" * 32, utcnow() + datetime.timedelta(hours=1), jeton.id)
    session.refresh(ancienne)
    assert ancienne.terminee_le is not None and ancienne.motif_fin == "remplacee"
    assert confirmations.fins_recentes(session, rh) == []
    assert [d["id"] for d in confirmations.delegations_en_cours(session, rh)] == [nouvelle.id]


# --- Fenetre de lecture : quelques minutes seulement ---

def test_une_fin_plus_ancienne_que_la_fenetre_n_est_plus_lue(confirmations, session):
    rh = _compte(session, "rh")
    jeton = _assistant(session, "DEMO-ASSIST-RH")
    recente = _delegation(session, rh, jeton, minutes=20, jti="a" * 32)
    ancienne = _delegation(session, rh, jeton, minutes=21, jti="b" * 32)
    minutes = durees_jetons_assistant.BORNES["delegation_fin_visible_min"][0]
    _vieillir(session, recente, 20 + minutes - 1)
    _vieillir(session, ancienne, 21 + minutes + 1)
    assert [f["id"] for f in confirmations.fins_recentes(session, rh)] == [recente.id]


def test_la_fenetre_est_courte_et_la_plus_recente_vient_en_premier(confirmations, session):
    assert durees_jetons_assistant.BORNES["delegation_fin_visible_min"][0] <= 15
    rh = _compte(session, "rh")
    premiere = _delegation(session, rh, _assistant(session, "DEMO-ASSIST-A"), minutes=20)
    seconde = _delegation(session, rh, _assistant(session, "DEMO-ASSIST-B"), minutes=20, jti="b" * 32)
    _vieillir(session, premiere, 28)
    _vieillir(session, seconde, 22)
    assert [f["id"] for f in confirmations.fins_recentes(session, rh)] == [seconde.id, premiere.id]


# --- Cloisonnement et minimisation ---

def test_la_fin_d_un_autre_compte_n_est_jamais_lue(confirmations, session):
    rh, autre = _compte(session, "rh"), _compte(session, "autre")
    d = _delegation(session, autre, _assistant(session, "DEMO-ASSIST-RH"))
    confirmations.terminer_delegation(session, autre, d.id)
    assert confirmations.fins_recentes(session, rh) == []
    assert _motifs(confirmations, session, autre) == ["terminee"]


def test_un_compte_desactive_ne_lit_aucune_fin(confirmations, session):
    inactif = _compte(session, "inactif", actif=False)
    d = _delegation(session, inactif, _assistant(session, "DEMO-ASSIST-RH"))
    confirmations.terminer_delegation(session, inactif, d.id)
    assert confirmations.fins_recentes(session, inactif) == []


def test_la_vue_ne_contient_ni_secret_ni_empreinte_ni_session(confirmations, session):
    rh = _compte(session, "rh")
    d = _delegation(session, rh, _assistant(session, "DEMO-ASSIST-RH"))
    confirmations.terminer_delegation(session, rh, d.id)
    vue = confirmations.fins_recentes(session, rh)
    assert set(vue[0]) == {"id", "assistant", "motif", "fin_le"}
    assert set(vue[0]["assistant"]) == {"id", "nom"}
    assert d.secret_hash not in repr(vue) and d.jti not in repr(vue)


def test_une_delegation_terminee_avant_ce_changement_sans_motif_reste_lue_comme_coupee(confirmations, session):
    """Lignes ecrites avant la colonne motif_fin : sans motif connu, la lecture la plus prudente (la personne n'a pas choisi)."""
    rh = _compte(session, "rh")
    d = _delegation(session, rh, _assistant(session, "DEMO-ASSIST-RH"))
    d.terminee_le = utcnow()
    session.add(d)
    session.commit()
    assert _motifs(confirmations, session, rh) == ["coupee"]


def test_une_coupure_apres_l_echeance_reste_une_echeance(confirmations, session):
    rh = _compte(session, "rh")
    d = _delegation(session, rh, _assistant(session, "DEMO-ASSIST-RH"))
    _vieillir(session, d, 22)   # finie depuis 2 minutes
    session.add(RevokedToken(jti=d.jti, expire_le=utcnow() + datetime.timedelta(hours=1)))   # puis la session se ferme
    session.commit()
    session.refresh(d)
    vue = confirmations.fins_recentes(session, rh)
    assert [(f["motif"], f["fin_le"]) for f in vue] == [("expiree", d.expire_le)]


def test_une_echeance_ancienne_puis_une_coupure_n_est_plus_une_fin_recente(confirmations, session):
    """Echue depuis 8 h, la delegation est terminee par une deconnexion : la ligne est recente, la fin ne l'est pas."""
    rh = _compte(session, "rh")
    d = _delegation(session, rh, _assistant(session, "DEMO-ASSIST-RH"))
    _vieillir(session, d, 8 * 60)
    session.add(RevokedToken(jti=d.jti, expire_le=utcnow() + datetime.timedelta(hours=1)))
    session.commit()
    session.refresh(d)
    assert d.terminee_le is not None and d.motif_fin == "expiree"
    assert confirmations.fins_recentes(session, rh) == []


def test_une_echeance_recente_puis_une_nouvelle_delegation_ne_laisse_pas_de_fin(confirmations, session):
    rh = _compte(session, "rh")
    jeton = _assistant(session, "DEMO-ASSIST-RH")
    d = _delegation(session, rh, jeton)
    _vieillir(session, d, 22)
    confirmations.creer_delegation(session, rh, "k" * 32, utcnow() + datetime.timedelta(hours=1), jeton.id)
    session.refresh(d)
    assert d.motif_fin == "remplacee"
    assert confirmations.fins_recentes(session, rh) == []
