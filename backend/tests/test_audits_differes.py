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

"""Audits differes de confirmations.py : ecrits apres le commit, jamais pour ce qui a ete annule, jamais perdus (#479)."""
import os

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from app.models import Setting


@pytest.fixture
def ecrits(monkeypatch):
    from app import confirmations

    actions = []
    monkeypatch.setattr(confirmations, "audit", lambda _acteur, action, **_kw: actions.append(action))
    return actions


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Setting.__table__.create(moteur)
    with Session(moteur) as s:
        s.exec(insert(Setting).values(key="DEMO-CLE", value="1"))
        yield s


def _differer(session, action):
    from app import confirmations

    confirmations._differer(session, "systeme", action)


def test_point_annule_ne_perd_que_ses_audits(session, ecrits):
    _differer(session, "avant")
    garde = session.begin_nested()
    _differer(session, "point_valide")
    garde.commit()
    annule = session.begin_nested()
    englobe = session.begin_nested()
    _differer(session, "point_annule")
    englobe.commit()
    annule.rollback()
    _differer(session, "apres")
    session.begin_nested()
    _differer(session, "point_encore_ouvert")
    assert ecrits == []
    session.commit()
    assert ecrits == ["avant", "point_valide", "apres", "point_encore_ouvert"]


def test_erreur_de_flush_dans_un_point_ne_retire_que_ses_audits(session, ecrits):
    _differer(session, "avant")
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            with session.begin_nested():
                _differer(session, "sous_point_libere")
            _differer(session, "dans_le_point")
            session.add(Setting(key="DEMO-CLE", value="2"))
            session.flush()
    session.commit()
    assert ecrits == ["avant"]


def test_point_ferme_sans_commit_n_ecrit_pas_ses_audits(session, ecrits):
    _differer(session, "avant")
    point = session.begin_nested()
    _differer(session, "dans_le_point")
    point.close()
    session.commit()
    assert ecrits == ["avant"]


def test_audit_differe_avant_toute_requete_suit_aussi_l_annulation(session, ecrits):
    session.commit()
    _differer(session, "annulee")
    session.rollback()
    session.exec(insert(Setting).values(key="DEMO-AUTRE", value="1"))
    session.commit()
    assert ecrits == []


def test_annulation_ou_fermeture_de_la_transaction_n_ecrit_rien(session, ecrits):
    _differer(session, "annulee")
    session.rollback()
    session.exec(insert(Setting).values(key="DEMO-AUTRE", value="1"))
    _differer(session, "abandonnee")
    session.close()
    session.commit()
    assert ecrits == []


def test_clic_en_echec_oublie_seulement_les_audits_de_son_point(session, ecrits, monkeypatch):
    from app import apitoken, confirmations

    monkeypatch.setattr(apitoken, "token_scope", lambda *_a: None)
    monkeypatch.setattr(confirmations, "compute_scope", lambda *_a: None)
    monkeypatch.setattr(confirmations.regles, "intersection_portee", lambda *_a: None)

    def _ecriture_en_echec(s, *_a):
        _differer(s, "dans_le_clic")
        raise RuntimeError("valeur prise entre-temps")

    monkeypatch.setattr(confirmations, "_ecrire", _ecriture_en_echec)
    _differer(session, "avant")
    assert confirmations._executer(session, None, None, None)["id"] is None
    session.commit()
    assert ecrits == ["avant"]
