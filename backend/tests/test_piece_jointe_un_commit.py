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

"""La piece jointe se valide en un seul commit, puis n'est plus relue (ordre des verrous, app/ordre_verrous.py)."""
from __future__ import annotations


class _Session:
    def __init__(self):
        self.journal: list[str] = []

    def __getattr__(self, nom):
        if nom not in ("add", "flush", "refresh", "expunge", "commit"):
            raise AttributeError(nom)
        return lambda *a, **k: self.journal.append(nom)


def test_un_seul_commit_apres_detachement(monkeypatch):
    """Un commit au milieu rendrait les verrous avant la fin : une suppression effacerait la piece relue ensuite (500)."""
    from app import attachments, filestore

    monkeypatch.setattr(attachments, "lister_pieces_jointes", lambda *a: [])
    monkeypatch.setattr(attachments, "taille_max_mio", lambda s: 1)
    monkeypatch.setattr(attachments, "plafond_global_mio", lambda s: 1)
    monkeypatch.setattr(attachments, "max_fichiers_par_ticket", lambda s: 5)
    monkeypatch.setattr(attachments, "volume_total_octets", lambda s: 0)
    monkeypatch.setattr(attachments, "valider_et_preparer", lambda *a: (b"x", "text/plain", "txt", "x.txt"))
    monkeypatch.setattr(filestore, "archive_disk_free_bytes", lambda: None)
    monkeypatch.setattr(filestore, "store_attachment", lambda *a: "ref")
    monkeypatch.setattr(attachments, "audit", lambda *a, **k: None)
    session = _Session()

    attachments.ajouter_piece_jointe(session, None, entity_type="ticket", entity_id=1, filename="x.txt", data=b"x",
                                     target_audit="ZZ-1", actor_name="zz")

    assert session.journal == ["add", "flush", "refresh", "expunge", "commit"]
