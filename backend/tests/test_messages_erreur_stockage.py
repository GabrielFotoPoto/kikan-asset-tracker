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
"""Messages d'erreur du stockage local : jamais de chemin de fichier renvoye a l'appelant (alertes CodeQL
py/stack-trace-exposure). Les appels systeme sont remplaces par des doubles : aucune ecriture sur disque."""
import builtins
import errno
import os

import pytest

from app import filestore

CHEMIN = "/zz-test-secret/dossier-interne/fichier.pdf"
OPERATIONS = {
    "ecriture": (lambda b: b.write("zz/test.pdf", b"x"), "Écriture locale impossible"),
    "lecture": (lambda b: b.read("zz/test.pdf"), "Lecture locale impossible"),
    "suppression": (lambda b: b.delete("zz/test.pdf"), "Suppression locale impossible"),
}


def _leve(exc):
    def _f(*_a, **_k):
        raise exc
    return _f


@pytest.fixture
def systeme_en_echec(monkeypatch):
    """Fait lever `exc` par open, os.replace et os.remove ; renvoie le message de la StorageError obtenue."""
    def message(appel, exc):
        for cible, nom in ((builtins, "open"), (os, "replace"), (os, "remove")):
            monkeypatch.setattr(cible, nom, _leve(exc))
        monkeypatch.setattr(os, "makedirs", lambda *_a, **_k: None)
        monkeypatch.setattr(os.path, "exists", lambda *_a, **_k: False)
        try:
            appel(filestore.LocalBackend(root="/zz-test-secret"))
        except filestore.StorageError as e:
            return str(e)
        finally:
            monkeypatch.undo()
        return None
    return message


@pytest.mark.parametrize("operation", OPERATIONS)
def test_erreur_sans_libelle_ne_renvoie_que_le_type(systeme_en_echec, operation):
    appel, prefixe = OPERATIONS[operation]
    m = systeme_en_echec(appel, OSError("echec interne sur " + CHEMIN))
    assert m == prefixe + " : OSError"
    assert "zz-test-secret" not in m


@pytest.mark.parametrize("operation", OPERATIONS)
def test_erreur_classique_renvoie_le_libelle_sans_le_chemin(systeme_en_echec, operation):
    appel, prefixe = OPERATIONS[operation]
    m = systeme_en_echec(appel, PermissionError(errno.EACCES, "Permission denied", CHEMIN))
    assert m == prefixe + " : Permission denied"


def test_lecture_document_absent_message_fixe(systeme_en_echec):
    m = systeme_en_echec(OPERATIONS["lecture"][0], FileNotFoundError(errno.ENOENT, "No such file or directory", CHEMIN))
    assert m == "Document introuvable"


def test_suppression_document_deja_absent_sans_erreur(systeme_en_echec):
    assert systeme_en_echec(OPERATIONS["suppression"][0],
                            FileNotFoundError(errno.ENOENT, "No such file or directory", CHEMIN)) is None


def test_cause_systeme():
    assert filestore._cause_systeme(OSError("x " + CHEMIN)) == "OSError"
    assert filestore._cause_systeme(PermissionError(errno.EACCES, "Permission denied", CHEMIN)) == "Permission denied"


def test_filtre_commun_generique_pour_une_erreur_inattendue():
    m = filestore._motif_erreur(RuntimeError("detail interne " + CHEMIN))
    assert m == filestore._GENERIC_STORAGE_ERROR
    assert "zz-test-secret" not in m
