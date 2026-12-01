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
"""Messages d'erreur du stockage : jamais de chemin de fichier renvoye a l'appelant ni ecrit dans l'audit (alertes CodeQL
py/stack-trace-exposure n. 22 a 26). Stockage local dans un dossier temporaire ; les erreurs systeme sont provoquees
par des doubles poses sur le seul module filestore : son `os` est remplace par un espace qui delegue au vrai module,
le reste du processus garde os et open d'origine."""
import errno
import os
import types

import pytest

from app import filestore

CHEMIN = "/zz-test-secret/dossier-interne/fichier.pdf"
ACCES_REFUSE = PermissionError(errno.EACCES, "Permission denied", CHEMIN)


def _leve(exc):
    def _f(*_a, **_k):
        raise exc
    return _f


class _OsDouble(types.SimpleNamespace):
    """`os` vu par filestore : tout est delegue au vrai module, sauf les fonctions remplacees par le test."""
    def __getattr__(self, nom):
        return getattr(os, nom)


@pytest.fixture
def faux_os(monkeypatch):
    double = _OsDouble()
    monkeypatch.setattr(filestore, "os", double)
    return double


@pytest.fixture
def local(tmp_path):
    return filestore.LocalBackend(root=str(tmp_path))


def _message(appel):
    with pytest.raises(filestore.StorageError) as e:
        appel()
    return str(e.value)


# --- Libelle de la cause ---

def test_cause_libelle_standard_sans_chemin():
    assert filestore._cause_systeme(ACCES_REFUSE) == os.strerror(errno.EACCES)


@pytest.mark.parametrize("exc", [OSError("echec sur " + CHEMIN), OSError(None, CHEMIN), BlockingIOError()])
def test_cause_sans_errno_donne_le_seul_type(exc):
    m = filestore._cause_systeme(exc)
    assert m == type(exc).__name__
    assert "zz-test-secret" not in m


# --- Ecriture ---

def test_ecriture_dossier_impossible_a_creer(local, faux_os):
    setattr(faux_os, "makedirs", _leve(ACCES_REFUSE))
    m = _message(lambda: local.write("zz/test.pdf", b"x"))
    assert m == "\u00c9criture locale impossible : " + os.strerror(errno.EACCES)


def test_ecriture_echec_sans_libelle(local, faux_os):
    setattr(faux_os, "replace", _leve(OSError("echec sur " + CHEMIN)))
    m = _message(lambda: local.write("zz/test.pdf", b"x"))
    assert m == "\u00c9criture locale impossible : OSError"


def test_ecriture_nettoyage_du_temporaire_en_echec(local, faux_os):
    """Le fichier temporaire existe et sa suppression echoue aussi : l'erreur d'origine reste, sans chemin."""
    setattr(faux_os, "replace", _leve(OSError(errno.ENOSPC, "No space left on device", CHEMIN)))
    setattr(faux_os, "remove", _leve(OSError(errno.EBUSY, "Device busy", CHEMIN + ".tmp")))
    m = _message(lambda: local.write("zz/test.pdf", b"x"))
    assert m == "\u00c9criture locale impossible : " + os.strerror(errno.ENOSPC)


# --- Lecture et suppression ---

def test_lecture_acces_refuse(local, tmp_path, monkeypatch):
    (tmp_path / "zz").mkdir()
    (tmp_path / "zz" / "test.pdf").write_bytes(b"x")
    monkeypatch.setattr(filestore, "open", _leve(ACCES_REFUSE), raising=False)
    assert _message(lambda: local.read("zz/test.pdf")) == "Lecture locale impossible : " + os.strerror(errno.EACCES)


def test_lecture_document_absent(local):
    assert _message(lambda: local.read("zz/absent.pdf")) == "Document introuvable"


def test_suppression_echec_sans_libelle(local, faux_os):
    setattr(faux_os, "remove", _leve(OSError("echec sur " + CHEMIN)))
    assert _message(lambda: local.delete("zz/test.pdf")) == "Suppression locale impossible : OSError"


def test_suppression_document_deja_absent(local):
    local.delete("zz/absent.pdf")


# --- Filtre commun et audit du depot differe ---

def test_filtre_commun_generique_pour_une_erreur_inattendue():
    m = filestore._motif_erreur(FileNotFoundError(errno.ENOENT, "No such file", r"\\serveur\partage\zz-test-secret"))
    assert m == filestore._GENERIC_STORAGE_ERROR


@pytest.mark.parametrize("fonction,profil", [("store_document", None), ("store_attachment", "attachments")])
def test_audit_du_depot_differe_sans_chemin(monkeypatch, tmp_path, fonction, profil):
    traces = []
    monkeypatch.setattr("app.audit.audit", lambda *a, **k: traces.append(k.get("detail", "")))
    monkeypatch.setattr(filestore, "_push_verified", _leve(FileNotFoundError(errno.ENOENT, "No such file", CHEMIN)))
    monkeypatch.setattr(filestore, "get_backend", lambda *_a, **_k: filestore.LocalBackend(root=str(tmp_path)))
    if profil:
        monkeypatch.setattr(filestore, "attachments_active_name", lambda: "smb")
    else:
        monkeypatch.setattr(filestore, "target_for", lambda _k: "smb")
    getattr(filestore, fonction)("zz/test.pdf", b"x", {})
    assert traces == ["smb: FileNotFoundError : " + os.strerror(errno.ENOENT)], traces


def test_motif_audit():
    assert filestore._motif_audit(filestore.StorageError("Partage SMB : lecture impossible (Timeout)")) == \
        "Partage SMB : lecture impossible (Timeout)"
    assert filestore._motif_audit(OSError("echec sur " + CHEMIN)) == "OSError"
    assert filestore._motif_audit(RuntimeError("detail " + CHEMIN)) == "RuntimeError"


def test_motif_audit_ne_journalise_rien(caplog):
    filestore._motif_audit(RuntimeError("detail " + CHEMIN))
    assert not caplog.records
