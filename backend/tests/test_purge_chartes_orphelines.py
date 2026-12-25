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

"""Tests unitaires (sans base) de la purge des fichiers de chartes orphelins (> 24 h)."""
from datetime import datetime, timedelta, timezone
import os

import pytest

from app import filestore, purge


class _FausseResultat:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _FausseSession:
    def __init__(self, refs):
        self._refs = refs

    def exec(self, _stmt):
        return _FausseResultat(self._refs)

    def commit(self):
        return None


def _ecrire_avec_age(backend: filestore.LocalBackend, key: str, contenu: bytes, mtime_utc: datetime) -> str:
    backend.write(key, contenu)
    path = backend._path(key)
    ts = mtime_utc.replace(tzinfo=timezone.utc).timestamp()
    os.utime(path, (ts, ts))
    return path


def test_purger_chartes_orphelines_supprime_vieux_conserve_references_et_recents(tmp_path, monkeypatch):
    local = filestore.LocalBackend(root=str(tmp_path))
    monkeypatch.setattr(filestore, "ACTIVE", "local")
    monkeypatch.setattr(filestore, "LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(filestore, "get_backend", lambda name, profile="default": local)

    audits = []
    monkeypatch.setattr(purge, "sceller",
                        lambda _s, traces, **_kw: audits.extend((t["actor"], t["action"], {"detail": t.get("detail")}) for t in traces))
    monkeypatch.setattr(purge, "audit", lambda actor, action, **kw: audits.append((actor, action, kw)))

    maintenant = datetime(2026, 11, 30, 12, 0, 0)
    vieux = maintenant - timedelta(hours=25)
    limite_exacte = maintenant - timedelta(hours=24)
    recent = maintenant - timedelta(hours=2)

    p_orphelin_vieux = _ecrire_avec_age(local, "chartes/901/charte.pdf", b"%PDF-old-orphan", vieux)
    p_source_orphelin_vieux = _ecrire_avec_age(local, "chartes/901/origine.docx", b"PK-old-orphan", vieux)
    p_orphelin_recent = _ecrire_avec_age(local, "chartes/902/charte.pdf", b"%PDF-recent", recent)
    p_orphelin_limite = _ecrire_avec_age(local, "chartes/903/charte.pdf", b"%PDF-boundary", limite_exacte)
    p_ref_pdf = _ecrire_avec_age(local, "chartes/10/charte.pdf", b"%PDF-known", vieux)
    p_ref_src = _ecrire_avec_age(local, "chartes/10/origine.docx", b"PK-known", vieux)
    p_hors_chartes = _ecrire_avec_age(local, "2026/remise_1.pdf", b"%PDF-other", vieux)

    session = _FausseSession([
        ("local:chartes/10/charte.pdf", "local:chartes/10/origine.docx"),
    ])

    res = purge.purger_chartes_orphelines(session, now=maintenant)

    assert res == {"supprimes": 2, "conserves": 2, "recents": 2, "echecs": 0}
    assert not os.path.exists(p_orphelin_vieux)
    assert not os.path.exists(p_source_orphelin_vieux)
    assert not os.path.exists(os.path.dirname(p_orphelin_vieux))
    assert os.path.isdir(os.path.join(str(tmp_path), "chartes"))
    assert os.path.exists(p_orphelin_recent)
    assert os.path.exists(p_orphelin_limite)
    assert os.path.exists(p_ref_pdf)
    assert os.path.exists(p_ref_src)
    assert os.path.exists(p_hors_chartes)
    assert audits == [
        ("systeme", "purge_chartes_orphelines_demande", {"detail": "2 fichier(s)"}),
        ("systeme", "purge_chartes_orphelines", {"detail": "2 fichier(s)"}),
    ]


def test_purger_chartes_orphelines_sans_rien_a_supprimer_ne_journalise_pas(tmp_path, monkeypatch):
    local = filestore.LocalBackend(root=str(tmp_path))
    monkeypatch.setattr(filestore, "ACTIVE", "local")
    monkeypatch.setattr(filestore, "LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(filestore, "get_backend", lambda name, profile="default": local)

    audits = []
    monkeypatch.setattr(purge, "sceller",
                        lambda _s, traces, **_kw: audits.extend((t["actor"], t["action"], {"detail": t.get("detail")}) for t in traces))
    monkeypatch.setattr(purge, "audit", lambda actor, action, **kw: audits.append((actor, action, kw)))

    maintenant = datetime(2026, 11, 30, 12, 0, 0)
    _ecrire_avec_age(local, "chartes/20/charte.pdf", b"%PDF-known", maintenant - timedelta(days=5))
    session = _FausseSession([("local:chartes/20/charte.pdf", None)])

    res = purge.purger_chartes_orphelines(session, now=maintenant)

    assert res == {"supprimes": 0, "conserves": 1, "recents": 0, "echecs": 0}
    assert audits == []


def _brancher_local(tmp_path, monkeypatch) -> filestore.LocalBackend:
    local = filestore.LocalBackend(root=str(tmp_path))
    monkeypatch.setattr(filestore, "ACTIVE", "local")
    monkeypatch.setattr(filestore, "LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(filestore, "get_backend", lambda name, profile="default": local)
    monkeypatch.setattr(purge, "sceller", lambda *_a, **_kw: None)
    monkeypatch.setattr(purge, "audit", lambda *a, **kw: None)
    return local


def _lien_symbolique(cible: str, lien: str) -> None:
    try:
        os.symlink(cible, lien)
    except (OSError, NotImplementedError):
        pytest.skip("liens symboliques indisponibles sur cette plateforme")


def test_purge_ne_suit_pas_un_dossier_chartes_qui_est_un_lien_symbolique(tmp_path, monkeypatch):
    local = _brancher_local(tmp_path, monkeypatch)
    maintenant = datetime(2026, 11, 30, 12, 0, 0)
    p_signature = _ecrire_avec_age(local, "signatures/1/remise.pdf", b"%PDF-signature", maintenant - timedelta(days=5))
    _lien_symbolique(os.path.join(str(tmp_path), "signatures"), os.path.join(str(tmp_path), "chartes"))

    res = purge.purger_chartes_orphelines(_FausseSession([]), now=maintenant)

    assert res["supprimes"] == 0
    assert os.path.exists(p_signature)
    assert local.list_prefix("chartes/") == []


def test_purge_ignore_un_fichier_lien_symbolique_vers_l_exterieur_de_chartes(tmp_path, monkeypatch):
    local = _brancher_local(tmp_path, monkeypatch)
    maintenant = datetime(2026, 11, 30, 12, 0, 0)
    p_exterieur = _ecrire_avec_age(local, "2026/remise_1.pdf", b"%PDF-other", maintenant - timedelta(days=5))
    os.makedirs(os.path.join(str(tmp_path), "chartes", "904"))
    _lien_symbolique(p_exterieur, os.path.join(str(tmp_path), "chartes", "904", "charte.pdf"))

    res = purge.purger_chartes_orphelines(_FausseSession([]), now=maintenant)

    assert res["supprimes"] == 0
    assert os.path.exists(p_exterieur)


def test_purge_refuse_toute_reference_listee_hors_de_chartes(tmp_path, monkeypatch):
    _brancher_local(tmp_path, monkeypatch)
    supprimees = []
    monkeypatch.setattr(purge, "lister_documents",
                        lambda prefix: [("local:2026/remise_1.pdf", datetime(2020, 1, 1))])
    monkeypatch.setattr(purge, "delete_document", lambda ref: supprimees.append(ref) or True)

    res = purge.purger_chartes_orphelines(_FausseSession([]), now=datetime(2026, 11, 30, 12, 0, 0))

    assert res["supprimes"] == 0 and supprimees == []


def test_lister_documents_ignore_un_moteur_distant_sans_listage(monkeypatch):
    class _MoteurDistant:
        name = "smb"

    monkeypatch.setattr(filestore, "target_for", lambda key: "smb")
    monkeypatch.setattr(filestore, "get_backend",
                        lambda name, profile="default": _MoteurDistant() if name == "smb" else filestore.LocalBackend(root="/nonexistent-kikan"))

    assert filestore.lister_documents("chartes/") == []
