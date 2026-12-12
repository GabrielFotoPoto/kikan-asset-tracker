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

"""Revue periodique : un compte a portee limitee ne voit jamais l'id ni le titre d'une revue sans ligne dans son perimetre.

Une revue hors perimetre est traitee comme absente : la reponse est identique a celle d'une base sans cette revue.
Donnees fictives uniquement."""
from datetime import date, datetime
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from sqlmodel import Session, SQLModel, create_engine

from app import revue_acces
from app.models import Application, Entite, RevueAcces, RevueLigne
from app.scope import GLOBAL, Scope

AUJOURD_HUI = date(2026, 12, 12)
CLOTURE = datetime(2026, 6, 1, 10, 0)


def _base(avec_revues: bool, entite_lignes: str):
    """Base fictive : entites A et B, application DEMO-ERP a periode propre ; revues dont les lignes sont dans `entite_lignes`."""
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    session = Session(eng)
    a, b = Entite(code="DEMO-A", nom="Entite A"), Entite(code="DEMO-B", nom="Entite B")
    session.add_all([a, b])
    session.flush()
    session.add(Application(nom="DEMO-ERP", actif=True, revue_periode_mois=6))
    session.flush()
    ids = {"A": a.id, "B": b.id}
    if avec_revues:
        for titre, statut, cloture in [("DEMO-cloturee", "cloturee", CLOTURE), ("DEMO-ouverte", "en_cours", None)]:
            r = RevueAcces(titre=titre, statut=statut, cloture_le=cloture)
            session.add(r)
            session.flush()
            session.add(RevueLigne(revue_id=r.id, user_id=1, entite_id=ids[entite_lignes], matricule="DEMO-1", application="DEMO-ERP"))
    session.commit()
    return session, Scope(globale=False, ids=frozenset({ids["A"]}))


def _situation(session, scope):
    return revue_acces.situation_periodique(session, today=AUJOURD_HUI, scope=scope)


def test_revues_hors_perimetre_identiques_a_des_revues_absentes():
    hors, scope = _base(True, "B")
    absent, scope_absent = _base(False, "B")
    reponse = _situation(hors, scope)
    assert reponse == _situation(absent, scope_absent)
    assert reponse["derniere_complete"] is None and reponse["revue_en_cours"] is None
    assert all(a["derniere_revue"] is None for a in reponse["applications"])
    assert "DEMO-cloturee" not in str(reponse) and "DEMO-ouverte" not in str(reponse)


def test_revues_dans_le_perimetre_restent_visibles():
    session, scope = _base(True, "A")
    reponse = _situation(session, scope)
    assert reponse["derniere_complete"]["titre"] == "DEMO-cloturee"
    assert reponse["revue_en_cours"]["titre"] == "DEMO-ouverte"
    assert reponse["applications"][0]["derniere_revue"]["titre"] == "DEMO-cloturee"


def test_portee_globale_voit_toutes_les_revues():
    session, _ = _base(True, "B")
    reponse = _situation(session, GLOBAL)
    assert reponse["derniere_complete"]["titre"] == "DEMO-cloturee"
    assert reponse["revue_en_cours"]["titre"] == "DEMO-ouverte"


def test_portee_vide_ne_voit_aucune_revue():
    session, _ = _base(True, "A")
    reponse = _situation(session, Scope(globale=False, ids=frozenset()))
    assert reponse["derniere_complete"] is None and reponse["revue_en_cours"] is None
