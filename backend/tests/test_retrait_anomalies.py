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

"""Retrait direct d'un acces en anomalie depuis l'onglet Anomalies (issue #558) : reserve a informatique, reutilise
RevueLigne.retrait / GET,POST /revues/retraits* sans les dupliquer."""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select

from app import revue_acces
from app.models import Account, Application, Entite, EmployeeStatus, RevueAcces, RevueLigne, Role, User, UserApplication


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    return eng


def _peupler(session: Session) -> dict:
    ent = Entite(code="ENT-X", nom="Filiale X")
    session.add(ent)
    session.flush()
    app_erp = Application(nom="ERP")
    app_rh = Application(nom="Suite RH")
    u_sorti = User(matricule="DEMO-0231", nom="Lenoir", prenom="Camille", entite_id=ent.id, statut=EmployeeStatus.sorti)
    u_actif = User(matricule="DEMO-0097", nom="Castex", prenom="Julien", entite_id=ent.id, statut=EmployeeStatus.actif)
    session.add_all([app_erp, app_rh, u_sorti, u_actif])
    session.flush()
    ua_anomalie = UserApplication(user_id=u_sorti.id, application_id=app_erp.id, acces=True)
    ua_deja_retire = UserApplication(user_id=u_sorti.id, application_id=app_rh.id, acces=False)
    session.add_all([ua_anomalie, ua_deja_retire])
    session.commit()
    return {"ua_anomalie": ua_anomalie.id, "ua_deja_retire": ua_deja_retire.id, "user_sorti": u_sorti.id}


def test_retrait_unitaire_passe_acces_a_non_et_cree_une_tache_de_retrait(engine_memoire):
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        rapport = revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
        assert rapport == {"retires": [ids["ua_anomalie"]], "refuses": []}
        ua = session.get(UserApplication, ids["ua_anomalie"])
        assert ua.acces is False
        retraits = revue_acces.retraits(session)
        assert len(retraits) == 1 and retraits[0]["matricule"] == "DEMO-0231" and retraits[0]["application"] == "ERP"


RAISON_DEJA_RETIRE = "acc" + chr(0xe8) + "s d" + chr(0xe9) + "j" + chr(0xe0) + " retir" + chr(0xe9)


def test_lot_mixte_rapport_par_ligne_sans_tout_ou_rien(engine_memoire):
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        rapport = revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"], ids["ua_deja_retire"]])
        assert rapport["retires"] == [ids["ua_anomalie"]]
        assert rapport["refuses"] == [{"acces_id": ids["ua_deja_retire"], "raison": RAISON_DEJA_RETIRE}]
        # L'acces deja retire n'est pas touche une seconde fois (pas de nouvelle ligne de retrait pour lui).
        lignes = session.exec(select(RevueLigne).where(RevueLigne.user_application_id == ids["ua_deja_retire"])).all()
        assert lignes == []


def test_identifiant_inconnu_refuse_tout_le_lot_404(engine_memoire):
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        with pytest.raises(HTTPException) as exc:
            revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"], 999_999])
        assert exc.value.status_code == 404
        # Rien n'a ete ecrit : le lot entier est refuse, y compris la ligne valide.
        assert session.get(UserApplication, ids["ua_anomalie"]).acces is True
        assert session.exec(select(RevueAcces)).all() == []


def test_audit_sans_matricule_ni_nom(engine_memoire, monkeypatch):
    traces = []
    monkeypatch.setattr(revue_acces, "audit", lambda *a, **k: traces.append((a, k)))
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
    assert len(traces) == 1
    args, kwargs = traces[0]
    texte = " ".join(str(v) for v in (*args, *kwargs.values()))
    assert "DEMO-0231" not in texte and "Lenoir" not in texte and "Camille" not in texte


def test_retrait_reutilise_le_mecanisme_retraits_existant(engine_memoire):
    """Les lignes creees sont lues par GET /revues/retraits et confirmables par POST /revues/retraits/confirmer,
    sans aucune modification de ces fonctions existantes."""
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
        ligne_id = revue_acces.retraits(session)[0]["id"]
        confirmes = revue_acces.confirmer_retraits(session, account, [ligne_id])
        assert confirmes == 1
        assert revue_acces.retraits(session) == []
