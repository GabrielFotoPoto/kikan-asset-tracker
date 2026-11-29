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

"""Verification d'un jeton de session signe par Kikan (signature et dates), sans base de donnees : utilisee par app/auth.py et
app/routers/confirmations.py, testee par backend/tests/test_jeton_session.py."""
import jwt

ALGO = "HS256"

# PyJWT refuse, sans marge, un jeton dont la date d'emission (iat) est dans le futur. Un recul de l'horloge du serveur
# (resynchronisation NTP, machine virtuelle sous charge : reculs de 1,3 a 1,5 s mesures sous Docker Desktop) faisait donc
# refuser un jeton emis une seconde plus tot, avec "Token invalide ou expire". La marge prolonge d'autant l'expiration (exp),
# ce qui est negligeable devant une session de 30 minutes a 12 heures. La connexion Microsoft 365 (app/sso.py) a deja 60 s.
TOLERANCE_HORLOGE_S = 10


def decoder(jeton: str, secret: str) -> dict:
    """Charge utile du jeton ; leve jwt.PyJWTError si la signature est fausse, s'il est expire ou emis dans le futur."""
    return jwt.decode(jeton, secret, algorithms=[ALGO], leeway=TOLERANCE_HORLOGE_S)
