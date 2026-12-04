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

"""Verification d'un jeton de session signe par Kikan (signature et dates) et regles de temps de la prolongation de session
(plafond de 12 h depuis la connexion), sans base de donnees : utilisee par app/auth.py, app/routers/auth.py et
app/routers/confirmations.py, testee par backend/tests/test_jeton_session.py et test_session_prolongation.py."""
import time

import jwt

ALGO = "HS256"

# PyJWT refuse, sans marge, un jeton dont la date d'emission (iat) est dans le futur. Un recul de l'horloge du serveur
# (resynchronisation NTP, machine virtuelle sous charge : reculs de 1,3 a 1,5 s mesures sous Docker Desktop) faisait donc
# refuser un jeton emis une seconde plus tot, avec "Token invalide ou expire". La marge prolonge d'autant l'expiration (exp),
# ce qui est negligeable devant une session de 30 minutes a 12 heures. La connexion Microsoft 365 (app/sso.py) a deja 60 s.
TOLERANCE_HORLOGE_S = 10


def decoder(jeton: str, secret: str) -> dict:
    """Charge utile du jeton ; leve jwt.PyJWTError si la signature est fausse, s'il est expire ou emis dans le futur.
    La marge d'horloge ne s'applique jamais au-dela du plafond de 12 h depuis l'authentification d'origine."""
    charge = jwt.decode(jeton, secret, algorithms=[ALGO], leeway=TOLERANCE_HORLOGE_S)
    try:
        depasse = time.time() > origine(charge) + PLAFOND_S
    except (KeyError, TypeError, ValueError):
        depasse = False   # sans iat exploitable : seule l'expiration (exp) fait foi
    if depasse:
        raise jwt.ExpiredSignatureError("Plafond de session de 12 h depasse")
    return charge


# --- Prolongation de session (lot P5-e) ---
# Le claim additif "oiat" (origine de l'authentification) passe d'un jeton au suivant : une prolongation ne le change jamais,
# une connexion (mot de passe, LDAP, SSO, changement de mot de passe) le remet a l'instant present. Un jeton emis avant ce
# claim prend son propre iat pour origine : au pire la session est prolongee jusqu'a 12 h apres son emission.
PLAFOND_S = 12 * 3600
AVERTISSEMENT_MAX_S = 120


def origine(charge: dict) -> int:
    """Instant (secondes) de l'authentification d'origine ; un oiat incoherent (non entier, posterieur au iat) est ignore."""
    iat = int(charge["iat"])
    oiat = charge.get("oiat")
    if isinstance(oiat, int) and not isinstance(oiat, bool) and oiat <= iat:
        return oiat
    return iat


def echeance(origine: int, maintenant: int, duree_s: int) -> int:
    """Fin d'un jeton emis a `maintenant` : la duree reglee, jamais au-dela de origine + 12 h."""
    return min(maintenant + duree_s, origine + PLAFOND_S)


def echeance_prolongee(charge: dict, maintenant: int, duree_s: int) -> int | None:
    """Fin du jeton qui remplacerait `charge`, ou None si la prolongation ne gagnerait rien (plafond atteint, ou duree
    reglee devenue plus courte que le reste de la session) : jamais de jeton qui rapproche l'echeance."""
    nouvelle = echeance(origine(charge), maintenant, duree_s)
    return nouvelle if nouvelle > int(charge["exp"]) else None


def delai_avertissement(duree_s: int) -> int:
    """Avertissement 2 minutes avant la fin, ou 10 % de la duree reglee si elle est plus courte."""
    return min(AVERTISSEMENT_MAX_S, duree_s // 10)


def etat(charge: dict, maintenant: int, duree_s: int) -> dict:
    """Temps restant lu par l'interface (compte a rebours cote serveur : l'horloge du navigateur n'est pas fiable)."""
    return {
        "restant_s": max(0, int(charge["exp"]) - maintenant),
        "plafond_restant_s": max(0, origine(charge) + PLAFOND_S - maintenant),
        "duree_s": duree_s,
        "avertir_avant_s": delai_avertissement(duree_s),
        "peut_prolonger": origine(charge) + PLAFOND_S > int(charge["exp"]),  # il reste de la marge avant le plafond
    }
