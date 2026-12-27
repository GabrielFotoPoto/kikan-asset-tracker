# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Tests unitaires de lister_complet (#759) : comptage groupe SQL constant et egalite avec usage_liste."""
import os

os.environ.setdefault("KIKAN_SECRET_KEY", "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")

from sqlalchemy import event
from sqlmodel import SQLModel, Session, create_engine

from app import parametrage_service, referentiels
from app.models import Asset, AssetType, Besoin, BesoinCategorie, Service, User


def _session():
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    return eng, Session(eng)


def test_usages_liste_egal_usage_liste_casse_inutilise_et_desactive():
    eng, session = _session()
    with session:
        session.add_all([
            Service(nom="Informatique", actif=True),
            Service(nom="Ancien Service", actif=False),
            Service(nom="Inutilise", actif=True),
            User(nom="Dupont", prenom="Alice", service="informatique"),
            User(nom="Martin", prenom="Bob", service="INFORMATIQUE"),
            User(nom="Durand", prenom="Claire", service="ancien service"),
            User(nom="Sans", prenom="Service", service=None),
            AssetType(nom="PC Portable", actif=True),
            AssetType(nom="Vieux Fax", actif=False),
            Asset(type="pc portable"),
            Asset(type="vieux fax"),
            BesoinCategorie(nom="Ecran", actif=True, gammes=["24"]),
            BesoinCategorie(nom="Archive", actif=False, gammes=[]),
            Besoin(user_id=1, type="ECRAN", statut="en_demande"),
        ])
        session.commit()

        for kind, ref_type, noms in (
            ("services", "services", ("Informatique", "Ancien Service", "Inutilise")),
            ("types", "types-materiel", ("PC Portable", "Vieux Fax")),
            ("categories-besoin", "categories-besoin", ("Ecran", "Archive")),
        ):
            groupes = parametrage_service.usages_liste(session, kind)
            lignes = referentiels.lister_complet(session, ref_type)
            par_code = {e["code"]: e["utilise"] for e in lignes}
            for nom in noms:
                attendu = parametrage_service.usage_liste(session, kind, nom)
                assert groupes.get(nom.lower(), 0) == attendu
                assert par_code[nom] == attendu


def test_lister_complet_nombre_requetes_constant():
    comptes = []
    for n in (3, 20):
        eng, session = _session()
        with session:
            for i in range(n):
                session.add(Service(nom=f"Srv{i:02d}", actif=(i % 2 == 0)))
                session.add(AssetType(nom=f"Typ{i:02d}", actif=(i % 2 == 0)))
                session.add(BesoinCategorie(nom=f"Cat{i:02d}", actif=(i % 2 == 0)))
            session.add(User(nom="U", prenom="P", service="srv00"))
            session.commit()

            q = 0

            def compter(*_args):
                nonlocal q
                q += 1

            event.listen(eng, "before_cursor_execute", compter)
            for ref_type in ("services", "types-materiel", "categories-besoin"):
                referentiels.lister_complet(session, ref_type)
            event.remove(eng, "before_cursor_execute", compter)
            comptes.append(q)
    assert comptes[0] == comptes[1] == 6
