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

import asyncio
import logging
import os
import time
from pathlib import Path

import anyio
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, event, inspect, text
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeoutError
from starlette.concurrency import run_in_threadpool
from sqlmodel import Session, create_engine

from .config import settings

log = logging.getLogger("kikan.db")



def entier_env(nom: str, defaut: int, mini: int, maxi: int) -> int:
    """Entier lu dans l'environnement et borne a [mini, maxi] ; absent ou illisible : la valeur par defaut."""
    brut = os.environ.get(nom, "").strip()
    if not brut:
        return defaut
    try:
        valeur = int(brut)
    except ValueError:
        log.warning("%s n'est pas un entier : valeur par defaut %d", nom, defaut)
        return defaut
    borne = max(mini, min(maxi, valeur))
    if borne != valeur:
        log.warning("%s hors de [%d, %d] : %d retenu", nom, mini, maxi, borne)
    return borne


POOL_SIZE = entier_env("KIKAN_DB_POOL_SIZE", 5, 1, 100)
POOL_MAX_OVERFLOW = entier_env("KIKAN_DB_MAX_OVERFLOW", 10, 0, 100)
POOL_TIMEOUT_SEC = entier_env("KIKAN_DB_POOL_TIMEOUT", 30, 1, 300)
ANNEXE_POOL_SIZE = entier_env("KIKAN_DB_ANNEXE_POOL_SIZE", 3, 1, 20)


@event.listens_for(Engine, "handle_error")
def _message_sans_valeur(contexte) -> None:
    """Le message de PostgreSQL peut citer des valeurs, meme valides (conversion refusee, DETAIL, LINE n:) : il est remplace
    en entier par le SQLSTATE et la contrainte, ou la colonne d'un NOT NULL. Vaut pour tous les moteurs du
    processus ; pgcode et diag restent lisibles."""
    origine, enveloppe = contexte.original_exception, contexte.sqlalchemy_exception
    code = getattr(origine, "pgcode", None)
    if code is None:   # panne de connexion ou refus du pilote : le message ne vient pas d'une requete refusee
        return
    message = f"SQLSTATE {code}"
    if origine.diag.constraint_name:
        message += f", contrainte {origine.diag.constraint_name}"
    elif origine.diag.column_name:
        message += f", colonne {origine.diag.column_name}"
    origine.args = (message,)
    if enveloppe is not None:
        enveloppe.args = (f"({type(origine).__module__}.{type(origine).__name__}) {message}",)


# hide_parameters : SQLAlchemy n'ajoute pas les valeurs des parametres (adresse e-mail, nom recherche) a la trace d'une erreur SQL.
# Le message de PostgreSQL, qui peut aussi en citer, est remplace par _message_sans_valeur.
engine = create_engine(settings.database_url, echo=False, hide_parameters=True, pool_pre_ping=True, pool_size=POOL_SIZE,
                       max_overflow=POOL_MAX_OVERFLOW, pool_timeout=POOL_TIMEOUT_SEC)

# Connexions courtes ouvertes PENDANT qu'une requete tient deja une connexion du pool principal : journal d'audit (ecrit dans
# sa propre transaction pour survivre a l'annulation de la requete), lecture de la duree de session. Pris dans le pool
# principal, ce second emprunt interbloquait le service : N requetes simultanees (N = taille du pool) tenaient chacune une
# connexion et attendaient toutes la seconde. Ce petit pool separe, borne (sans debordement), ne sert qu'a des operations
# qui n'attendent rien d'autre : il se libere toujours, sans cycle d'attente possible.
engine_annexe = create_engine(settings.database_url, echo=False, hide_parameters=True, pool_pre_ping=True, pool_size=ANNEXE_POOL_SIZE,
                              max_overflow=0, pool_timeout=POOL_TIMEOUT_SEC)

# Racine du backend (contient alembic.ini et migrations/).
BACKEND_DIR = Path(__file__).resolve().parent.parent
# Schema d'une base creee avant l'arrivee d'Alembic (create_all) : revision de reference.
BASELINE_REVISION = "0001"
_MIGRATION_LOCK_ID = 727274  # verrou consultatif PostgreSQL : un seul processus migre a la fois


def _alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return cfg


def run_migrations() -> None:
    """Applique les migrations en attente (alembic upgrade head).

    Une base existante creee avant Alembic (tables presentes, pas de table alembic_version)
    est d'abord marquee a la revision de reference, sans toucher a ses donnees.
    """
    cfg = _alembic_config()
    with engine.connect() as lock_conn:
        lock_conn.execute(text("SELECT pg_advisory_lock(:id)"), {"id": _MIGRATION_LOCK_ID})
        try:
            tables = set(inspect(lock_conn).get_table_names())
            if "alembic_version" not in tables and "users" in tables:
                log.warning("Base existante sans Alembic : marquage a la revision %s", BASELINE_REVISION)
                command.stamp(cfg, BASELINE_REVISION)
            command.upgrade(cfg, "head")
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": _MIGRATION_LOCK_ID})
            lock_conn.commit()


def init_db(retries: int = 12, delay: float = 3.0) -> None:
    """Migre le schema, en attendant que PostgreSQL soit pret."""
    last_error: Exception | None = None
    for _ in range(retries):
        try:
            run_migrations()
            return
        except OperationalError as exc:
            last_error = exc
            time.sleep(delay)
    if last_error:
        raise last_error


# Requetes servies en meme temps avec une session : autant que de connexions du pool principal. Sans cette limite, au-dela
# de 40 requetes simultanees (fils d'execution de FastAPI), tous les fils restaient bloques a attendre une connexion pendant
# que les requetes qui en tenaient une attendaient un fil pour continuer : interblocage jusqu'a l'expiration du pool. Ici
# l'attente d'une place se fait dans la boucle d'evenements, sans occuper de fil, et une requete servie trouve toujours un
# fil (voir main.lifespan). Une connexion du pool principal ne manque a une requete servie que si le planificateur
# (reminders) ou la synchronisation du stockage en tient une : ils la rendent sans rien attendre des requetes. La place est
# tenue jusqu'a la fermeture de la session, apres l'envoi de la reponse et les taches de fond (FastAPI 0.163).
PLACES_REQUETES = POOL_SIZE + POOL_MAX_OVERFLOW
_places = asyncio.Semaphore(PLACES_REQUETES)


async def get_session():
    try:
        async with asyncio.timeout(POOL_TIMEOUT_SEC):
            await _places.acquire()
    except TimeoutError:
        raise PoolTimeoutError(f"Aucune place libre apres {POOL_TIMEOUT_SEC} s ({PLACES_REQUETES} requetes en cours)") from None
    try:
        session = Session(engine)
        try:
            yield session
        finally:
            # Rend la connexion (ROLLBACK reseau) hors de la boucle d'evenements, meme si la requete est annulee (client parti,
            # arret du serveur) : sinon la connexion ne revient au pool qu'au passage du ramasse-miettes.
            with anyio.CancelScope(shield=True):
                await run_in_threadpool(session.close)
    finally:
        _places.release()
