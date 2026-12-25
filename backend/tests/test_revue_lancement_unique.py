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

"""Un seul lancement de revue des acces a la fois : ecran et clic /v1 partagent depot_verrou.revue_lancement_unique."""
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import confirmation_regles as regles
from app import confirmations, depot_verrou, revue_acces, revues_rgpd_actions


def _verrou(pris, journal=None):
    @contextmanager
    def faux():
        if journal is not None:
            journal.append("verrou_entre")
        try:
            yield pris
        finally:
            if journal is not None:
                journal.append("verrou_sort")

    return faux


class _FausseSession:
    def __init__(self, token, delegation, journal=None):
        self._token = token
        self._delegation = delegation
        self.info = {}
        self.ajouts = []
        self.journal = journal if journal is not None else []

    def get(self, modele, _ident):
        if modele is confirmations.ApiToken:
            return self._token
        if modele is confirmations.ApiDelegation:
            return self._delegation
        return None

    def add(self, obj):
        self.ajouts.append(obj)

    def commit(self):
        self.journal.append("commit")

    def in_transaction(self):
        return True

    def get_nested_transaction(self):
        return None


class _SessionEcran:
    def __init__(self, journal):
        self.journal = journal
        self.ajouts = []
        self.info = {}

    def add(self, obj):
        self.ajouts.append(obj)
        self.journal.append(f"add:{obj.action}")

    def commit(self):
        self.journal.append("commit")

    def refresh(self, _obj):
        self.journal.append("refresh")

    def flush(self):
        pass

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    def begin_nested(self):
        return SimpleNamespace(commit=lambda: None)


def _contexte_confirmation():
    maintenant = confirmations.utcnow()
    operation = f"{regles.revues_rgpd.REVUE_CREATION}.lancer"
    cible = "revues"
    contenu = {"titre": "Revue des acces du 01/12/2026", "entite_ids": [], "application_ids": []}
    version = "1.24.0"
    empreinte = regles.empreinte(operation, cible, contenu, version)
    account = SimpleNamespace(id=1, username="it_test", role="informatique")
    token = SimpleNamespace(id=2, nom="assistant_test", droits=regles.revues_rgpd.DROIT_REVUES, roles_delegants="informatique")
    delegation = SimpleNamespace(id=3, token_id=2, account_id=1, jti="jti-test")
    conf = SimpleNamespace(
        id="conf-test",
        token_id=2,
        delegation_id=3,
        account_id=1,
        jti="jti-test",
        operation=operation,
        cible=cible,
        contenu=contenu,
        version_contrat=version,
        empreinte=empreinte,
        statut="en_attente",
        motif=None,
        resultat="cree",
        reference=None,
        objet_id=None,
        cree_le=maintenant,
        expire_le=maintenant + timedelta(minutes=5),
        termine_le=None,
    )
    clic = confirmations.Clic(account=account, jti="jti-test", empreinte=empreinte, ip="127.0.0.1")
    return account, token, delegation, conf, clic


def test_un_seul_mecanisme_pour_ecran_et_v1(monkeypatch):
    sentinelle = object()
    monkeypatch.setattr(depot_verrou, "revue_lancement_unique", lambda: sentinelle)
    assert revue_acces.depot_verrou is depot_verrou and revues_rgpd_actions.depot_verrou is depot_verrou
    assert confirmations._verrou_du_clic(regles.revues_rgpd.REVUE_CREATION) is sentinelle


@pytest.mark.parametrize("genre", [regles.revues_rgpd.REVUE_PERIODE, regles.revues_rgpd.RGPD_CONSERVATION, "asset_creation"])
def test_autres_genres_sans_verrou_de_clic(genre):
    with confirmations._verrou_du_clic(genre) as seul:
        assert seul is True


def test_cle_propre_au_lancement():
    autres = {depot_verrou.VERROU_DEPOT, depot_verrou.VERROU_SYNCHRO_GLPI, revues_rgpd_actions.VERROU}
    assert depot_verrou.VERROU_LANCEMENT_REVUE not in autres


def test_message_neutre_ecran():
    assert "revue" in depot_verrou.REVUE_LANCEMENT_EN_COURS and "/" not in depot_verrou.REVUE_LANCEMENT_EN_COURS


def test_ecran_refuse_sans_attendre_si_verrou_pris(monkeypatch):
    appels = []
    traces = []
    monkeypatch.setattr(revue_acces.depot_verrou, "revue_lancement_unique", _verrou(False))
    monkeypatch.setattr(revue_acces, "_creer_dans_session", lambda *_a, **_k: appels.append("creer"))
    session = _SessionEcran([])
    account = SimpleNamespace(username="it_test")
    with pytest.raises(HTTPException) as exc:
        revue_acces.creer(session, account, "Revue", None, [], [])
    assert exc.value.status_code == 409
    assert exc.value.detail == depot_verrou.REVUE_LANCEMENT_EN_COURS
    assert appels == [] and session.ajouts == [] and session.journal == []


def test_ecran_rend_verrou_et_ne_trace_pas_sur_exception(monkeypatch):
    journal = []

    def echec(*_a, **_k):
        journal.append("creer")
        raise RuntimeError("panne simulee")

    monkeypatch.setattr(revue_acces.depot_verrou, "revue_lancement_unique", _verrou(True, journal))
    monkeypatch.setattr(revue_acces, "_creer_dans_session", echec)
    session = _SessionEcran(journal)
    account = SimpleNamespace(username="it_test")
    with pytest.raises(RuntimeError, match="panne simulee"):
        revue_acces.creer(session, account, "Revue", None, [], [])
    assert journal == ["verrou_entre", "creer", "verrou_sort"]
    assert session.ajouts == []


def test_ecran_trace_dans_la_transaction_de_creation_sous_verrou(monkeypatch):
    journal = []
    revue = SimpleNamespace(id=42)
    monkeypatch.setattr(revue_acces.depot_verrou, "revue_lancement_unique", _verrou(True, journal))
    monkeypatch.setattr(revue_acces, "_creer_dans_session", lambda *_a, **_k: (revue, 3))
    session = _SessionEcran(journal)
    account = SimpleNamespace(username="it_test")
    assert revue_acces.creer(session, account, "Revue", None, [], []) is revue
    assert journal == ["verrou_entre", "add:revue_lancee", "commit", "verrou_sort", "refresh"]
    trace = session.ajouts[0]
    assert (trace.actor, trace.target, trace.detail) == ("it_test", "revue/42", "3 acces a revoir")


def test_v1_commit_false_laisse_verrou_a_confirmations(monkeypatch):
    journal = []
    revue = SimpleNamespace(id=42)
    monkeypatch.setattr(revue_acces.depot_verrou, "revue_lancement_unique", _verrou(False, journal))
    monkeypatch.setattr(revue_acces, "_creer_dans_session", lambda *_a, **_k: (revue, 3))
    session = _SessionEcran(journal)
    account = SimpleNamespace(username="it_test")
    assert revue_acces.creer(session, account, "Revue", None, [], [], commit=False) is revue
    assert journal == [] and session.ajouts == []


def test_clic_v1_refuse_409_situation_modifiee_si_verrou_pris(monkeypatch):
    journal = []
    traces = []
    execs = []
    account, token, delegation, conf, clic = _contexte_confirmation()
    session = _FausseSession(token, delegation, journal)
    monkeypatch.setattr(confirmations, "_de_ce_compte", lambda *_a, **_k: conf)
    monkeypatch.setattr(confirmations, "jeton_assistant_utilisable", lambda *_a, **_k: True)
    monkeypatch.setattr(confirmations, "delegation_active", lambda *_a, **_k: True)
    monkeypatch.setattr(depot_verrou, "revue_lancement_unique", _verrou(False, journal))
    monkeypatch.setattr(confirmations, "_executer", lambda *_a, **_k: execs.append("exec"))
    monkeypatch.setattr(confirmations, "audit", lambda *_a, **_k: traces.append(_a))

    with pytest.raises(HTTPException) as exc:
        confirmations.valider(session, conf.id, clic)

    assert exc.value.status_code == 409
    assert conf.statut == "annulee" and conf.motif == "situation_modifiee"
    assert execs == [] and traces == []
    assert journal == ["verrou_entre", "commit", "verrou_sort"]


def test_clic_v1_tient_le_verrou_jusqu_apres_commit(monkeypatch):
    journal = []
    traces = []
    account, token, delegation, conf, clic = _contexte_confirmation()
    session = _FausseSession(token, delegation, journal)
    monkeypatch.setattr(confirmations, "_de_ce_compte", lambda *_a, **_k: conf)
    monkeypatch.setattr(confirmations, "jeton_assistant_utilisable", lambda *_a, **_k: True)
    monkeypatch.setattr(confirmations, "delegation_active", lambda *_a, **_k: True)
    monkeypatch.setattr(depot_verrou, "revue_lancement_unique", _verrou(True, journal))

    def faux_executer(*_a, **_k):
        journal.append("executer")
        return {"resultat": "cree", "id": 77, "traces": []}

    monkeypatch.setattr(confirmations, "_executer", faux_executer)

    def sceller(_session, entrees, **_k):
        journal.append("traces")
        traces.extend(e["action"] for e in entrees)

    monkeypatch.setattr(confirmations, "sceller", sceller)

    reponse = confirmations.valider(session, conf.id, clic)

    assert reponse["statut"] == "validee" and reponse["reference"] == "77"
    assert journal == ["verrou_entre", "executer", "traces", "commit", "verrou_sort"]
    assert traces == ["api_revue_creation", "confirmation_validee"]
