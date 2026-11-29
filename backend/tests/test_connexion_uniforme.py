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

"""Connexion refusee : meme reponse et meme travail pour un compte inconnu, un mot de passe faux ou un compte desactive
(pas d'enumeration des comptes). Sans base de donnees : la session SQL est remplacee par un objet qui renvoie le compte
voulu, le journal et le limiteur sont neutralises. Donnees fictives uniquement."""
import os
import secrets
import statistics
import time
from types import SimpleNamespace

# app.auth refuse de se charger sans cle de session solide hors developpement (KIKAN_ENV vaut production par defaut,
# comme dans l'image et dans la CI) : cle jetable propre a ce processus de test, jamais une vraie cle.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app.auth import hash_password  # noqa: E402
from app.models import Account, Role  # noqa: E402
from app.routers import auth as route_auth  # noqa: E402

MOT_DE_PASSE = "Fictif-Correct-2026"
EMPREINTE = hash_password(MOT_DE_PASSE)  # calculee une fois : la mesure de temps ne doit compter que la verification


class SessionFactice:
    def __init__(self, compte):
        self.compte = compte

    def exec(self, _requete):
        return SimpleNamespace(first=lambda: self.compte)


class Limiteur:
    def retry_after(self, *_):
        return 0

    def fail(self, *_):
        pass

    def success(self, *_):
        pass


@pytest.fixture
def appels_hachage(monkeypatch):
    appels = []
    verifier = route_auth.verify_password

    def compter(mot_de_passe, empreinte):
        appels.append(empreinte)
        return verifier(mot_de_passe, empreinte)

    monkeypatch.setattr(route_auth, "verify_password", compter)
    monkeypatch.setattr(route_auth, "audit", lambda *a, **k: None)
    monkeypatch.setattr(route_auth, "client_ip", lambda _r: "203.0.113.7")
    monkeypatch.setattr(route_auth, "login_limiter", Limiteur())
    monkeypatch.setattr(route_auth.ldap_auth, "is_active", lambda _s: False)
    return appels


def compte(actif=True):
    return Account(id=1, username="fictif.dupont", hashed_password=EMPREINTE, role=Role.rh,
                   actif=actif, source_auth="local")


def refus(compte_trouve, saisi, mot_de_passe):
    donnees = route_auth.LoginRequest(username=saisi, password=mot_de_passe)
    with pytest.raises(HTTPException) as exc:
        route_auth.login(donnees, SimpleNamespace(), SimpleNamespace(), session=SessionFactice(compte_trouve))
    return exc.value


CAS = {
    "compte inconnu": lambda: (None, "inconnu.fictif", MOT_DE_PASSE),
    "mot de passe faux": lambda: (compte(), "fictif.dupont", "Mauvais-Fictif-2026"),
    "compte desactive": lambda: (compte(actif=False), "fictif.dupont", MOT_DE_PASSE),
}


def test_meme_reponse_pour_tous_les_refus(appels_hachage):
    reponses = {nom: refus(*cas()) for nom, cas in CAS.items()}
    assert {(r.status_code, r.detail) for r in reponses.values()} == {(401, "Identifiants invalides")}


def test_un_seul_hachage_par_tentative_meme_sans_compte(appels_hachage):
    for nom, cas in CAS.items():
        appels_hachage.clear()
        refus(*cas())
        assert len(appels_hachage) == 1, nom
    appels_hachage.clear()
    refus(None, "inconnu.fictif", MOT_DE_PASSE)
    # Compte inconnu : l'empreinte factice a le meme algorithme et le meme cout que celle d'un vrai compte.
    assert appels_hachage[0] is route_auth._DUMMY_HASH
    assert appels_hachage[0][:7] == EMPREINTE[:7]  # "$2b$12$" : bcrypt, meme facteur de cout


def test_temps_de_reponse_comparable(appels_hachage):
    def duree(cas):
        mesures = []
        for _ in range(5):
            debut = time.perf_counter()
            refus(*cas())
            mesures.append(time.perf_counter() - debut)
        return statistics.median(mesures)

    inconnu = duree(CAS["compte inconnu"])
    faux = duree(CAS["mot de passe faux"])
    # Seuil large (machines de CI chargees) : un ecart d'enumeration serait d'un facteur 10 ou plus (pas de hachage).
    assert 0.5 < inconnu / faux < 2, (inconnu, faux)
