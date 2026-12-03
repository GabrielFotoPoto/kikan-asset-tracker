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

from contextlib import contextmanager
from datetime import datetime
import os
import secrets

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app.models import (
    Account, Application, Asset, Assignment, AssignmentAsset, Besoin, Entite, Role, Signature,
    Ticket, TicketNature, User, UserApplication,
)
from app.routers.users import list_users
from app.scope import Scope

ANCIEN = datetime(2026, 3, 5, 12)
RECENT = datetime(2026, 12, 3, 23, 30)
EXCLU = datetime(2027, 1, 1, 12)
CHAMP = "derniere_activite"


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@contextmanager
def compter_requetes(engine):
    requetes = []

    def compter(_conn, _cursor, statement, _params, _ctx, _many):
        requetes.append(statement)

    event.listen(engine, "before_cursor_execute", compter)
    try:
        yield requetes
    finally:
        event.remove(engine, "before_cursor_execute", compter)


def lire(session, role, scope, **filtres):
    compte = Account(username="zz_activite", role=role)
    rows = list_users(session=session, scope=scope, account=compte, q=None, **filtres)
    return {row.id: row.model_dump(mode="json", exclude_unset=True) for row in rows}


@pytest.mark.parametrize("source", [
    "remise", "retour", "non_restitution", "signature", "ticket", "ticket_public", "besoin", "acces", "portail",
])
def test_chaque_source_peut_donner_la_date_maximale(session, monkeypatch, source):
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")

    def date_de(cle):
        return RECENT if source == cle else ANCIEN

    salarie = User(nom="Fictif", prenom="Alex", maj_le=EXCLU)
    autre_salarie = User(nom="Fictif", prenom="Cam")
    application = Application(nom="ZZ Application")
    asset = Asset(type="ZZ Ecran")
    nature = TicketNature(code="zz", libelle="ZZ")
    session.add_all([salarie, autre_salarie, application, asset, nature])
    session.flush()
    uid = salarie.id
    # Une jointure sur le salarie au lieu de la remise recupererait les dates de l'autre salarie.
    autre_remise = Assignment(id=uid, user_id=autre_salarie.id, date_remise=EXCLU)
    session.add(autre_remise)
    session.flush()
    remise = Assignment(user_id=uid, date_remise=date_de("remise"), date_restitution=EXCLU)
    session.add(remise)
    session.flush()
    session.add_all([
        AssignmentAsset(assignment_id=remise.id, asset_id=asset.id, date_retour=date_de("retour"),
                        non_restitue_le=date_de("non_restitution")),
        Signature(assignment_id=remise.id, horodatage=date_de("signature")),
        Signature(assignment_id=remise.id, horodatage=None),
        AssignmentAsset(assignment_id=autre_remise.id, asset_id=asset.id, date_retour=EXCLU, non_restitue_le=EXCLU),
        Signature(assignment_id=autre_remise.id, horodatage=EXCLU),
        Ticket(reference="ZZ-1", user_id=uid, nature_code=nature.code, cree_le=date_de("ticket"),
               maj_publique_le=date_de("ticket_public"), maj_le=EXCLU),
        Ticket(reference="ZZ-2", nature_code=nature.code, cree_le=EXCLU, maj_publique_le=EXCLU),
        Besoin(user_id=uid, type="ZZ Ecran", cree_le=date_de("besoin"), maj_le=EXCLU, statut="annule"),
        UserApplication(user_id=uid, application_id=application.id, date_maj=date_de("acces"), acces=False),
        Account(username="zz_portail", role=Role.demandeur, user_id=uid, derniere_connexion=date_de("portail")),
    ])
    session.commit()

    vues = lire(session, Role.informatique, Scope(True))
    assert vues[uid][CHAMP] == "2026-12-04"
    assert vues[autre_salarie.id][CHAMP] == "2027-01-01"


@pytest.mark.parametrize("nombre", [1, 120])
@pytest.mark.parametrize("role", [Role.rh, Role.informatique, Role.lecture])
def test_liste_une_requete_et_projection_selon_role(session, nombre, role):
    a = Entite(code="ZZ-A", nom="Site A")
    b = Entite(code="ZZ-B", nom="Site B")
    session.add_all([a, b])
    session.flush()
    aid, bid = a.id, b.id
    salaries = [User(nom="Fictif", prenom="Alex", entite_id=aid, maj_le=EXCLU) for _ in range(nombre)]
    hors_scope = User(nom="Fictif", prenom="Cam", entite_id=bid)
    session.add_all([*salaries, hors_scope])
    session.flush()
    ids = {s.id for s in salaries}
    uid = salaries[0].id
    session.add_all([
        Assignment(user_id=uid, date_remise=ANCIEN),
        Assignment(user_id=hors_scope.id, date_remise=EXCLU),
    ])
    if nombre > 1:
        session.add(Account(username="zz_non_portail", role=Role.rh, user_id=salaries[-1].id, derniere_connexion=EXCLU))
    session.commit()

    with compter_requetes(session.get_bind()) as requetes:
        vues = lire(session, role, Scope(False, frozenset({aid})))

    assert list(vues) == sorted(ids)
    assert len(requetes) == 1
    if role == Role.lecture:
        assert all(CHAMP not in ligne for ligne in vues.values())
        assert "GROUP BY" not in requetes[0]
    else:
        assert "GROUP BY" in requetes[0]
        assert vues[uid][CHAMP] == "2026-03-05"
        assert all(ligne[CHAMP] is None for cle, ligne in vues.items() if cle != uid)
    assert lire(session, role, Scope(False, frozenset({aid})), entite_id=bid) == {}


def test_date_recalculee_quand_la_source_disparait(session):
    user = User(nom="Fictif", prenom="Alex")
    session.add(user)
    session.flush()
    uid = user.id
    session.add(Assignment(user_id=uid, date_remise=ANCIEN))
    besoin = Besoin(user_id=uid, type="ZZ Ecran", cree_le=RECENT)
    session.add(besoin)
    session.commit()

    scope = Scope(True)
    ancienne_date = lire(session, Role.rh, scope)[uid][CHAMP]
    session.delete(besoin)
    session.commit()
    assert lire(session, Role.rh, scope)[uid][CHAMP] == "2026-03-05"
    assert ancienne_date > "2026-03-05"
