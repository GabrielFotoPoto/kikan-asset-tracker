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

"""Retrait direct depuis Anomalies (/v1) : le clic de confirmation verrouille les lignes visees AVANT de recalculer et
comparer l'empreinte, jamais apres (BLOQUANT, revue PR #571) : un retrait concurrent entre la comparaison et l'ecriture
ne doit jamais etre valide avec une empreinte perimee."""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from sqlalchemy.dialects import postgresql
from sqlmodel import Session, SQLModel, create_engine

from app import revues_rgpd_actions as actions
from app.confirmation_regles import empreinte_etat
from app.models import Account, Application, Entite, EmployeeStatus, Role, User, UserApplication
from app.scope import GLOBAL


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    return eng


def _peupler(session: Session) -> int:
    ent = Entite(code="ENT-X", nom="Filiale X")
    session.add(ent)
    session.flush()
    app_erp = Application(nom="ERP")
    u_sorti = User(matricule="DEMO-0231", nom="Lenoir", prenom="Camille", entite_id=ent.id, statut=EmployeeStatus.sorti)
    session.add_all([app_erp, u_sorti])
    session.flush()
    ua = UserApplication(user_id=u_sorti.id, application_id=app_erp.id, acces=True)
    session.add(ua)
    session.commit()
    return ua.id


class _SessionEspionne:
    """Enregistre le SQL (dialecte PostgreSQL, pour voir FOR UPDATE) de chaque exec, sans changer son resultat."""

    def __init__(self, session: Session):
        self._session = session
        self.requetes: list[str] = []

    def exec(self, stmt):
        self.requetes.append(str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})))
        return self._session.exec(stmt)

    def __getattr__(self, nom):
        return getattr(self._session, nom)


def test_situation_retrait_ne_verrouille_que_si_demande(engine_memoire):
    """preparer() (simulation, aucune ecriture) ne doit jamais verrouiller ; seul le clic de confirmation le demande."""
    with Session(engine_memoire) as session:
        ua_id = _peupler(session)
        espion = _SessionEspionne(session)
        actions._situation_retrait(espion, {"acces_ids": [ua_id]}, GLOBAL)
        assert not any("FOR UPDATE" in r for r in espion.requetes)
        espion.requetes.clear()
        actions._situation_retrait(espion, {"acces_ids": [ua_id]}, GLOBAL, verrouiller=True)
        assert any("FOR UPDATE" in r for r in espion.requetes)


def test_executer_retrait_verrouille_avant_de_comparer_l_empreinte(engine_memoire, monkeypatch):
    """_executer_retrait doit relire la situation SOUS VERROU avant de comparer l'empreinte (comme les autres genres),
    jamais la comparer sur une lecture non verrouillee puis ecrire sous verrou ensuite."""
    original = actions._situation_retrait
    appels = []

    def espionne(session, item, scope, **kw):
        appels.append(kw.get("verrouiller", False))
        return original(session, item, scope, **kw)

    monkeypatch.setattr(actions, "_situation_retrait", espionne)
    with Session(engine_memoire) as session:
        ua_id = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        situation, _ = original(session, {"acces_ids": [ua_id]}, GLOBAL)
        etat = empreinte_etat(situation)
        resultat = actions._executer_retrait(session, {"acces_ids": [ua_id]}, GLOBAL, account, "api:test", etat)
    assert appels == [True]
    assert resultat["retires"] == [ua_id]


def test_preparer_ne_verrouille_jamais(engine_memoire, monkeypatch):
    original = actions._situation_retrait
    appels = []

    def espionne(session, item, scope, **kw):
        appels.append(kw.get("verrouiller", False))
        return original(session, item, scope, **kw)

    monkeypatch.setattr(actions, "_situation_retrait", espionne)
    with Session(engine_memoire) as session:
        ua_id = _peupler(session)
        actions.preparer(session, actions.regles.RETRAIT_ANOMALIES, {"acces_ids": [ua_id]}, GLOBAL, profil="informatique")
    assert appels == [False]


def _verrous(requetes: list[str]) -> list[str]:
    """Requetes FOR UPDATE, reduites a ce qu'elles verrouillent : table principale et clause FOR UPDATE."""
    out = []
    for r in requetes:
        if "FOR UPDATE" not in r:
            continue
        table = r.split("FROM ", 1)[1].split()[0]
        out.append(f"{table} {r[r.index('FOR UPDATE'):].strip()}")
    return out


def test_retrait_ecran_et_clic_api_verrouillent_dans_le_meme_ordre(engine_memoire):
    """BLOQUANT (revue PR #571) : le retrait a l'ecran et le clic /v1 prennent les memes verrous dans l'ordre de
    app/ordre_verrous.py : lignes User (rang 3) puis comptes (rang 4), puis les seules lignes UserApplication (rang 7) par
    identifiant croissant ; jamais un verrou sur la jointure qui prendrait User, Application et acces dans un ordre libre."""
    from app import revue_acces
    with Session(engine_memoire) as session:
        ua_id = _peupler(session)
        espion = _SessionEspionne(session)
        actions._situation_retrait(espion, {"acces_ids": [ua_id]}, GLOBAL, verrouiller=True)
        api = _verrous(espion.requetes)
        espion.requetes.clear()
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        revue_acces.retirer_anomalies(espion, account, [ua_id], GLOBAL)
        ecran = _verrous(espion.requetes)
    assert api == ecran
    assert api[0].startswith("users ")
    assert api[-1].startswith("user_applications ") and api[-1].endswith("FOR UPDATE OF user_applications")
    assert not any(v.startswith("applications ") for v in api)
