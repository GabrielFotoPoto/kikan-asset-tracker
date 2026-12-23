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

"""La garde reseau bloque les destinations externes. Aucun appel reel : 192.0.2.0/24 et .invalid sont reserves."""
import asyncio
import socket

import pytest

import garde_reseau
from app import certfr

ADRESSE_EXTERNE = "192.0.2.1"
NOM_EXTERNE = "certfr.zz-test.invalid"


@pytest.fixture
def refus():
    """Retire les refus provoques expres : le resume de fin ne garde que les inattendus."""
    debut = len(garde_reseau.REFUS)
    yield lambda: [hote for _, hote in garde_reseau.REFUS[debut:]]
    del garde_reseau.REFUS[debut:]


def test_connexion_externe_refusee(refus):
    with socket.socket() as prise:
        prise.settimeout(0.2)
        with pytest.raises(garde_reseau.ConnexionExterneRefusee, match="garde reseau des tests"):
            prise.connect((ADRESSE_EXTERNE, 443))
    assert refus() == [ADRESSE_EXTERNE]


def test_connexion_asyncio_externe_refusee(refus):
    async def _ouvrir():
        await asyncio.wait_for(asyncio.open_connection(ADRESSE_EXTERNE, 443), 0.5)

    with pytest.raises(garde_reseau.ConnexionExterneRefusee):
        asyncio.run(_ouvrir())
    assert refus() == [ADRESSE_EXTERNE]


def test_resolution_externe_refusee(refus):
    with pytest.raises(garde_reseau.ConnexionExterneRefusee):
        socket.getaddrinfo(NOM_EXTERNE, 443)
    assert refus() == [NOM_EXTERNE]


def test_client_certfr_bloque_avant_toute_connexion(refus):
    with pytest.raises(certfr.ErreurCertFr):
        certfr.recuperer_avis("CERTFR-2026-AVI-1746", hote=NOM_EXTERNE)
    assert set(refus()) == {NOM_EXTERNE}


def test_boucle_locale_joignable():
    with socket.create_server(("127.0.0.1", 0)) as serveur:
        with socket.create_connection(serveur.getsockname(), timeout=2):
            pass


def test_services_de_la_pile_de_test_autorises(monkeypatch):
    monkeypatch.setattr(garde_reseau, "_ips_des_services", lambda: frozenset({"192.0.2.10"}))
    for hote in ("127.0.0.1", "::1", "localhost", "db", "192.0.2.10"):
        assert garde_reseau.connexion_autorisee(hote), hote
    for hote in ("cert.cyber.gouv.fr", ADRESSE_EXTERNE, "10.0.0.1"):
        assert not garde_reseau.connexion_autorisee(hote), hote
