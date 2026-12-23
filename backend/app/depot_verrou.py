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

"""Verrous consultatifs PostgreSQL non bloquants (pg_try_advisory_lock) sur connexion dediee hors des pools.

Ils tiennent entre les processus et les conteneurs qui partagent la base : un second demandeur n'attend pas (409 a
l'ecran, trace pour /v1, tour passe au demarrage, 409 situation_modifiee au clic d'une carte /v1 de revue).
- depot_unique (VERROU_DEPOT) : une seule cle pour les documents et les pieces jointes (filestore.sync_pending depose les deux) et
  pour la copie vers le moteur actif (filestore.migrate_to_active).
- VERROU_SYNCHRO_GLPI : une seule cle pour l'import ET l'export GLPI (ecran et /v1, objets et ExternalLink partages).
- revue_lancement_unique (VERROU_LANCEMENT_REVUE) : un seul lancement de revue des acces a la fois (ecran et clic /v1).
- purge du journal d'audit (VERROU_PURGE_AUDIT = 4_100_842, purge.py) : une seule purge (manuelle ou planifiee) ou reprise
  (audit_reprise.py) a la fois.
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
VERROU_LANCEMENT_REVUE = 4_100_822
REVUE_LANCEMENT_EN_COURS = "Un lancement de revue est déjà en cours : réessayez dans quelques instants"

# Connexion propre au verrou, hors des pools (NullPool) : l'ecran la demande alors que sa requete tient deja une connexion du
# pool principal ; l'emprunter a ce pool recreerait l'interblocage decrit dans db.py, et le pool annexe, petit, serait occupe
# pendant toute l'operation. Fermer cette connexion la coupe vraiment : PostgreSQL rend alors le verrou, meme si le
# deverrouillage explicite a echoue (connexion perdue), et aucune connexion encore verrouillee ne retourne dans un pool.
_engine_verrou = create_engine(settings.database_url, echo=False, hide_parameters=True, poolclass=NullPool)


@contextmanager
def verrou_unique(cle: int):
    """Vrai si cette tache est la seule en cours pour cette cle ; le verrou est rendu a la sortie (connexion dediee, hors de
    toute transaction de la requete), y compris sur exception. Sert aux depots, aux synchros GLPI et aux lancements de revue."""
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


def revue_lancement_unique():
    """Vrai si ce lancement de revue des acces est le seul en cours (ecran et clic /v1)."""
    return verrou_unique(VERROU_LANCEMENT_REVUE)


def _rendre(conn, cle: int) -> None:
    """Deverrouille ; un echec (connexion perdue) ne masque pas l'erreur du depot : la fermeture de la connexion rend le
    verrou."""
    try:
        conn.execute(text("SELECT pg_advisory_unlock(:cle)"), {"cle": cle})
    except Exception:  # noqa: BLE001
        log.warning("Deverrouillage impossible (cle %d) : verrou rendu par la fermeture de la connexion", cle)
