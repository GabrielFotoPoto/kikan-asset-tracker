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
"""Duree maximale des jetons d'API (365 jours) : regle, garde du modele et calcul de la migration 0037."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import jetons_duree as jd
from app.models import Account, ApiDelegation, ApiToken, Confirmation

CREE = datetime(2026, 1, 10, 23, 30)
JOUR_CREE = date(2026, 1, 11)   # 23h30 UTC le 10 : 00h30 le 11 a Paris (jour de l'organisation, #549)


@pytest.mark.parametrize("jours", [1, 90, 365])
def test_duree_acceptee(jours):
    assert jd.echeance(CREE, jours) == JOUR_CREE + timedelta(days=jours)


@pytest.mark.parametrize("jours", [0, -1, 366, 730, True, 365.0, "365", None])
def test_duree_refusee_message_fixe(jours):
    with pytest.raises(jd.EcheanceInterdite) as erreur:
        jd.echeance(CREE, jours)
    assert str(erreur.value) == jd.DUREE_HORS_BORNES
    assert "366" not in str(erreur.value)


def test_echeance_acceptable_creation_et_modification():
    borne = jd.echeance_max(CREE)
    assert borne == JOUR_CREE + timedelta(days=365)
    assert jd.echeance_acceptable(CREE, borne)
    assert not jd.echeance_acceptable(CREE, borne + timedelta(days=1))
    # Modification d'un jeton laisse en delai de grace : raccourcir oui, allonger non.
    grace = borne + timedelta(days=20)
    assert jd.echeance_acceptable(CREE, grace - timedelta(days=5), ancienne=grace)
    assert not jd.echeance_acceptable(CREE, grace + timedelta(days=1), ancienne=grace)


AUJ = date(2026, 12, 1)


def test_migration_jeton_ancien_garde_30_jours():
    cree = datetime(2025, 10, 1, 8, 0)   # creation + 365 j deja passee
    assert jd.echeance_migree(cree, date(2027, 9, 30), AUJ) == AUJ + timedelta(days=30)


def test_migration_jeton_recent_ramene_a_365_jours():
    cree = datetime(2026, 11, 20, 8, 0)
    assert jd.echeance_migree(cree, cree.date() + timedelta(days=730), AUJ) == cree.date() + timedelta(days=365)


def test_migration_jeton_expire_jamais_prolonge():
    cree = datetime(2024, 9, 1, 8, 0)   # 730 jours, expire depuis le 01/09/2026
    assert jd.echeance_migree(cree, cree.date() + timedelta(days=730), AUJ) is None


def test_migration_jeton_proche_de_son_terme_jamais_prolonge():
    cree = datetime(2025, 6, 1, 8, 0)
    assert jd.echeance_migree(cree, AUJ + timedelta(days=10), AUJ) is None


def test_migration_jeton_sous_la_borne_inchange():
    cree = datetime(2026, 6, 1, 8, 0)
    assert jd.echeance_migree(cree, cree.date() + timedelta(days=365), AUJ) is None
    assert jd.echeance_migree(cree, cree.date() + timedelta(days=90), AUJ) is None


# --- Garde du modele (ecouteurs SQLAlchemy sur ApiToken), toute route confondue ---

@pytest.fixture()
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, ApiToken.__table__, ApiDelegation.__table__, Confirmation.__table__])
    with Session(moteur) as s:
        yield s


def _jeton(n, cree_le, expire_le):
    return ApiToken(nom=f"ZZ duree {n}", token_hash=f"{n:064d}", prefixe="kik_test", source="api", droits="assets_lecture",
                    expire_le=expire_le, cree_le=cree_le)


def test_garde_creation(session):
    session.add(_jeton(1, CREE, jd.echeance_max(CREE)))
    session.commit()
    session.add(_jeton(2, CREE, jd.echeance_max(CREE) + timedelta(days=1)))
    with pytest.raises(jd.EcheanceInterdite):
        session.flush()
    session.rollback()


def test_garde_modification_refuse_au_dela(session):
    jeton = _jeton(3, CREE, JOUR_CREE + timedelta(days=90))
    session.add(jeton)
    session.commit()
    jeton.expire_le = jd.echeance_max(CREE) + timedelta(days=1)
    with pytest.raises(jd.EcheanceInterdite):
        session.commit()
    session.rollback()
    jeton.expire_le = jd.echeance_max(CREE)   # jusqu'a la borne : accepte
    session.commit()


def test_garde_creation_deplacee_refusee(session):
    jeton = _jeton(4, CREE, jd.echeance_max(CREE))
    session.add(jeton)
    session.commit()
    jeton.cree_le = CREE + timedelta(days=200)
    jeton.expire_le = jd.echeance_max(CREE) + timedelta(days=200)
    with pytest.raises(jd.EcheanceInterdite):
        session.commit()
    session.rollback()


def test_garde_jeton_en_delai_de_grace_revocable_et_raccourcissable(session):
    grace = jd.echeance_max(CREE) + timedelta(days=40)
    session.execute(text("INSERT INTO api_tokens (id, nom, token_hash, prefixe, source, droits, portee_globale, mode_strict, "
                         "confirmation_requise, expire_le, actif, cree_le, utilisations) VALUES (50, 'ZZ grace', 'h50', "
                         "'kik_test', 'api', 'assets_lecture', 0, 1, 0, :e, 1, :c, 0)"), {"e": grace, "c": CREE})
    session.commit()
    jeton = session.get(ApiToken, 50)
    jeton.actif = False   # revocation : l'echeance ne bouge pas, la garde laisse passer
    session.commit()
    jeton.expire_le = grace - timedelta(days=10)   # raccourcir : accepte
    session.commit()
    jeton.expire_le = grace   # rallonger, meme sous l'ancienne valeur d'origine : refuse
    with pytest.raises(jd.EcheanceInterdite):
        session.commit()
    session.rollback()
