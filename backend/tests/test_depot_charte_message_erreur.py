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
"""Depot de charte (ecran POST /policies et API /v1) : un echec ne renvoie jamais le texte brut d'une exception
(SQL, chemin, detail interne). StorageError redigee par Kikan : 503 avec son message ; conflit d'integrite (deux depots
simultanes sur la meme portee) : 409 ; autre erreur : 503 generique, et le journal ne garde que le type d'erreur.

Sans base de donnees ni stockage reel : session, normalisation et filestore sont factices. Donnees fictives (ZZ).
ASCII uniquement.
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

from app import apparence_chartes_api, arrivees, charte, filestore  # noqa: E402
from app.models import Policy  # noqa: E402
from app.routers import policies as route_policies  # noqa: E402
from app.scope import GLOBAL  # noqa: E402

SECRET = "INSERT INTO policies VALUES ('/zz-test-secret/chemin', 'ZZ-SECRET')"
PREFIXE = "D\u00e9p\u00f4t de la charte impossible : "
MESSAGE_KIKAN = "Partage SMB : \u00e9criture impossible (Timeout)"


class _Resultat:
    def all(self):
        return []

    def first(self):
        return None


class SessionFactice:
    def __init__(self, echec_commit=None, echec_flush=None):
        self.echec_commit = echec_commit
        self.echec_flush = echec_flush
        self.flushes = 0
        self.next_id = 100

    def exec(self, _stmt):
        return _Resultat()

    def get(self, *_a):
        return None

    def add(self, obj):
        if isinstance(obj, Policy) and obj.id is None:
            self.next_id += 1
            obj.id = self.next_id

    def flush(self):
        self.flushes += 1
        if self.echec_flush and self.flushes == self.echec_flush[0]:
            raise self.echec_flush[1]

    def commit(self):
        if self.echec_commit:
            raise self.echec_commit

    def rollback(self):
        return None

    def refresh(self, _obj):
        return None


def _leve(exc):
    def _f(*_a, **_k):
        raise exc
    return _f


@pytest.fixture
def normalisation(monkeypatch):
    for module in (route_policies, apparence_chartes_api):
        monkeypatch.setattr(module.charte, "normalize", lambda _n, _r, _t: ("markdown", b"%PDF-1.4\n", 1))
        monkeypatch.setattr(module.charte, "next_version", lambda _s, _e: 1)
        monkeypatch.setattr(module, "delete_document", lambda _ref: None)


def _ecran(session):
    with pytest.raises(HTTPException) as e:
        route_policies.upload_policy(
            file=UploadFile(filename="charte.md", file=io.BytesIO(b"# Charte ZZ\n")), titre="ZZ Charte",
            entite_id=None, session=session, account=SimpleNamespace(username="sec_zz_it"), scope=GLOBAL)
    return e.value.status_code, e.value.detail


def _v1(session):
    item = {"titre": "ZZ Charte", "nom_fichier": "charte.md",
            "contenu_base64": base64.b64encode(b"# Charte ZZ\n").decode()}
    with pytest.raises(arrivees.Refus) as e:
        apparence_chartes_api.deposer_charte(session, GLOBAL, item, profil="informatique", account=None,
                                             acteur="sec_zz_it", simulation=False)
    return e.value.code, e.value.message


GENERIQUE = PREFIXE + charte.ECHEC_DEPOT_INATTENDU
CONFLIT = IntegrityError(SECRET, {"depose_par": "sec_zz_it"}, Exception("uq_policy_active_scope ZZ-SECRET"))


@pytest.mark.parametrize("depot", [_ecran, _v1], ids=["ecran", "v1"])
def test_erreur_inattendue_du_stockage_message_generique(normalisation, monkeypatch, depot):
    module = route_policies if depot is _ecran else apparence_chartes_api
    monkeypatch.setattr(module, "store_document", _leve(RuntimeError(SECRET)))
    assert depot(SessionFactice()) == (503, GENERIQUE)


@pytest.mark.parametrize("depot", [_ecran, _v1], ids=["ecran", "v1"])
def test_erreur_de_stockage_redigee_par_kikan_reprise(normalisation, monkeypatch, depot):
    module = route_policies if depot is _ecran else apparence_chartes_api
    monkeypatch.setattr(module, "store_document", _leve(filestore.StorageError(MESSAGE_KIKAN)))
    assert depot(SessionFactice()) == (503, PREFIXE + MESSAGE_KIKAN)


def test_ecran_echec_du_commit_sans_sql(normalisation, monkeypatch):
    monkeypatch.setattr(route_policies, "store_document", lambda key, _data: key)
    code, detail = _ecran(SessionFactice(echec_commit=RuntimeError(SECRET)))
    assert (code, detail) == (503, GENERIQUE)
    assert "ZZ-SECRET" not in detail and "zz-test-secret" not in detail


def test_ecran_conflit_au_commit_renvoie_409(normalisation, monkeypatch):
    monkeypatch.setattr(route_policies, "store_document", lambda key, _data: key)
    assert _ecran(SessionFactice(echec_commit=CONFLIT)) == (409, charte.DEPOT_CONCURRENT)


# Dans deposer_charte, le 3e flush est celui qui suit l'ecriture des deux fichiers (1 : archivage, 2 : id de la charte).
def test_v1_echec_du_flush_sans_sql(normalisation, monkeypatch):
    monkeypatch.setattr(apparence_chartes_api, "store_document", lambda key, _data: key)
    code, message = _v1(SessionFactice(echec_flush=(3, RuntimeError(SECRET))))
    assert (code, message) == (503, GENERIQUE)


def test_v1_conflit_au_flush_renvoie_409(normalisation, monkeypatch):
    monkeypatch.setattr(apparence_chartes_api, "store_document", lambda key, _data: key)
    assert _v1(SessionFactice(echec_flush=(3, CONFLIT))) == (409, charte.DEPOT_CONCURRENT)


@pytest.mark.parametrize("depot", [_ecran, _v1], ids=["ecran", "v1"])
def test_fichiers_deja_deposes_supprimes_apres_echec(normalisation, monkeypatch, depot):
    module = route_policies if depot is _ecran else apparence_chartes_api
    supprimes = []
    monkeypatch.setattr(module, "delete_document", supprimes.append)
    monkeypatch.setattr(module, "store_document", lambda key, _data: key)
    session = SessionFactice(echec_commit=CONFLIT) if depot is _ecran else SessionFactice(echec_flush=(3, CONFLIT))
    depot(session)
    assert len(supprimes) == 2


def test_journal_ne_garde_que_le_type(caplog):
    charte.refus_depot(RuntimeError(SECRET))
    assert caplog.records and all("ZZ-SECRET" not in r.getMessage() and not r.exc_info for r in caplog.records)
