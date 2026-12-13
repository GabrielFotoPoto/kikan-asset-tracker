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
"""Echeance d'un jeton a la creation sur le jour de l'organisation (issue #549, T1) : meme regle que #489 et #542.

Horloge fournie par le test (UTC naif), fuseau Europe/Paris, donnees fictives. A 23h30 UTC, il est deja le lendemain a Paris
(01h30 en ete, 00h30 en hiver) : un jeton de N jours doit durer jusqu'au jour local + N, pas jusqu'au jour UTC + N.
"""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import jetons_duree as jd
from app.models import Account, ApiDelegation, ApiToken, Confirmation

ETE = datetime(2026, 6, 15, 23, 30)      # 01h30 le 16 juin a Paris
HIVER = datetime(2026, 1, 15, 23, 30)    # 00h30 le 16 janvier a Paris
MIDI = datetime(2026, 6, 15, 12, 0)      # 14h00 le 15 juin : jour UTC = jour local


@pytest.fixture(autouse=True)
def _paris(monkeypatch):
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")


@pytest.mark.parametrize("cree_le, jour_local", [(ETE, date(2026, 6, 16)), (HIVER, date(2026, 1, 16))])
@pytest.mark.parametrize("jours", [1, 90, 365])
def test_echeance_apres_23h_utc_sur_le_jour_local(cree_le, jour_local, jours):
    assert jd.echeance(cree_le, jours) == jour_local + timedelta(days=jours)


@pytest.mark.parametrize("jours", [1, 90])
def test_echeance_a_midi_utc_inchangee(jours):
    assert jd.echeance(MIDI, jours) == MIDI.date() + timedelta(days=jours)


@pytest.mark.parametrize("cree_le, jour_local", [(ETE, date(2026, 6, 16)), (HIVER, date(2026, 1, 16))])
def test_borne_max_sur_le_jour_local(cree_le, jour_local):
    assert jd.echeance_max(cree_le) == jour_local + timedelta(days=jd.DUREE_MAX_JOURS)


@pytest.mark.parametrize("cree_le", [ETE, HIVER])
def test_duree_max_creee_a_23h_utc_passe_la_garde_du_modele(cree_le):
    """Le filet du modele et la route de creation doivent s'accorder : 365 jours a 23h30 UTC ne sont pas refuses."""
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, ApiToken.__table__, ApiDelegation.__table__, Confirmation.__table__])
    with Session(moteur) as s:
        s.add(ApiToken(nom="DEMO-ASSIST-JOUR", token_hash="1" * 64, prefixe="kik_test", source="api", droits="assets_lecture",
                       expire_le=jd.echeance(cree_le, jd.DUREE_MAX_JOURS), cree_le=cree_le))
        s.commit()


@pytest.mark.parametrize("cree_le, jour_local", [(ETE, date(2026, 6, 16)), (HIVER, date(2026, 1, 16))])
def test_modification_a_366_jours_refusee_a_23h_utc_sur_le_jour_local(cree_le, jour_local):
    """La borne de la garde de modification se compte sur le jour local : creation + 366 jours locaux est refuse,
    et date UTC de creation + 366 jours (= jour local + 365) reste dans la borne."""
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, ApiToken.__table__, ApiDelegation.__table__, Confirmation.__table__])
    with Session(moteur) as s:
        jeton = ApiToken(nom="DEMO-ASSIST-MODIF", token_hash="2" * 64, prefixe="kik_test", source="api", droits="assets_lecture",
                         expire_le=jour_local + timedelta(days=jd.DUREE_MAX_JOURS), cree_le=cree_le)
        s.add(jeton)
        s.commit()
        jeton.expire_le = jour_local + timedelta(days=jd.DUREE_MAX_JOURS + 1)
        with pytest.raises(jd.EcheanceInterdite):
            s.commit()
        s.rollback()
        assert cree_le.date() + timedelta(days=jd.DUREE_MAX_JOURS + 1) == jour_local + timedelta(days=jd.DUREE_MAX_JOURS)


def test_duree_hors_bornes_toujours_refusee():
    with pytest.raises(jd.EcheanceInterdite):
        jd.echeance(ETE, 366)
