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


"""Alerte sur un rapport de revue scelle altere : anti-rafale, contenu de l'e-mail, trace toujours ecrite."""
from datetime import datetime, timedelta

import pytest

from app import rapport_alerte as alerte

MAINTENANT = datetime(2026, 7, 14, 10, 30)   # UTC : 12:30 a Paris (heure d'ete)


def test_anti_rafale_une_alerte_par_periode():
    assert alerte.alerte_due(None, MAINTENANT)
    assert not alerte.alerte_due(MAINTENANT - timedelta(hours=1), MAINTENANT)
    assert not alerte.alerte_due(MAINTENANT - alerte.ANTI_RAFALE + timedelta(seconds=1), MAINTENANT)
    assert alerte.alerte_due(MAINTENANT - alerte.ANTI_RAFALE, MAINTENANT)


def test_message_numero_date_locale_et_lien_seulement(monkeypatch):
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")
    sujet, corps = alerte.message(42, MAINTENANT, "https://kikan.exemple.test")
    assert "revue n\u00b0 42" in sujet and "Revue : n\u00b0 42" in corps
    assert "14/07/2026 12:30" in corps
    assert "https://kikan.exemple.test/revues" in corps
    assert "aucune donn\u00e9e de salari\u00e9" in corps
    assert "@" not in corps and "matricule" not in corps.lower()


def test_message_sans_adresse_publique_lien_relatif():
    _, corps = alerte.message(7, MAINTENANT, "")
    assert "Consulter dans Kikan : /revues" in corps


class _Cfg:
    def __init__(self, actif, pret):
        self.actif, self.pret = actif, pret


@pytest.fixture
def espions(monkeypatch):
    traces, fils, reserves = [], [], []
    monkeypatch.setattr(alerte, "audit", lambda acteur, action, **kw: traces.append((acteur, action, kw)))
    monkeypatch.setattr(alerte.tickets, "destinataires_alerte_securite", lambda session: ["it@exemple.test"])

    class _Fil:
        def __init__(self, target, args, daemon, name):
            fils.append(args)

        def start(self):
            pass

    monkeypatch.setattr(alerte.threading, "Thread", _Fil)
    monkeypatch.setattr(alerte, "_reserver_alerte", lambda session, revue_id, n, maintenant: reserves.append(revue_id) or True)
    return traces, fils, reserves


def test_trace_toujours_ecrite_sans_texte_libre(espions, monkeypatch):
    traces, fils, _ = espions
    monkeypatch.setattr(alerte.mailer, "load_config", lambda session: _Cfg(False, True))
    assert alerte.signaler(None, 5, "api:outil", "pour compte, delegation 3") is False
    assert traces == [("api:outil", alerte.ACTION_DETECTION,
                       {"target": "revues/5", "status": 409, "detail": "pour compte, delegation 3"})]
    assert fils == []


def test_alerte_preparee_quand_les_e_mails_sont_prets(espions, monkeypatch):
    traces, fils, reserves = espions
    monkeypatch.setattr(alerte.mailer, "load_config", lambda session: _Cfg(True, True))
    assert alerte.signaler(None, 9, "admin") is True
    assert reserves == [9] and len(fils) == 1
    _cfg, destinataires, sujet, corps, revue_id = fils[0]
    assert destinataires == ["it@exemple.test"] and revue_id == 9 and "revue n\u00b0 9" in sujet and "n\u00b0 9" in corps


def test_anti_rafale_refuse_aucun_e_mail(espions, monkeypatch):
    traces, fils, _ = espions
    monkeypatch.setattr(alerte.mailer, "load_config", lambda session: _Cfg(True, True))
    monkeypatch.setattr(alerte, "_reserver_alerte", lambda *a: False)
    assert alerte.signaler(None, 9, "admin") is False
    assert len(traces) == 1 and fils == []
