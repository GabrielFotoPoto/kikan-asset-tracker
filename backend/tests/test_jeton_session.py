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

"""Tests unitaires de la verification d'un jeton de session (app/jeton_session.py) : tolerance d'horloge sur iat et exp, sans base
de donnees. Le parcours HTTP (jeton emis juste avant un recul d'horloge, deconnexion) est couvert par tests/session_cookie_check.py."""
import datetime

import jwt
import pytest

from app.jeton_session import ALGO, TOLERANCE_HORLOGE_S, decoder

CLE = "cle-de-test-uniquement-0123456789-abcdefghijklmnop"


def jeton(emis_dans_s=0.0, expire_dans_s=1800.0, cle=CLE):
    """Jeton dont l'emission et l'expiration sont decalees par rapport a l'horloge actuelle."""
    now = datetime.datetime.now(datetime.timezone.utc)
    return jwt.encode({"sub": "zz-test", "iat": now + datetime.timedelta(seconds=emis_dans_s),
                       "exp": now + datetime.timedelta(seconds=expire_dans_s)}, cle, algorithm=ALGO)


def test_jeton_valide_accepte():
    assert decoder(jeton(), CLE)["sub"] == "zz-test"


@pytest.mark.parametrize("recul_s", [0.4, 1.4, 1.5, 5])
def test_jeton_emis_juste_avant_un_recul_d_horloge_accepte(recul_s):
    # Recul de l'horloge apres l'emission : vu du serveur, le jeton a ete emis dans le futur (reculs de 1,3 a 1,5 s mesures).
    assert decoder(jeton(emis_dans_s=recul_s), CLE)["sub"] == "zz-test"


def test_jeton_emis_loin_dans_le_futur_refuse():
    with pytest.raises(jwt.ImmatureSignatureError):
        decoder(jeton(emis_dans_s=TOLERANCE_HORLOGE_S + 60), CLE)


def test_jeton_expire_au_dela_de_la_tolerance_refuse():
    with pytest.raises(jwt.ExpiredSignatureError):
        decoder(jeton(emis_dans_s=-3600, expire_dans_s=-(TOLERANCE_HORLOGE_S + 5)), CLE)


def test_jeton_signe_par_une_autre_cle_refuse():
    with pytest.raises(jwt.InvalidSignatureError):
        decoder(jeton(cle="autre-cle-de-test-0123456789-abcdefghijklmnopq"), CLE)


def test_algorithme_none_refuse():
    sans_signature = jwt.encode({"sub": "zz-test"}, None, algorithm="none")
    with pytest.raises(jwt.InvalidAlgorithmError):
        decoder(sans_signature, CLE)


def test_tolerance_bornee():
    # Une marge large prolongerait d'autant les sessions expirees : elle reste de l'ordre de quelques secondes.
    assert 2 <= TOLERANCE_HORLOGE_S <= 30
