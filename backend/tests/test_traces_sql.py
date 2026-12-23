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

"""SQLAlchemy n'ajoute pas les valeurs des parametres (adresses e-mail, noms recherches) a la trace d'une erreur SQL.

Essai sur SQLite : le message de PostgreSQL, qui peut aussi citer des valeurs, est couvert par tests/journaux_sql_check.py."""
import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

import app

BACKEND = Path(app.__file__).resolve().parent.parent   # dans l'image, le code n'est pas a cote des tests
VALEUR = "zz-test-trace@exemple.test"
FABRIQUES = {"create_engine", "create_async_engine", "engine_from_config", "async_engine_from_config"}
# Vrais moteurs de l'application, sur une base SQLite vide : la table n'existe pas, la requete echoue pour de vrai.
ERREUR_SQL = """
import sys
from sqlmodel import Session, select
from app import db, depot_verrou
from app.models import User
moteur = {"engine": db.engine, "engine_annexe": db.engine_annexe, "verrou": depot_verrou._engine_verrou}[sys.argv[1]]
with Session(moteur) as session:
    session.exec(select(User).where(User.email == sys.argv[2])).first()
"""


@pytest.mark.parametrize("moteur", ["engine", "engine_annexe", "verrou"])
def test_erreur_sql_sans_valeur_dans_la_trace(moteur, tmp_path):
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{(tmp_path / 'vide.db').as_posix()}", "PYTHONPATH": str(BACKEND)}
    r = subprocess.run([sys.executable, "-c", ERREUR_SQL, moteur, VALEUR], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "OperationalError" in r.stderr and "FROM users" in r.stderr, r.stderr[-2000:]
    assert VALEUR not in r.stdout + r.stderr


def moteurs(source: str) -> tuple[int, list[int]]:
    """Nombre d'appels qui creent un moteur, et lignes en faute : reglage absent, ou fabrique utilisee sans etre appelee
    directement (autre nom, functools.partial), ce qui rendrait le reglage invisible ici."""
    arbre = ast.parse(source)
    noms = {alias.asname or alias.name: alias.name for noeud in ast.walk(arbre) if isinstance(noeud, ast.ImportFrom) for alias in noeud.names}

    def est_fabrique(noeud: ast.AST) -> bool:
        if isinstance(noeud, ast.Attribute):
            return noeud.attr in FABRIQUES
        return isinstance(noeud, ast.Name) and noms.get(noeud.id, noeud.id) in FABRIQUES

    appels = [noeud for noeud in ast.walk(arbre) if isinstance(noeud, ast.Call) and est_fabrique(noeud.func)]
    regles = {id(a.func) for a in appels
              if any(k.arg == "hide_parameters" and getattr(k.value, "value", None) is True for k in a.keywords)}
    return len(appels), sorted(noeud.lineno for noeud in ast.walk(arbre) if est_fabrique(noeud) and id(noeud) not in regles)


@pytest.mark.parametrize("source", [
    "from sqlmodel import create_engine\ncreate_engine(url{})",
    "from sqlmodel import create_engine as fabrique\nfabrique(url{})",
    "import sqlalchemy as sa\nsa.create_engine(url{})",
    "from sqlalchemy.ext.asyncio import create_async_engine\ncreate_async_engine(url{})",
    "from sqlalchemy.ext.asyncio import create_async_engine as fabrique\nfabrique(url{})",
    "import sqlalchemy.ext.asyncio as aio\naio.create_async_engine(url{})",
    "from sqlalchemy.ext.asyncio import async_engine_from_config as fabrique\nfabrique(url{})",
])
def test_moteur_sans_reglage_repere(source):
    assert moteurs(source.format("")) == (1, [2])
    assert moteurs(source.format(", hide_parameters=False")) == (1, [2])
    assert moteurs(source.format(", hide_parameters=True")) == (1, [])


def test_fabrique_renommee_refusee():
    assert moteurs("from sqlmodel import create_engine\nfabrique = create_engine\nfabrique(url)") == (0, [2])


def test_tous_les_moteurs_masquent_les_valeurs():
    """Moteurs de l'application et d'Alembic : aucun ne peut etre ajoute sans le reglage."""
    appels, sans_reglage = 0, []
    for fichier in [*(BACKEND / "app").rglob("*.py"), BACKEND / "migrations" / "env.py"]:
        nombre, lignes = moteurs(fichier.read_text(encoding="utf-8"))
        appels += nombre
        sans_reglage += [f"{fichier.name}:{ligne}" for ligne in lignes]
    assert appels >= 4 and sans_reglage == []
