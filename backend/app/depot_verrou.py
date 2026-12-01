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

"""Un seul depot vers le stockage distant a la fois, quel qu'en soit le chemin : ecran Stockage, demarrage de l'API, action
/v1 validee (lot 1h). Verrou consultatif PostgreSQL de session, non bloquant (pg_try_advisory_lock) : il tient entre les
processus et les conteneurs qui partagent la base ; un second demandeur ne l'attend pas, il apprend qu'un depot est en
cours (409 a l'ecran, trace pour /v1, tour passe au demarrage). Une seule cle pour les documents et les pieces jointes :
le depot des documents depose aussi les pieces jointes (filestore.sync_pending), deux cles laisseraient deux depots
envoyer les memes pieces jointes en meme temps.

Le meme mecanisme sert aux synchronisations GLPI (VERROU_SYNCHRO_GLPI), ecran et API /v1 : une seule cle pour l'import ET
l'export, car les deux sens creent des salaries, du materiel et les memes liens externes (ExternalLink) ; un import et un
export simultanes pourraient creer deux fois le meme objet ou le lier deux fois.
"""
import logging
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from .config import settings

log = logging.getLogger("kikan.depot_verrou")

VERROU_DEPOT = 4_100_802
DEPOT_EN_COURS = "Un dépôt vers le stockage est déjà en cours : réessayez dans quelques instants"
VERROU_SYNCHRO_GLPI = 4_100_812
SYNCHRO_GLPI_EN_COURS = "Une synchronisation GLPI est déjà en cours : réessayez dans quelques instants"

# Connexion propre au verrou, hors des pools (NullPool) : l'ecran la demande alors que sa requete tient deja une connexion du
# pool principal ; l'emprunter a ce pool recreerait l'interblocage decrit dans db.py, et le pool annexe, petit, serait occupe
# pendant tout le depot. Fermer cette connexion la coupe vraiment : PostgreSQL rend alors le verrou, meme si le deverrouillage
# explicite a echoue (connexion perdue), et aucune connexion encore verrouillee ne retourne dans un pool.
_engine_verrou = create_engine(settings.database_url, echo=False, poolclass=NullPool)


@contextmanager
def verrou_unique(cle: int):
    """Vrai si cette tache est la seule en cours pour cette cle ; le verrou est rendu a la sortie (connexion dediee, hors de
    toute transaction de la requete), y compris sur exception. Sert aux depots et aux synchronisations GLPI (#328)."""
    with _engine_verrou.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        pris = bool(conn.execute(text("SELECT pg_try_advisory_lock(:cle)"), {"cle": cle}).scalar())
        try:
            yield pris
        finally:
            if pris:
                _rendre(conn, cle)


def depot_unique():
    """Vrai si ce depot est le seul en cours (ecran, demarrage, API /v1)."""
    return verrou_unique(VERROU_DEPOT)


def _rendre(conn, cle: int) -> None:
    """Deverrouille ; un echec (connexion perdue) ne masque pas l'erreur du depot : la fermeture de la connexion rend le
    verrou."""
    try:
        conn.execute(text("SELECT pg_advisory_unlock(:cle)"), {"cle": cle})
    except Exception:  # noqa: BLE001
        log.warning("Deverrouillage impossible (cle %d) : verrou rendu par la fermeture de la connexion", cle)
