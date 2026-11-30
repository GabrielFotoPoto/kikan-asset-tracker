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
    assert audits == [("systeme", "purge_chartes_orphelines", {"detail": "2 fichier(s)"})]


def test_purger_chartes_orphelines_sans_rien_a_supprimer_ne_journalise_pas(tmp_path, monkeypatch):
    local = filestore.LocalBackend(root=str(tmp_path))
    monkeypatch.setattr(filestore, "ACTIVE", "local")
    monkeypatch.setattr(filestore, "LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(filestore, "get_backend", lambda name, profile="default": local)

    audits = []
    monkeypatch.setattr(purge, "audit", lambda actor, action, **kw: audits.append((actor, action, kw)))

    maintenant = datetime(2026, 11, 30, 12, 0, 0)
    _ecrire_avec_age(local, "chartes/20/charte.pdf", b"%PDF-known", maintenant - timedelta(days=5))
    session = _FausseSession([("local:chartes/20/charte.pdf", None)])

    res = purge.purger_chartes_orphelines(session, now=maintenant)

    assert res == {"supprimes": 0, "conserves": 1, "recents": 0, "echecs": 0}
    assert audits == []
