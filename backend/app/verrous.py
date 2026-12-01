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

"""Taches qui ne doivent jamais tourner deux fois en meme temps, quel qu'en soit le chemin (ecran, API /v1, demarrage) :
un seul mecanisme pour toutes.

Verrou consultatif PostgreSQL de session, non bloquant (pg_try_advisory_lock), pris sur une connexion dediee hors de toute
transaction de la requete : il tient entre les processus et les conteneurs qui partagent la base. Un second demandeur ne
l'attend pas : il apprend que la tache est en cours (409 a l'ecran, trace pour /v1, tour passe pour une tache de fond).
Le verrou est toujours rendu : a la sortie du bloc, exception comprise ; si la connexion est perdue, PostgreSQL le libere
avec la session.

Cles (une par famille de taches qui touchent les memes objets) :
- VERROU_DEPOT : depots vers le stockage distant (documents et pieces jointes) ;
- VERROU_SYNCHRO_GLPI : synchronisations GLPI, import ET export. Une seule cle pour les deux sens : l'import cree des
  salaries et du materiel dans Kikan a partir de GLPI, l'export en cree dans GLPI a partir de Kikan, et les deux posent les
  memes liens externes (ExternalLink) ; un import et un export simultanes pourraient creer deux fois le meme objet ou lier
  un objet deux fois.
"""
from contextlib import contextmanager

from sqlalchemy import text

from .db import engine

VERROU_DEPOT = 4_100_802
VERROU_SYNCHRO_GLPI = 4_100_812
SYNCHRO_GLPI_EN_COURS = "Une synchronisation GLPI est déjà en cours : réessayez dans quelques instants"


@contextmanager
def verrou_unique(cle: int):
    """Vrai si cette tache est la seule en cours pour cette cle ; le verrou est rendu a la sortie."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        pris = bool(conn.execute(text("SELECT pg_try_advisory_lock(:cle)"), {"cle": cle}).scalar())
        try:
            yield pris
        finally:
            if pris:
                conn.execute(text("SELECT pg_advisory_unlock(:cle)"), {"cle": cle})
