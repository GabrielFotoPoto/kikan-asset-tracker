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
"""
from contextlib import contextmanager

from sqlalchemy import text

from .db import engine

VERROU_DEPOT = 4_100_802
DEPOT_EN_COURS = "Un dépôt vers le stockage est déjà en cours : réessayez dans quelques instants"


@contextmanager
def depot_unique():
    """Vrai si ce depot est le seul en cours ; le verrou est rendu a la sortie (connexion dediee, hors de toute transaction
    de la requete)."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        pris = bool(conn.execute(text("SELECT pg_try_advisory_lock(:cle)"), {"cle": VERROU_DEPOT}).scalar())
        try:
            yield pris
        finally:
            if pris:
                conn.execute(text("SELECT pg_advisory_unlock(:cle)"), {"cle": VERROU_DEPOT})
