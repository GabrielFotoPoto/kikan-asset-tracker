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

"""Traces des confirmations et des delegations posees dans la file d'attente, dans la transaction : un point de sauvegarde
ou une transaction annules emportent les leurs, et elles seules."""
import os

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from sqlalchemy import event, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app.models import AuditAttente, Setting


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with moteur.connect() as connexion:   # sans BEGIN explicite, SQLite ouvre la transaction trop tard pour les points
        connexion.connection.dbapi_connection.isolation_level = None
    event.listen(moteur, "begin", lambda connexion: connexion.exec_driver_sql("BEGIN"))
    Setting.__table__.create(moteur)
    with Session(moteur) as s:
        AuditAttente.__table__.create(moteur)
        s.exec(insert(Setting).values(key="DEMO-CLE", value="1"))
        yield s


def _differer(session, action):
    from app.audit import audit_en_file

    audit_en_file(session, "systeme", action)


def _ecrits(session):
    """Actions validees : la transaction en cours est d'abord annulee."""
    session.rollback()
    return list(session.exec(select(AuditAttente.action).order_by(AuditAttente.id)).all())


def test_point_annule_ne_perd_que_ses_audits(session):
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
    session.commit()
    assert _ecrits(session) == ["avant", "point_valide", "apres", "point_encore_ouvert"]


def test_erreur_de_flush_dans_un_point_ne_retire_que_ses_audits(session):
    _differer(session, "avant")
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            with session.begin_nested():
                _differer(session, "sous_point_libere")
            _differer(session, "dans_le_point")
            session.add(Setting(key="DEMO-CLE", value="2"))
            session.flush()
    session.commit()
    assert _ecrits(session) == ["avant"]


def test_point_ferme_sans_commit_n_ecrit_pas_ses_audits(session):
    _differer(session, "avant")
    point = session.begin_nested()
    _differer(session, "dans_le_point")
    session.flush()
    point.close()
    session.commit()
    assert _ecrits(session) == ["avant"]


def test_audit_differe_avant_toute_requete_suit_aussi_l_annulation(session):
    session.commit()
    _differer(session, "annulee")
    session.rollback()
    session.exec(insert(Setting).values(key="DEMO-AUTRE", value="1"))
    session.commit()
    assert _ecrits(session) == []


def test_annulation_ou_fermeture_de_la_transaction_n_ecrit_rien(session):
    _differer(session, "annulee")
    session.rollback()
    session.exec(insert(Setting).values(key="DEMO-AUTRE", value="1"))
    _differer(session, "abandonnee")
    session.close()
    session.commit()
    assert _ecrits(session) == []


def test_clic_en_echec_oublie_seulement_les_audits_de_son_point(session, monkeypatch):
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
    assert _ecrits(session) == ["avant"]
