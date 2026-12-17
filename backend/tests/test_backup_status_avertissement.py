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

"""GET /backup/status : l'avertissement « ancienne cle de scellement en clair » ecrit par la sauvegarde est repris tel quel."""
import json
from datetime import datetime, timedelta

import pytest

from app.routers import backup_admin


@pytest.fixture
def etat_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("KIKAN_BACKUP_STATUS_DIR", str(tmp_path))
    return tmp_path


def _ecrire(dossier, **champs):
    base = {"dernier_succes": datetime.utcnow().replace(microsecond=0).isoformat(), "fichier": "kikan-20260101-000000.tar.gz.age",
            "taille": 1234, "conserves": 1, "supprimees": 0, "destination": "dossier /backups", "duree_s": 3,
            "dernier_echec": None, "message": None}
    (dossier / "status.json").write_text(json.dumps({**base, **champs}))


def test_avertissement_cle_en_clair_est_expose_sans_declencher_l_alerte_de_retard(etat_dir):
    _ecrire(etat_dir, avertissement="cle_en_clair")
    etat = backup_admin.status()
    assert etat["avertissement"] == "cle_en_clair"
    assert etat["alerte"] is False  # la sauvegarde elle-meme est a jour : l'avertissement est un signal distinct


def test_sans_avertissement_le_champ_est_vide_et_le_reste_ne_change_pas(etat_dir):
    _ecrire(etat_dir, avertissement=None)
    etat = backup_admin.status()
    assert etat["avertissement"] is None and etat["alerte"] is False and etat["configure"] is True


def test_ancien_fichier_d_etat_sans_le_champ_reste_lisible(etat_dir):
    _ecrire(etat_dir)
    assert backup_admin.status()["avertissement"] is None


def test_un_code_inconnu_n_est_jamais_repris(etat_dir):
    _ecrire(etat_dir, avertissement="<script>alert(1)</script>")
    assert backup_admin.status()["avertissement"] is None


def test_l_avertissement_s_ajoute_a_une_alerte_de_retard_sans_la_masquer(etat_dir):
    ancien = (datetime.utcnow() - timedelta(hours=100)).replace(microsecond=0).isoformat()
    _ecrire(etat_dir, avertissement="cle_en_clair", dernier_succes=ancien)
    etat = backup_admin.status()
    assert etat["alerte"] is True and etat["avertissement"] == "cle_en_clair"
