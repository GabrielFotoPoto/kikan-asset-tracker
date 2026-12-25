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
"""Depot de charte (ecran POST /policies et API /v1) : un echec ne renvoie jamais le texte brut d'une exception.
- StorageError (message redige par Kikan) : 503 "Depot de la charte impossible : <message>" ;
- toute autre erreur (SQL...) : relancee telle quelle, apres nettoyage des fichiers deja deposes, pour que les
  gestionnaires globaux repondent sans son texte (409 sur doublon, sinon 500 generique) ; pour /v1, _appliquer
  transforme un IntegrityError en 409.
Les echecs sont provoques pendant le depot (stockage) ou a la validation qui le suit (commit ecran, flush /v1), sans
dependre du nombre d'appels internes. Sans base ni stockage reel. Donnees fictives (ZZ). ASCII uniquement.
"""
import base64
import io
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException, UploadFile  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from app import apparence_chartes_api, arrivees, filestore  # noqa: E402
from app.models import Policy  # noqa: E402
from app.routers import policies as route_policies  # noqa: E402
from app.scope import GLOBAL  # noqa: E402

SECRET = "INSERT INTO policies VALUES ('/zz-test-secret/chemin', 'ZZ-SECRET')"
PREFIXE = "D\u00e9p\u00f4t de la charte impossible : "
MESSAGE_KIKAN = "Partage SMB : \u00e9criture impossible (Timeout)"


class SessionFactice:
    """Session sans base. `echec_apres_depot` : exception levee par la validation qui suit le depot des fichiers
    (commit a l'ecran, flush par /v1), c'est-a-dire une fois au moins un fichier depose."""

    def __init__(self, echec_apres_depot=None):
        self.echec_apres_depot = echec_apres_depot
        self.deposes = []
        self.next_id = 100

    def exec(self, _stmt):
        return SimpleNamespace(all=lambda: [], first=lambda: None)

    def get(self, *_a):
        return None

    def add(self, obj):
        if isinstance(obj, Policy) and obj.id is None:
            self.next_id += 1
            obj.id = self.next_id

    def _valider(self):
        if self.echec_apres_depot is not None and len(self.deposes) == 2:
            raise self.echec_apres_depot

    flush = commit = _valider

    def rollback(self):
        return None

    def refresh(self, _obj):
        return None


def _leve(exc):
    def _f(*_a, **_k):
        raise exc
    return _f


@pytest.fixture
def chemins(monkeypatch):
    """Normalisation factice ; renvoie (module de l'ecran, module /v1)."""
    for module in (route_policies, apparence_chartes_api):
        monkeypatch.setattr(module.charte, "normalize", lambda _n, _r, _t: ("markdown", b"%PDF-1.4\n", 1))
        monkeypatch.setattr(module.charte, "next_version", lambda _s, _e: 1)


def _brancher(monkeypatch, module, session, echec_depot=None):
    """store_document factice qui note les depots dans la session ; delete_document note les suppressions."""
    supprimes = []

    def stocker(key, _data):
        if echec_depot is not None:
            raise echec_depot
        session.deposes.append(key)
        return key
    monkeypatch.setattr(module, "store_document", stocker)
    monkeypatch.setattr(module, "delete_document", supprimes.append)
    return supprimes


def _ecran(session):
    return route_policies.upload_policy(
        file=UploadFile(filename="charte.md", file=io.BytesIO(b"# Charte ZZ\n")), titre="ZZ Charte",
        entite_id=None, session=session, account=SimpleNamespace(username="sec_zz_it"), scope=GLOBAL)


def _v1(session):
    item = {"titre": "ZZ Charte", "nom_fichier": "charte.md",
            "contenu_base64": base64.b64encode(b"# Charte ZZ\n").decode()}
    return apparence_chartes_api.deposer_charte(session, GLOBAL, item, profil="informatique", account=None,
                                                acteur="sec_zz_it", simulation=False)


CHEMINS = [pytest.param(_ecran, route_policies, HTTPException, id="ecran"),
           pytest.param(_v1, apparence_chartes_api, arrivees.Refus, id="v1")]


def _refus(exc):
    return (exc.status_code, exc.detail) if isinstance(exc, HTTPException) else (exc.code, exc.message)


@pytest.mark.parametrize("depot,module,refus", CHEMINS)
def test_erreur_de_stockage_redigee_par_kikan_reprise(chemins, monkeypatch, depot, module, refus):
    session = SessionFactice()
    _brancher(monkeypatch, module, session, echec_depot=filestore.StorageError(MESSAGE_KIKAN))
    with pytest.raises(refus) as e:
        depot(session)
    assert _refus(e.value) == (503, PREFIXE + MESSAGE_KIKAN)


@pytest.mark.parametrize("depot,module,refus", CHEMINS)
def test_erreur_inattendue_du_stockage_relancee_sans_reponse_construite(chemins, monkeypatch, depot, module, refus):
    session = SessionFactice()
    _brancher(monkeypatch, module, session, echec_depot=RuntimeError(SECRET))
    with pytest.raises(RuntimeError):   # pas de HTTPException/Refus portant le texte : les gestionnaires globaux repondent
        depot(session)


@pytest.mark.parametrize("depot,module,refus", CHEMINS)
@pytest.mark.parametrize("erreur", [RuntimeError(SECRET), IntegrityError(SECRET, {}, Exception("ZZ-SECRET"))],
                         ids=["sql", "integrite"])
def test_echec_de_validation_apres_depot_relance_et_nettoie(chemins, monkeypatch, depot, module, refus, erreur):
    session = SessionFactice(echec_apres_depot=erreur)
    monkeypatch.setattr(route_policies, "refs_charte_en_base", lambda _s, _r: set())
    supprimes = _brancher(monkeypatch, module, session)
    with pytest.raises(type(erreur)):
        depot(session)
    assert supprimes == session.deposes and len(supprimes) == 2

