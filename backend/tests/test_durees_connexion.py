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

"""Tests unitaires des durees reglables de connexion (lot 2 : A7-A10, A28)."""
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app import appsettings, durees_connexion, models, premiere_liaison, sso_policy
from app.routers import auth as auth_router
from app.routers import portail as portail_router


class _FauxSetting:
    def __init__(self, key: str, value: str | None):
        self.key = key
        self.value = value


class _FausseSession:
    """Session en memoire simulant uniquement la table Setting."""

    def __init__(self, donnees: dict[str, str | None] | None = None):
        self._donnees = dict(donnees or {})

    def get(self, model, key):
        if key in self._donnees:
            return _FauxSetting(key, self._donnees[key])
        return None

    def add(self, obj):
        self._donnees[obj.key] = obj.value


# --- 1. Valeurs par defaut en l'absence de reglage ---

def test_valeurs_par_defaut_sans_reglage():
    session = _FausseSession()
    etat = durees_connexion.lire(session)
    assert etat == {
        "reset_mdp_min": 30,
        "portail_activation_heures": 72,
        "premiere_liaison_autorisation_jours": 7,
        "premiere_liaison_initiale_jours": 90,
        "sso_secret_alerte_jours": 30,
    }
    assert durees_connexion.reset_mdp_min(session) == 30
    assert durees_connexion.portail_activation_heures(session) == 72
    assert durees_connexion.premiere_liaison_autorisation_jours(session) == 7
    assert durees_connexion.premiere_liaison_initiale_jours(session) == 90
    assert durees_connexion.sso_secret_alerte_jours(session) == 30


# --- 2. Lecture robuste sur valeurs corrompues ou hors bornes ---

@pytest.mark.parametrize("valeur_corrompue", ["\u00b2", "abc", "-1", "0", "999999", "999999999999999999", "", " 30 ", "30.5", "true"])
def test_lecture_corrompue_revient_au_defaut_sans_erreur(valeur_corrompue):
    donnees = {
        durees_connexion.CLES[champ]: valeur_corrompue
        for champ in durees_connexion.BORNES
    }
    session = _FausseSession(donnees)
    etat = durees_connexion.lire(session)
    for champ, (defaut, _mini, _maxi) in durees_connexion.BORNES.items():
        assert etat[champ] == defaut
    # Verifie aussi le helper de portail.py directement (ne doit jamais lever ValueError ni depasser le defaut)
    assert portail_router._activation_heures(session) == 72


def test_lecture_valeurs_valides_en_base():
    session = _FausseSession({
        durees_connexion.CLES["reset_mdp_min"]: "15",
        durees_connexion.CLES["portail_activation_heures"]: "48",
        durees_connexion.CLES["premiere_liaison_autorisation_jours"]: "14",
        durees_connexion.CLES["premiere_liaison_initiale_jours"]: "60",
        durees_connexion.CLES["sso_secret_alerte_jours"]: "45",
    })
    assert durees_connexion.lire(session) == {
        "reset_mdp_min": 15,
        "portail_activation_heures": 48,
        "premiere_liaison_autorisation_jours": 14,
        "premiere_liaison_initiale_jours": 60,
        "sso_secret_alerte_jours": 45,
    }
    assert portail_router._activation_heures(session) == 48


# --- 3. Validation stricte Pydantic (bornes, booleens, types invalides) ---

@pytest.mark.parametrize("champ,invalide", [
    ("reset_mdp_min", 4),
    ("reset_mdp_min", 61),
    ("reset_mdp_min", True),
    ("reset_mdp_min", False),
    ("reset_mdp_min", "30"),
    ("portail_activation_heures", 23),
    ("portail_activation_heures", 169),
    ("portail_activation_heures", True),
    ("premiere_liaison_autorisation_jours", 0),
    ("premiere_liaison_autorisation_jours", 31),
    ("premiere_liaison_autorisation_jours", False),
    ("premiere_liaison_initiale_jours", 6),
    ("premiere_liaison_initiale_jours", 181),
    ("premiere_liaison_initiale_jours", True),
    ("sso_secret_alerte_jours", 6),
    ("sso_secret_alerte_jours", 91),
    ("sso_secret_alerte_jours", "abc"),
])
def test_schema_refuse_hors_bornes_booleens_et_types_invalides(champ, invalide):
    with pytest.raises(ValidationError):
        durees_connexion.DureesConnexionIn(**{champ: invalide})


def test_schema_refuse_champ_inconnu():
    with pytest.raises(ValidationError):
        durees_connexion.DureesConnexionIn(champ_inconnu=10)


def test_schema_accepte_mise_a_jour_partielle():
    obj = durees_connexion.DureesConnexionIn(reset_mdp_min=15)
    assert obj.model_dump(exclude_none=True) == {"reset_mdp_min": 15}


# --- 4. Application et detail d'audit (ancienne -> nouvelle valeur) ---

def test_appliquer_et_detail_audit():
    session = _FausseSession()
    avant, apres, detail = durees_connexion.appliquer(
        session,
        durees_connexion.DureesConnexionIn(reset_mdp_min=20, sso_secret_alerte_jours=45),
    )
    assert avant["reset_mdp_min"] == 30
    assert apres["reset_mdp_min"] == 20
    assert apres["sso_secret_alerte_jours"] == 45
    assert apres["portail_activation_heures"] == 72
    assert "reset_mdp_min 30 -> 20 min" in detail
    assert "sso_secret_alerte_jours 30 -> 45 j" in detail
    assert "portail_activation_heures" not in detail


def test_appliquer_sans_changement_renvoie_detail_vide():
    session = _FausseSession()
    avant, apres, detail = durees_connexion.appliquer(
        session,
        durees_connexion.DureesConnexionIn(reset_mdp_min=30),
    )
    assert avant == apres
    assert detail == ""


# --- 5. Consommateurs (A28, A7 mail, A10 calcul) ---

def test_sso_secret_expiry_warning_suit_reglage(monkeypatch):
    aujourd_hui = date(2026, 6, 1)
    monkeypatch.setattr(sso_policy, "jour_local", lambda: aujourd_hui)
    expire = (aujourd_hui + timedelta(days=40)).isoformat()

    session_defaut = _FausseSession({"sso_secret_expire": expire})
    assert sso_policy.secret_expiry_warning(session_defaut) is None

    session_alerte = _FausseSession({
        "sso_secret_expire": expire,
        durees_connexion.CLES["sso_secret_alerte_jours"]: "45",
    })
    avert = sso_policy.secret_expiry_warning(session_alerte)
    assert avert is not None and "40 jour(s)" in avert


def test_mail_reset_affiche_duree_dynamique(monkeypatch):
    envoyes = []
    monkeypatch.setattr(auth_router.mailer, "load_config", lambda _s: object())
    monkeypatch.setattr(auth_router, "langue_instance", lambda _s: "fr")
    monkeypatch.setattr(auth_router.mailer, "send", lambda _c, to, s, b: envoyes.append((to, s, b)))

    class _DummyCtx:
        def __enter__(self):
            return _FausseSession()

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(auth_router, "Session", lambda _e: _DummyCtx())
    auth_router._send_reset_mail("alice@exemple.test", "https://kikan.exemple.test/r?t=1", duree=15)
    assert len(envoyes) == 1
    assert "15 minutes" in envoyes[0][2]
    assert "30 minutes" not in envoyes[0][2]


def test_premiere_liaison_depuis_accepte_jours_personnalises(monkeypatch):
    aujourd_hui = date(2026, 6, 1)
    monkeypatch.setattr("app.docname.jour_local", lambda: aujourd_hui)
    assert models._premiere_liaison_depuis(None, jours=45) == date(2026, 7, 16)
    assert models._premiere_liaison_depuis(date(2026, 6, 10), jours=30) == date(2026, 7, 10)


def test_premiere_liaison_initiale_jours_connexion_propage_erreur_sql():
    from sqlalchemy.exc import OperationalError

    class _ConnexionEnErreur:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("panne simulee"))

    with pytest.raises(OperationalError):
        durees_connexion.premiere_liaison_initiale_jours_connexion(_ConnexionEnErreur())
