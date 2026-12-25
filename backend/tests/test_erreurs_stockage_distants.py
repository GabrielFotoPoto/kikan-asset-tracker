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
"""Messages d'erreur neutres des moteurs distants (DocuWare, SharePoint, SMB, WebDAV), depot de charte et
absence de nom de salarie dans les journaux applicatifs et l'audit (prolongement de #346)."""
import base64
import errno
import io
import json
import logging
import os
import types
import urllib.error

import pytest
from fastapi import HTTPException

os.environ.setdefault("KIKAN_ENV", "development")

from app import (
    apparence_chartes_api,
    arrivees,
    audit as audit_mod,
    confirmations,
    connecteurs_actions,
    exploitation_actions,
    filestore,
    main as main_mod,
    storage_docuware,
    storage_sharepoint,
)
from app.routers import policies as route_policies
from app.scope import Scope

NOM_SALARIE = "ZZDUPONT"
PRENOM_SALARIE = "ZZALICE"
CLE_NOMINATIVE = f"2026/2026_11_02_{NOM_SALARIE}_{PRENOM_SALARIE}_ZDA_001.pdf"
META_REMISE = {"type": "Remise", "annee": "2026", "numero": "42", "salarie": f"{PRENOM_SALARIE} {NOM_SALARIE}"}
URL_INTERNE = f"https://stockage-interne.exemple.test/coffre/{CLE_NOMINATIVE}"
UNC_INTERNE = rf"\\srv-interne.local\partage-secret\{CLE_NOMINATIVE}"
CHEMIN_INTERNE = f"/zz-secret/coffre/{CLE_NOMINATIVE}"
GUID_ARMOIRE = "guid-armoire-confidentiel-99"
NOM_BIBLIO = "Biblio-Confidentielle-99"


def _sans_fuite(texte: str, *extras: str) -> None:
    interdits = (
        NOM_SALARIE,
        PRENOM_SALARIE,
        "ZDA_001",
        "stockage-interne.exemple.test",
        "srv-interne.local",
        "partage-secret",
        "zz-secret",
        GUID_ARMOIRE,
        NOM_BIBLIO,
        *extras,
    )
    for motif in interdits:
        assert motif not in texte, f"Fuite de {motif!r} dans : {texte!r}"


def _sans_nom_dans_logs(caplog) -> None:
    texte = caplog.text
    for motif in (NOM_SALARIE, PRENOM_SALARIE, "ZDA_001", CLE_NOMINATIVE):
        assert motif not in texte, f"Nom de salarie ({motif!r}) present dans les journaux : {texte!r}"


# ------------------------------------------------------------------ 1. Identifiant technique et journaux RGPD

def test_identifiant_journal_remise_avec_meta():
    ident = filestore.identifiant_journal(CLE_NOMINATIVE, META_REMISE)
    assert ident.startswith("remise#42 (doc#") and ident.endswith(")")
    _sans_fuite(ident)


def test_identifiant_journal_ignore_numero_non_numerique():
    ident = filestore.identifiant_journal(CLE_NOMINATIVE, {"type": "Remise", "numero": NOM_SALARIE})
    assert ident.startswith("remise (doc#")
    _sans_fuite(ident)


@pytest.mark.parametrize("ref,prefixe", [
    (CLE_NOMINATIVE, "doc#"),
    ("local:chartes/7/charte.pdf", "charte#7 (doc#"),
    ("local:2026/2026_11_02_REVUE-ACCES_003.pdf", "revue#3 (doc#"),
    (f"local:2026/2026_12_22_REVUE-ACCES_003_{'0a' * 16}.pdf", "revue#3 (doc#"),
    (f"docuware:123/{CLE_NOMINATIVE}", "docuware#123 (doc#"),
])
def test_identifiant_journal_formats(ref, prefixe):
    ident = filestore.identifiant_journal(ref)
    assert ident.startswith(prefixe)
    _sans_fuite(ident)


def test_store_document_differe_sans_nom_ni_chemin_dans_logs_et_audit(monkeypatch, tmp_path, caplog):
    traces = []
    monkeypatch.setattr("app.audit.audit", lambda *a, **k: traces.append((k.get("target", ""), k.get("detail", ""))))
    monkeypatch.setattr(filestore, "get_backend", lambda *_a, **_k: filestore.LocalBackend(root=str(tmp_path)))
    monkeypatch.setattr(filestore, "target_for", lambda _k: "smb")
    exc = FileNotFoundError(errno.ENOENT, "No such file", UNC_INTERNE)
    monkeypatch.setattr(filestore, "_push_verified", lambda *_a, **_k: (_ for _ in ()).throw(exc))

    with caplog.at_level(logging.ERROR, logger="kikan.filestore"):
        ref = filestore.store_document(CLE_NOMINATIVE, b"%PDF-1.4", META_REMISE)

    assert ref == f"local:{CLE_NOMINATIVE}"
    assert len(traces) == 1
    target, detail = traces[0]
    assert target.startswith("remise#42 (doc#")
    assert detail.startswith("smb: FileNotFoundError : ")
    _sans_fuite(target)
    _sans_fuite(detail)
    assert "remise#42 (doc#" in caplog.text
    assert "FileNotFoundError" in caplog.text
    _sans_nom_dans_logs(caplog)
    assert "srv-interne.local" not in caplog.text


def test_motif_erreur_inattendue_sans_nom_dans_logs(caplog):
    exc = PermissionError(errno.EACCES, "Permission denied", CHEMIN_INTERNE)
    with caplog.at_level(logging.ERROR, logger="kikan.filestore"):
        msg = filestore._motif_erreur(exc)
    assert msg == "Erreur inattendue du stockage : consultez le journal du serveur"
    assert "PermissionError" in caplog.text
    _sans_nom_dans_logs(caplog)
    assert "zz-secret" not in caplog.text


def test_delete_document_et_confirmations_nettoyage_sans_nom_dans_logs(monkeypatch, caplog):
    class _EchecDelete:
        def delete(self, _k):
            raise filestore.StorageError("Partage SMB : stockage distant indisponible")

    monkeypatch.setattr(filestore, "get_backend", lambda *_a, **_k: _EchecDelete())
    with caplog.at_level(logging.WARNING, logger="kikan.filestore"):
        assert filestore.delete_document(f"smb:{CLE_NOMINATIVE}") is False
    assert "doc#" in caplog.text
    _sans_nom_dans_logs(caplog)

    caplog.clear()
    monkeypatch.setattr(confirmations, "delete_document",
                        lambda _ref: (_ for _ in ()).throw(RuntimeError(CHEMIN_INTERNE)))
    monkeypatch.setattr(filestore, "refs_charte_en_base", lambda _s, _r: set())
    fausse_session = types.SimpleNamespace(info={"refs_stockees_confirmation": [f"local:{CLE_NOMINATIVE}"]})
    with caplog.at_level(logging.WARNING, logger="kikan.confirmations"):
        confirmations._nettoyer_refs_stockees(fausse_session)
    assert "doc#" in caplog.text and "RuntimeError" in caplog.text
    _sans_nom_dans_logs(caplog)


def test_logs_audit_startup_et_taches_sans_nom_de_salarie(monkeypatch, caplog):
    monkeypatch.setattr(audit_mod, "Session", lambda _e: (_ for _ in ()).throw(RuntimeError(CHEMIN_INTERNE)))
    with caplog.at_level(logging.ERROR, logger="kikan.audit"):
        audit_mod.audit("systeme", "depot_differe", target=CLE_NOMINATIVE, detail="test")
    assert "Echec d'ecriture du journal d'audit" in caplog.text and "RuntimeError" in caplog.text
    _sans_nom_dans_logs(caplog)

    caplog.clear()
    monkeypatch.setattr(main_mod, "depot_unique", lambda: (_ for _ in ()).throw(RuntimeError(CHEMIN_INTERNE)))
    with caplog.at_level(logging.ERROR, logger="kikan.main"):
        main_mod._sync_storage_in_background()
    assert "Synchronisation du stockage impossible au demarrage (RuntimeError)" in caplog.text
    _sans_nom_dans_logs(caplog)

    caplog.clear()
    monkeypatch.setattr(exploitation_actions, "_depot_unique",
                        lambda: (_ for _ in ()).throw(RuntimeError(CHEMIN_INTERNE)))
    monkeypatch.setattr(exploitation_actions, "audit", lambda *a, **k: None)
    with caplog.at_level(logging.ERROR, logger="kikan.exploitation_actions"):
        exploitation_actions.executer_tache("stockage_sync", {}, "api:test", "admin")
    assert "Action d'exploitation stockage_sync en echec (RuntimeError)" in caplog.text
    _sans_nom_dans_logs(caplog)

    caplog.clear()
    monkeypatch.setattr(connecteurs_actions, "Session",
                        lambda _e: (_ for _ in ()).throw(RuntimeError(CHEMIN_INTERNE)))
    monkeypatch.setattr(connecteurs_actions, "audit", lambda *a, **k: None)
    with caplog.at_level(logging.ERROR, logger="kikan.connecteurs_actions"):
        connecteurs_actions.executer_tache("purge_quarantaine", {}, "api:test", "admin")
    assert "Action de connecteur purge_quarantaine en echec (RuntimeError)" in caplog.text
    _sans_nom_dans_logs(caplog)


# ------------------------------------------------------------------ 2. DocuWare

def _docuware_factice():
    dw = object.__new__(storage_docuware.DocuWareBackend)
    dw.url = "https://stockage-interne.exemple.test/DocuWare/Platform"
    dw.user = "svc"
    dw.password = "secret"
    dw.cabinet = GUID_ARMOIRE
    dw.fields = {}
    dw._identity = "https://stockage-interne.exemple.test/DocuWare/Identity"
    dw._cabinet_id = GUID_ARMOIRE
    dw._token = "tok"
    dw._token_until = 9e12
    dw._lock = filestore.threading.Lock()
    return dw


@pytest.mark.parametrize("status,attendu", [
    (400, "DocuWare : op\u00e9ration refus\u00e9e par le stockage"),
    (403, "DocuWare : acc\u00e8s refus\u00e9 par le stockage"),
    (500, "DocuWare : stockage distant indisponible"),
])
def test_docuware_erreur_http_message_neutre_et_logs_sans_nom(status, attendu, caplog):
    dw = _docuware_factice()
    corps = json.dumps({
        "Message": f"Erreur cabinet {GUID_ARMOIRE} sur {URL_INTERNE} pour {CLE_NOMINATIVE}",
    }).encode()
    dw._raw = lambda *a, **k: (status, {}, corps)

    with caplog.at_level(logging.ERROR, logger="kikan.filestore.docuware"):
        with pytest.raises(filestore.StorageError) as e:
            dw.write(CLE_NOMINATIVE, b"%PDF", META_REMISE)

    assert str(e.value) == attendu
    _sans_fuite(str(e.value), "Erreur cabinet")
    assert f"HTTP {status}" in caplog.text
    _sans_nom_dans_logs(caplog)


def test_docuware_404_ecriture_et_lecture_sans_chemin(caplog):
    dw = _docuware_factice()
    dw._raw = lambda *a, **k: (404, {}, b"")

    with caplog.at_level(logging.WARNING, logger="kikan.filestore.docuware"):
        with pytest.raises(filestore.StorageError) as ew:
            dw.write(CLE_NOMINATIVE, b"%PDF", META_REMISE)
        with pytest.raises(filestore.StorageError) as er:
            dw.read(f"77/{CLE_NOMINATIVE}")

    assert str(ew.value) == "DocuWare : destination introuvable sur le stockage"
    assert str(er.value) == "DocuWare : document introuvable sur le stockage"
    _sans_fuite(str(ew.value))
    _sans_fuite(str(er.value))
    assert "remise#42 (doc#" in caplog.text and "docuware#77 (doc#" in caplog.text
    _sans_nom_dans_logs(caplog)


def test_docuware_armoire_champs_ca_et_reseau_neutres(monkeypatch, caplog):
    dw = _docuware_factice()
    dw._cabinet_id = None
    dw._raw = lambda *a, **k: (200, {}, json.dumps({"FileCabinet": []}).encode())
    with pytest.raises(filestore.StorageError) as ec:
        dw._cabinet()
    assert str(ec.value) == "DocuWare : armoire introuvable sur le stockage (KIKAN_DOCUWARE_CABINET)"
    _sans_fuite(str(ec.value))

    with pytest.raises(filestore.StorageError) as ef:
        storage_docuware.parse_fields('{"champ_secret_99": "VALEUR_SECRETE"}')
    assert str(ef.value) == "DocuWare : configuration des champs d'index invalide (KIKAN_DOCUWARE_FIELDS)"
    assert "champ_secret_99" not in str(ef.value)

    dw = _docuware_factice()
    dw._opener = types.SimpleNamespace(
        open=lambda *_a, **_k: (_ for _ in ()).throw(urllib.error.URLError(ConnectionRefusedError("refused")))
    )
    with caplog.at_level(logging.ERROR, logger="kikan.filestore.docuware"):
        with pytest.raises(filestore.StorageError) as en:
            dw._raw("GET", URL_INTERNE)
    assert str(en.value) == "DocuWare : stockage distant indisponible"
    assert "ConnectionRefusedError" in caplog.text
    _sans_nom_dans_logs(caplog)

    monkeypatch.setenv("KIKAN_DOCUWARE_CA_BUNDLE", CHEMIN_INTERNE)
    with pytest.raises(filestore.StorageError) as eca:
        filestore._ouvrir_contexte_tls("KIKAN_DOCUWARE_CA_BUNDLE", "DocuWare")
    assert str(eca.value) == "DocuWare : certificat d'autorit\u00e9 invalide ou introuvable (KIKAN_DOCUWARE_CA_BUNDLE)"
    _sans_fuite(str(eca.value))


# ------------------------------------------------------------------ 3. SharePoint

def _sharepoint_factice():
    sp = object.__new__(storage_sharepoint.SharePointBackend)
    sp.site = "stockage-interne.exemple.test:/sites/Secret"
    sp.library = NOM_BIBLIO
    sp.folder = "Kikan"
    sp.graph = "https://stockage-interne.exemple.test/v1.0"
    sp.authority = "https://stockage-interne.exemple.test/auth"
    sp._drive = "drive-secret-99"
    sp._token = "tok"
    sp._token_until = 9e12
    sp._lock = filestore.threading.Lock()
    return sp


@pytest.mark.parametrize("status,attendu", [
    (400, "SharePoint : op\u00e9ration refus\u00e9e par le stockage"),
    (403, "SharePoint : acc\u00e8s refus\u00e9 par le stockage"),
    (503, "SharePoint : stockage distant indisponible"),
])
def test_sharepoint_erreur_http_message_neutre_et_logs_sans_nom(monkeypatch, status, attendu, caplog):
    monkeypatch.setattr(storage_sharepoint.time, "sleep", lambda _s: None)
    sp = _sharepoint_factice()
    corps = json.dumps({
        "error": {"code": "itemLocked", "message": f"Locked {URL_INTERNE} ({CLE_NOMINATIVE})"},
    }).encode()
    sp._raw = lambda *a, **k: (status, {}, corps)

    with caplog.at_level(logging.ERROR, logger="kikan.filestore.sharepoint"):
        with pytest.raises(filestore.StorageError) as e:
            sp.write(CLE_NOMINATIVE, b"%PDF", META_REMISE)

    assert str(e.value) == attendu
    _sans_fuite(str(e.value), "itemLocked", "drive-secret-99")
    assert f"HTTP {status}" in caplog.text
    _sans_nom_dans_logs(caplog)


def test_sharepoint_404_ecriture_lecture_et_bibliotheque_neutres(caplog):
    sp = _sharepoint_factice()
    sp._raw = lambda *a, **k: (404, {}, b"")

    with caplog.at_level(logging.WARNING, logger="kikan.filestore.sharepoint"):
        with pytest.raises(filestore.StorageError) as ew:
            sp.write(CLE_NOMINATIVE, b"%PDF", META_REMISE)
        with pytest.raises(filestore.StorageError) as er:
            sp.read(CLE_NOMINATIVE)

    assert str(ew.value) == "SharePoint : destination introuvable sur le stockage"
    assert str(er.value) == "SharePoint : document introuvable sur le stockage"
    _sans_fuite(str(ew.value), "drive-secret-99")
    _sans_fuite(str(er.value), "drive-secret-99")
    assert "remise#42 (doc#" in caplog.text
    _sans_nom_dans_logs(caplog)

    sp._drive = None
    reponses = iter([
        (200, {}, json.dumps({"id": "site-1"}).encode()),
        (200, {}, json.dumps({"value": [{"id": "autre", "name": "Autre"}]}).encode()),
    ])
    sp._raw = lambda *a, **k: next(reponses)
    with pytest.raises(filestore.StorageError) as eb:
        sp._drive_id()
    assert str(eb.value) == "SharePoint : biblioth\u00e8que introuvable sur le stockage (KIKAN_SHAREPOINT_LIBRARY)"
    _sans_fuite(str(eb.value))


# ------------------------------------------------------------------ 4. WebDAV

def _webdav_factice():
    dav = object.__new__(filestore.WebDavBackend)
    dav.base_url = "https://stockage-interne.exemple.test/dav"
    dav._auth = ""
    return dav


@pytest.mark.parametrize("code,attendu", [
    (401, "Partage WebDAV : acc\u00e8s refus\u00e9 par le stockage (HTTP 401)"),
    (403, "Partage WebDAV : acc\u00e8s refus\u00e9 par le stockage"),
    (500, "Partage WebDAV : stockage distant indisponible"),
    (400, "Partage WebDAV : op\u00e9ration refus\u00e9e par le stockage"),
    (302, "Partage WebDAV : acc\u00e8s redirig\u00e9 (redirection non suivie, v\u00e9rifiez KIKAN_WEBDAV_URL)"),
])
def test_webdav_erreurs_http_neutres_et_logs(code, attendu, caplog):
    dav = _webdav_factice()
    err = urllib.error.HTTPError(URL_INTERNE, code, "Reason", {}, io.BytesIO(b""))
    dav._opener = types.SimpleNamespace(open=lambda *_a, **_k: (_ for _ in ()).throw(err))

    with caplog.at_level(logging.ERROR, logger="kikan.filestore"):
        with pytest.raises(filestore.StorageError) as e:
            dav.write(CLE_NOMINATIVE, b"%PDF", META_REMISE)

    assert str(e.value) == attendu
    _sans_fuite(str(e.value))
    assert f"HTTP {code}" in caplog.text
    _sans_nom_dans_logs(caplog)


def test_webdav_404_ecriture_lecture_et_reseau_neutres(caplog):
    dav = _webdav_factice()
    err404 = urllib.error.HTTPError(URL_INTERNE, 404, "Not Found", {}, io.BytesIO(b""))
    dav._opener = types.SimpleNamespace(open=lambda *_a, **_k: (_ for _ in ()).throw(err404))

    with caplog.at_level(logging.WARNING, logger="kikan.filestore"):
        with pytest.raises(filestore.StorageError) as ew:
            dav.write(CLE_NOMINATIVE, b"%PDF", META_REMISE)
        with pytest.raises(filestore.StorageError) as er:
            dav.read(CLE_NOMINATIVE)

    assert str(ew.value) == "Partage WebDAV : destination introuvable sur le stockage"
    assert str(er.value) == "Partage WebDAV : document introuvable sur le stockage"
    _sans_fuite(str(ew.value))
    _sans_fuite(str(er.value))
    assert "remise#42 (doc#" in caplog.text
    _sans_nom_dans_logs(caplog)

    dav._opener = types.SimpleNamespace(
        open=lambda *_a, **_k: (_ for _ in ()).throw(urllib.error.URLError(TimeoutError("timed out")))
    )
    with pytest.raises(filestore.StorageError) as en:
        dav.read(CLE_NOMINATIVE)
    assert str(en.value) == "Partage WebDAV : stockage distant injoignable"
    _sans_fuite(str(en.value), "TimeoutError")


# ------------------------------------------------------------------ 5. SMB

def _smb_factice():
    smb = object.__new__(filestore.SmbBackend)
    smb.server = "srv-interne.local"
    smb.share = "partage-secret"
    smb.base = "remises"
    smb.user = "svc"
    smb.password = "secret"
    smb.domain = ""
    smb.port = 445
    smb.encrypt = True
    smb.deadline = 5
    smb._registered = True
    smb._lock = filestore.threading.Lock()
    smb._reset = lambda: None
    return smb


class _FakeLogonFailure(Exception):
    pass


class _FakeAccessDenied(Exception):
    pass


class _FakeBadNetworkName(Exception):
    pass


class _FakeObjectPathNotFound(Exception):
    pass


class _FakeInternalSmbError(Exception):
    pass


@pytest.mark.parametrize("cls,attendu", [
    (_FakeLogonFailure, "Partage SMB : authentification refus\u00e9e par le stockage"),
    (_FakeAccessDenied, "Partage SMB : acc\u00e8s refus\u00e9 par le stockage"),
    (_FakeBadNetworkName, "Partage SMB : stockage distant indisponible"),
    (_FakeObjectPathNotFound, "Partage SMB : document introuvable sur le stockage"),
    (_FakeInternalSmbError, "Partage SMB : stockage distant indisponible"),
])
def test_smb_erreurs_neutres_et_logs_sans_unc_ni_nom(cls, attendu, caplog):
    smb = _smb_factice()
    smb._smbclient = lambda: (_ for _ in ()).throw(cls(f"echec sur {UNC_INTERNE}"))

    with caplog.at_level(logging.ERROR, logger="kikan.filestore"):
        with pytest.raises(filestore.StorageError) as e:
            smb.write(CLE_NOMINATIVE, b"%PDF", META_REMISE)

    assert str(e.value) == attendu
    _sans_fuite(str(e.value), cls.__name__)
    assert cls.__name__ in caplog.text
    _sans_nom_dans_logs(caplog)
    assert "srv-interne.local" not in caplog.text


def test_smb_404_ecriture_et_lecture_sans_unc_ni_nom(caplog):
    smb = _smb_factice()
    exc = FileNotFoundError(errno.ENOENT, "No such file", UNC_INTERNE)
    smb._smbclient = lambda: types.SimpleNamespace(
        makedirs=lambda *_a, **_k: (_ for _ in ()).throw(exc),
        open_file=lambda *_a, **_k: (_ for _ in ()).throw(exc),
    )

    with caplog.at_level(logging.WARNING, logger="kikan.filestore"):
        with pytest.raises(filestore.StorageError) as ew:
            smb.write(CLE_NOMINATIVE, b"%PDF", META_REMISE)
        with pytest.raises(filestore.StorageError) as er:
            smb.read(CLE_NOMINATIVE)

    assert str(ew.value) == "Partage SMB : destination introuvable sur le stockage"
    assert str(er.value) == "Partage SMB : document introuvable sur le stockage"
    _sans_fuite(str(ew.value))
    _sans_fuite(str(er.value))
    assert "remise#42 (doc#" in caplog.text
    _sans_nom_dans_logs(caplog)
    assert "srv-interne.local" not in caplog.text


def test_smb_port_invalide_neutre(monkeypatch):
    monkeypatch.setenv("KIKAN_SMB_PORT", "pas-un-entier")
    with pytest.raises(filestore.StorageError) as e:
        filestore._entier_env("KIKAN_SMB_PORT", 445, "Partage SMB")
    assert str(e.value) == "Partage SMB : param\u00e8tre KIKAN_SMB_PORT invalide"
    assert "pas-un-entier" not in str(e.value)


# ------------------------------------------------------------------ 6. Depot et lecture de charte (ecran et /v1)

class _FausseSessionCharte:
    def __init__(self):
        self.rolled_back = False

    def exec(self, _q):
        return types.SimpleNamespace(all=lambda: [], first=lambda: None)

    def add(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = 77

    def flush(self):
        pass

    def commit(self):
        pass

    def rollback(self):
        self.rolled_back = True

    def refresh(self, _obj):
        pass

    def get(self, _cls, _id):
        return None


def test_charte_depot_ecran_erreur_moteur_distant_neutre(monkeypatch, caplog):
    session = _FausseSessionCharte()
    exc = filestore.StorageError("Partage WebDAV : stockage distant indisponible")
    monkeypatch.setattr(route_policies.charte, "normalize", lambda *_a, **_k: ("pdf", b"%PDF-1.4", 1))
    monkeypatch.setattr(route_policies.charte, "next_version", lambda *_a, **_k: 1)
    monkeypatch.setattr(route_policies, "store_document", lambda *_a, **_k: (_ for _ in ()).throw(exc))
    monkeypatch.setattr(route_policies, "delete_document", lambda *_a, **_k: True)
    fichier = types.SimpleNamespace(filename="charte.pdf", file=io.BytesIO(b"%PDF-1.4"))
    compte = types.SimpleNamespace(username="admin")

    with caplog.at_level(logging.ERROR, logger="kikan.filestore"):
        with pytest.raises(HTTPException) as err:
            route_policies.upload_policy(
                file=fichier, titre="Charte", entite_id=None,
                session=session, account=compte, scope=Scope(globale=True),
            )

    assert err.value.status_code == 503
    assert err.value.detail == "D\u00e9p\u00f4t de la charte impossible : Partage WebDAV : stockage distant indisponible"
    assert session.rolled_back is True
    _sans_fuite(err.value.detail)
    _sans_nom_dans_logs(caplog)


def test_charte_depot_v1_erreur_moteur_distant_neutre(monkeypatch, caplog):
    session = _FausseSessionCharte()
    session.info = {}
    exc = filestore.StorageError("DocuWare : stockage distant indisponible")
    monkeypatch.setattr(apparence_chartes_api.charte, "normalize", lambda *_a, **_k: ("pdf", b"%PDF-1.4", 1))
    monkeypatch.setattr(apparence_chartes_api.charte, "next_version", lambda *_a, **_k: 1)
    monkeypatch.setattr(apparence_chartes_api, "store_document", lambda *_a, **_k: (_ for _ in ()).throw(exc))
    monkeypatch.setattr(apparence_chartes_api, "delete_document", lambda *_a, **_k: True)
    item = {
        "titre": "Charte",
        "nom_fichier": "charte.pdf",
        "contenu_base64": base64.b64encode(b"%PDF-1.4").decode("ascii"),
    }

    with caplog.at_level(logging.ERROR, logger="kikan.filestore"):
        with pytest.raises(arrivees.Refus) as err:
            apparence_chartes_api.deposer_charte(
                session, Scope(globale=True), item,
                profil="informatique", account=types.SimpleNamespace(username="admin"),
                acteur="api:assistant", simulation=False,
            )

    assert err.value.code == 503
    assert err.value.message == "D\u00e9p\u00f4t de la charte impossible : DocuWare : stockage distant indisponible"
    _sans_fuite(err.value.message)
    _sans_nom_dans_logs(caplog)


def test_charte_lecture_ecran_et_v1_message_neutre(monkeypatch):
    err_dist = filestore.StorageError("SharePoint : acc\u00e8s refus\u00e9 par le stockage")
    monkeypatch.setattr(route_policies, "read_document", lambda *_a, **_k: (_ for _ in ()).throw(err_dist))
    monkeypatch.setattr(apparence_chartes_api, "read_document", lambda *_a, **_k: (_ for _ in ()).throw(err_dist))
    p = types.SimpleNamespace(id=5, fichier_ref="sharepoint:chartes/5/charte.pdf", source_ref="sharepoint:chartes/5/origine.pdf",
                              entite_id=None, sha256="x", source_sha256="x", format_source="pdf")

    with pytest.raises(HTTPException) as e1:
        route_policies.read_pdf(p)
    assert e1.value.status_code == 503
    assert e1.value.detail == "Charte inaccessible sur le stockage : SharePoint : acc\u00e8s refus\u00e9 par le stockage"

    monkeypatch.setattr(apparence_chartes_api, "_trouver_charte", lambda *_a, **_k: p)
    with pytest.raises(arrivees.Refus) as e2:
        apparence_chartes_api.lire_fichier_charte(None, Scope(globale=True), 5)
    assert e2.value.code == 503
    assert e2.value.message == "Charte inaccessible sur le stockage : SharePoint : acc\u00e8s refus\u00e9 par le stockage"

    with pytest.raises(arrivees.Refus) as e3:
        apparence_chartes_api.lire_source_charte(None, Scope(globale=True), 5, profil="informatique")
    assert e3.value.code == 503
    assert e3.value.message == "Fichier inaccessible sur le stockage : SharePoint : acc\u00e8s refus\u00e9 par le stockage"
