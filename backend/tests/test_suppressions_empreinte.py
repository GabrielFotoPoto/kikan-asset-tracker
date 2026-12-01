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

"""Suppressions /v1 (lot 1b) : au clic, sans empreinte attendue, rien n'est ecrit (comparaison qui echoue fermee)."""
import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app import arrivees, suppressions_api, suppressions_regles as regles
from app.models import Asset, AssetStatus, User
from app.scope import GLOBAL


@pytest.fixture
def session():
    moteur = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as s:
        yield s


def _actif(session):
    actif = Asset(type="Portable", identifiant_interne="ZZ-SUP-1", statut=AssetStatus.stock)
    session.add(actif)
    session.commit()
    return actif.id


@pytest.mark.parametrize("genre,contenu", [
    (regles.MATERIEL_SUPPRESSION, lambda i: {"asset_id": i}),
    (regles.MATERIEL_SUPPRESSION_LOT, lambda i: {"ids": [i]}),
    (regles.MATERIEL_REFORME_LOT, lambda i: {"ids": [i]}),
])
def test_sans_empreinte_attendue_rien_n_est_ecrit(session, genre, contenu):
    asset_id = _actif(session)
    with pytest.raises(arrivees.Refus) as refus:
        suppressions_api.executer(session, genre, contenu(asset_id), GLOBAL, profil="informatique", etat_attendu=None)
    assert refus.value.code == 409
    session.rollback()
    actif = session.get(Asset, asset_id)
    assert actif is not None and actif.statut == AssetStatus.stock


def test_salarie_sans_empreinte_attendue_rien_n_est_ecrit(session):
    salarie = User(nom="Fictif", prenom="Zz", matricule="ZZ-SUP-M1")
    session.add(salarie)
    session.commit()
    with pytest.raises(arrivees.Refus) as refus:
        suppressions_api.executer(session, regles.SALARIE_SUPPRESSION, {"user_id": salarie.id}, GLOBAL,
                                  profil="informatique", etat_attendu=None)
    assert refus.value.code == 409
    session.rollback()
    assert session.exec(select(User).where(User.matricule == "ZZ-SUP-M1")).first() is not None


def test_empreinte_de_la_simulation_permet_le_clic(session):
    asset_id = _actif(session)
    prep = suppressions_api.preparer(session, regles.MATERIEL_SUPPRESSION, {"asset_id": asset_id}, GLOBAL,
                                     profil="informatique")
    session.rollback()
    resultat = suppressions_api.executer(session, regles.MATERIEL_SUPPRESSION, prep["contenu"], GLOBAL,
                                         profil="informatique", etat_attendu=prep["etat"])
    assert resultat["resultat"] == "supprime"
    session.commit()
    assert session.get(Asset, asset_id) is None
