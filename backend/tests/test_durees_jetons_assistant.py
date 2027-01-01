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

"""Tests unitaires des durees reglables jetons et assistant (lot 1 : A1-A6)."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app import appsettings, confirmations, durees_jetons_assistant, jetons_duree
from app.routers import integrations as integrations_router
from app.routers import parametres as parametres_router


class _FauxSetting:
    def __init__(self, key: str, value: str | None):
        self.key = key
        self.value = value


class _FauxResultatExec:
    def __init__(self, lignes):
        self._lignes = lignes

    def all(self):
        return list(self._lignes)


class _FausseSession:
    """Session en memoire simulant la table Setting et la prise de verrou FOR UPDATE."""

    def __init__(self, donnees: dict[str, str | None] | None = None):
        self._donnees = dict(donnees or {})
        self.appels: list[str] = []
        self.verrous: list[object] = []
        self.commits = 0
        self.rollbacks = 0

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    def exec(self, stmt):
        self.appels.append("exec")
        self.verrous.append(stmt)
        return _FauxResultatExec([_FauxSetting(k, v) for k, v in sorted(self._donnees.items())])

    def get(self, model, key):
        self.appels.append(f"get:{key}")
        if key in self._donnees:
            return _FauxSetting(key, self._donnees[key])
        return None

    def add(self, obj):
        self.appels.append(f"add:{obj.key}")
        self._donnees[obj.key] = obj.value

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


# --- 1. Retrocompatibilite : valeurs par defaut sans reglage ---

def test_valeurs_par_defaut_sans_reglage():
    session = _FausseSession()
    assert durees_jetons_assistant.lire(session) == {
        "confirmation_validite_min": 5,
        "delegation_duree_max_min": 30,
        "delegation_fin_visible_min": 10,
        "conservation_technique_heures": 24,
        "jeton_duree_max_jours": 365,
        "jeton_duree_defaut_jours": 90,
        "preparation_signature_validite_heures": 72,
    }
    assert durees_jetons_assistant.confirmation_validite_min(session) == 5
    assert durees_jetons_assistant.delegation_duree_max_min(session) == 30
    assert durees_jetons_assistant.delegation_fin_visible_min(session) == 10
    assert durees_jetons_assistant.conservation_technique_heures(session) == 24
    assert durees_jetons_assistant.jeton_duree_max_jours(session) == 365
    assert durees_jetons_assistant.jeton_duree_defaut_jours(session) == 90


# --- 2. Repli sur en cas de valeur illisible ou hors bornes ---

@pytest.mark.parametrize(
    "valeur_corrompue",
    ["", "   ", "\u00b2", "abc", "true", "false", "-5", "0", "99999999999999999999", "10.5", "30 min"],
)
def test_repli_sur_valeurs_illisibles_ou_hors_bornes(valeur_corrompue):
    donnees = {cle: valeur_corrompue for cle in durees_jetons_assistant.CLES.values()}
    session = _FausseSession(donnees)
    assert durees_jetons_assistant.lire(session) == {
        "confirmation_validite_min": 5,
        "delegation_duree_max_min": 30,
        "delegation_fin_visible_min": 10,
        "conservation_technique_heures": 24,
        "jeton_duree_max_jours": 365,
        "jeton_duree_defaut_jours": 90,
        "preparation_signature_validite_heures": 72,
    }


def test_repli_hors_bornes_hautes_revient_au_defaut():
    session = _FausseSession({
        durees_jetons_assistant.CLES["confirmation_validite_min"]: "61",
        durees_jetons_assistant.CLES["delegation_duree_max_min"]: "241",
        durees_jetons_assistant.CLES["delegation_fin_visible_min"]: "61",
        durees_jetons_assistant.CLES["conservation_technique_heures"]: "169",
        durees_jetons_assistant.CLES["jeton_duree_max_jours"]: "366",
        durees_jetons_assistant.CLES["jeton_duree_defaut_jours"]: "366",
        durees_jetons_assistant.CLES["preparation_signature_validite_heures"]: "721",
    })
    assert durees_jetons_assistant.lire(session) == {
        "confirmation_validite_min": 5,
        "delegation_duree_max_min": 30,
        "delegation_fin_visible_min": 10,
        "conservation_technique_heures": 24,
        "jeton_duree_max_jours": 365,
        "jeton_duree_defaut_jours": 90,
        "preparation_signature_validite_heures": 72,
    }


def test_repli_base_incoherente_defaut_plafonne_a_max():
    session = _FausseSession({
        durees_jetons_assistant.CLES["jeton_duree_max_jours"]: "60",
        durees_jetons_assistant.CLES["jeton_duree_defaut_jours"]: "120",
    })
    assert durees_jetons_assistant.jeton_duree_max_jours(session) == 60
    assert durees_jetons_assistant.jeton_duree_defaut_jours(session) == 60


# --- 3. Validation Pydantic et mise a jour partielle ---

def test_validation_pydantic_bornes_et_types():
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(confirmation_validite_min=0)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(confirmation_validite_min=61)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(delegation_duree_max_min=4)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(delegation_duree_max_min=241)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(delegation_fin_visible_min=0)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(delegation_fin_visible_min=61)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(conservation_technique_heures=0)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(conservation_technique_heures=169)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(jeton_duree_max_jours=366)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(jeton_duree_defaut_jours=True)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(champ_inconnu=10)


def test_mise_a_jour_partielle_laisse_autres_champs_inchanges():
    session = _FausseSession({
        durees_jetons_assistant.CLES["confirmation_validite_min"]: "12",
        durees_jetons_assistant.CLES["jeton_duree_max_jours"]: "180",
        durees_jetons_assistant.CLES["jeton_duree_defaut_jours"]: "60",
    })
    avant, apres, detail = durees_jetons_assistant.appliquer(
        session,
        durees_jetons_assistant.DureesJetonsAssistantIn(delegation_duree_max_min=45),
    )
    assert avant["confirmation_validite_min"] == 12
    assert apres["confirmation_validite_min"] == 12
    assert apres["delegation_duree_max_min"] == 45
    assert apres["jeton_duree_max_jours"] == 180
    assert apres["jeton_duree_defaut_jours"] == 60
    assert detail == "delegation_duree_max_min 30 -> 45 min"


# --- 4. A5 applique partout avec vrai maximum dans le message 422 ---

def test_jetons_duree_accepte_max_dynamique():
    maintenant = datetime(2026, 6, 1, 10, 0, 0)
    assert jetons_duree.duree_valide(90, max_jours=90) is True
    assert jetons_duree.duree_valide(91, max_jours=90) is False
    with pytest.raises(jetons_duree.EcheanceInterdite) as exc:
        jetons_duree.echeance(maintenant, 180, max_jours=90)
    assert "90" in str(exc.value)
    assert "365" not in str(exc.value)


def test_create_token_refuse_au_dela_de_a5_avec_vrai_maximum():
    session = _FausseSession({
        durees_jetons_assistant.CLES["jeton_duree_max_jours"]: "90",
        durees_jetons_assistant.CLES["jeton_duree_defaut_jours"]: "30",
    })
    data = integrations_router.TokenIn(
        nom="Jeton test A5",
        droits=["assets_lecture"],
        portee_globale=True,
        jours=180,
    )
    admin = SimpleNamespace(id=1, username="admin_test")
    with pytest.raises(HTTPException) as exc:
        integrations_router.create_token(data, session=session, admin=admin)
    assert exc.value.status_code == 422
    assert "90" in exc.value.detail
    assert "365" not in exc.value.detail


# --- 7. Verrou avant lecture/coherence, 409 IntegrityError, 503 journal occupe ---

def test_coherence_a6_a5_controlee_apres_verrou():
    session = _FausseSession({
        durees_jetons_assistant.CLES["jeton_duree_max_jours"]: "90",
        durees_jetons_assistant.CLES["jeton_duree_defaut_jours"]: "60",
    })
    with pytest.raises(HTTPException) as exc:
        durees_jetons_assistant.appliquer(
            session,
            durees_jetons_assistant.DureesJetonsAssistantIn(jeton_duree_defaut_jours=120),
        )
    assert exc.value.status_code == 422
    assert session.appels[0] == "exec"
    assert not any(a.startswith("add:") for a in session.appels)


def test_coherence_baisse_a5_sous_a6_existante_refusee():
    session = _FausseSession({
        durees_jetons_assistant.CLES["jeton_duree_max_jours"]: "180",
        durees_jetons_assistant.CLES["jeton_duree_defaut_jours"]: "90",
    })
    with pytest.raises(HTTPException) as exc:
        durees_jetons_assistant.appliquer(
            session,
            durees_jetons_assistant.DureesJetonsAssistantIn(jeton_duree_max_jours=60),
        )
    assert exc.value.status_code == 422
    assert not any(a.startswith("add:") for a in session.appels)


def test_route_put_503_sans_ecriture_si_journal_occupe(monkeypatch):
    session = _FausseSession()
    admin = SimpleNamespace(username="admin_test")

    def _audit_occupe(*_a, **_k):
        raise HTTPException(503, "Journal d'audit occupe")

    monkeypatch.setattr(parametres_router, "audit_scelle", _audit_occupe)
    with pytest.raises(HTTPException) as exc:
        parametres_router.put_durees_jetons_assistant(
            durees_jetons_assistant.DureesJetonsAssistantIn(confirmation_validite_min=15),
            session=session,
            account=admin,
        )
    assert exc.value.status_code == 503
    assert session.commits == 0
    assert session.rollbacks == 1


def test_route_put_409_sur_integrity_error(monkeypatch):
    class _SessionConflit(_FausseSession):
        def commit(self):
            raise IntegrityError("INSERT INTO setting", {}, Exception("duplicate key"))

    session = _SessionConflit()
    admin = SimpleNamespace(username="admin_test")
    monkeypatch.setattr(parametres_router, "audit_scelle", lambda *_a, **_k: None)
    with pytest.raises(HTTPException) as exc:
        parametres_router.put_durees_jetons_assistant(
            durees_jetons_assistant.DureesJetonsAssistantIn(confirmation_validite_min=15),
            session=session,
            account=admin,
        )
    assert exc.value.status_code == 409
    assert session.rollbacks == 1


def test_appsettings_verrouiller_present():
    assert hasattr(appsettings, "verrouiller")
