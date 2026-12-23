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

"""Une erreur SQL ne recopie jamais les valeurs de la requete dans les traces (adresses e-mail, noms recherches)."""
import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

import app

BACKEND = Path(app.__file__).resolve().parent.parent   # dans l'image, le code n'est pas a cote des tests
VALEUR = "zz-test-trace@exemple.test"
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


def test_tous_les_moteurs_masquent_les_valeurs():
    """Moteurs de l'application et d'Alembic : aucun ne peut etre ajoute sans le reglage."""
    appels, sans_reglage = 0, []
    for fichier in [*(BACKEND / "app").rglob("*.py"), BACKEND / "migrations" / "env.py"]:
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
            if not isinstance(noeud, ast.Call):
                continue
            nom = getattr(noeud.func, "id", getattr(noeud.func, "attr", ""))
            if nom in ("create_engine", "engine_from_config"):
                appels += 1
                if not any(k.arg == "hide_parameters" and getattr(k.value, "value", None) is True for k in noeud.keywords):
                    sans_reglage.append(f"{fichier.name}:{noeud.lineno}")
    assert appels >= 4 and sans_reglage == []
