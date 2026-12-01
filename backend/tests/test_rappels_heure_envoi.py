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

"""Heure d'envoi des rappels par e-mail : interpretee dans le fuseau de l'organisation (Europe/Paris par defaut), pas
dans celui du conteneur (UTC). Heures UTC naives comme le stockage ; le planificateur passe toutes les 5 minutes."""
import os
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# app.auth refuse de se charger sans cle de session solide hors developpement : cle jetable propre a ce processus de test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app.reminders import creneau_local, rapport_du, rappels_dus  # noqa: E402

PARIS = ZoneInfo("Europe/Paris")
PAS_DU_PLANIFICATEUR = timedelta(minutes=5)


@pytest.fixture(autouse=True)
def fuseau_par_defaut(monkeypatch):
    monkeypatch.delenv("KIKAN_TIMEZONE", raising=False)


def envois_simules(debut_utc: datetime, fin_utc: datetime, heure: int) -> list[datetime]:
    """Rejoue le planificateur pas a pas et rend les instants (UTC naifs) ou le cycle quotidien part."""
    envois, dernier_cycle, maintenant = [], None, debut_utc
    while maintenant < fin_utc:
        creneau = creneau_local(maintenant, heure)
        if rappels_dus(creneau, dernier_cycle):
            envois.append(maintenant)
            dernier_cycle = creneau.jour
        maintenant += PAS_DU_PLANIFICATEUR
    return envois


def a_paris(instant_utc: datetime) -> datetime:
    return instant_utc.replace(tzinfo=ZoneInfo("UTC")).astimezone(PARIS).replace(tzinfo=None)


def depuis_paris(heure_murale: datetime) -> datetime:
    return heure_murale.replace(tzinfo=PARIS).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


@pytest.mark.parametrize("maintenant, heure_atteinte", [
    # hiver (UTC+1) : 8 h a Paris = 7 h UTC
    (datetime(2026, 12, 1, 6, 55), False),
    (datetime(2026, 12, 1, 7, 0), True),
    # ete (UTC+2) : 8 h a Paris = 6 h UTC ; avant la correction, l'envoi attendait 8 h UTC, soit 10 h a Paris
    (datetime(2026, 7, 15, 5, 55), False),
    (datetime(2026, 7, 15, 6, 0), True),
])
def test_heure_d_envoi_dans_le_fuseau_de_l_organisation(maintenant, heure_atteinte):
    assert creneau_local(maintenant, 8).heure_atteinte is heure_atteinte


def test_jour_et_mois_de_l_organisation_apres_minuit_a_paris():
    # 30 novembre 23h30 UTC = 1er decembre 00h30 a Paris : nouveau jour et nouveau mois pour l'organisation
    creneau = creneau_local(datetime(2026, 11, 30, 23, 30), 0)
    assert (creneau.jour, creneau.mois, creneau.jour_du_mois, creneau.heure_atteinte) == ("2026-12-01", "2026-12", 1, True)


def test_fuseau_regle_en_utc(monkeypatch):
    monkeypatch.setenv("KIKAN_TIMEZONE", "UTC")
    assert not creneau_local(datetime(2026, 7, 15, 7, 55), 8).heure_atteinte
    assert creneau_local(datetime(2026, 7, 15, 8, 0), 8).heure_atteinte
    assert creneau_local(datetime(2026, 11, 30, 23, 30), 8).jour == "2026-11-30"


@pytest.mark.parametrize("debut, fin, saison", [
    (datetime(2026, 1, 10), datetime(2026, 1, 17), "hiver"),
    (datetime(2026, 7, 10), datetime(2026, 7, 17), "ete"),
])
def test_un_envoi_par_jour_a_l_heure_de_paris(debut, fin, saison):
    envois = envois_simules(depuis_paris(debut), depuis_paris(fin), 8)
    assert [a_paris(e) for e in envois] == [datetime(2026, debut.month, debut.day + i, 8, 0) for i in range(7)], saison


@pytest.mark.parametrize("debut, fin, heure", [
    # cinq jours a Paris, de minuit a minuit ; passage a l'heure d'ete le 29 mars 2026 (2 h -> 3 h a Paris) et retour a l'heure d'hiver le 25 octobre 2026 (3 h -> 2 h)
    (datetime(2026, 3, 27), datetime(2026, 4, 1), h) for h in range(24)
] + [
    (datetime(2026, 10, 23), datetime(2026, 10, 28), h) for h in range(24)
])
def test_changement_d_heure_ni_double_envoi_ni_oubli(debut, fin, heure):
    envois = [a_paris(e) for e in envois_simules(depuis_paris(debut), depuis_paris(fin), heure)]
    jours = [e.date() for e in envois]
    assert len(jours) == len(set(jours)), "double envoi : %s" % envois
    assert len(jours) == 5, "oubli : %s" % envois
    for e in envois:
        # a l'heure choisie, ou a la premiere heure qui existe quand elle est sautee (2 h le jour du passage a l'heure d'ete)
        assert (e.hour, e.minute) in ((heure, 0), (heure + 1, 0)), envois
        if (e.hour, e.minute) == (heure + 1, 0):
            assert (e.date(), heure) == (datetime(2026, 3, 29).date(), 2), envois


def test_heure_sautee_au_passage_a_l_heure_d_ete():
    # 29 mars 2026 : 2 h a Paris n'existe pas, l'envoi part a 3 h (1 h UTC), sans attendre le lendemain
    envois = envois_simules(datetime(2026, 3, 29), datetime(2026, 3, 30), 2)
    assert envois == [datetime(2026, 3, 29, 1, 0)]


def test_heure_jouee_deux_fois_au_retour_a_l_heure_d_hiver():
    # 25 octobre 2026 : 2 h a Paris a lieu deux fois (0 h UTC puis 1 h UTC) : un seul envoi, au premier passage
    envois = envois_simules(datetime(2026, 10, 25), datetime(2026, 10, 26), 2)
    assert envois == [datetime(2026, 10, 25, 0, 0)]


def test_rapport_mensuel_jour_et_mois_de_l_organisation():
    # 30 novembre 23h30 UTC = 1er decembre 00h30 a Paris : le rapport de decembre (jour choisi : 1) part a 0 h, heure de Paris
    creneau = creneau_local(datetime(2026, 11, 30, 23, 30), 0)
    assert rapport_du(creneau, 1, "2026-11")
    assert not rapport_du(creneau, 1, "2026-12")
    assert not rapport_du(creneau, 2, "2026-11")
    # avant l'heure choisie (8 h a Paris = 7 h UTC en hiver), pas de rapport
    assert not rapport_du(creneau_local(datetime(2026, 12, 1, 6, 55), 8), 1, "2026-11")
    assert rapport_du(creneau_local(datetime(2026, 12, 1, 7, 0), 8), 1, "2026-11")
