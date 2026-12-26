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

"""Trace de la suspicion remplacee par la qualification (changer_niveau_securite) : l'ancienne valeur va a l'audit
(ticket_suspicion_effacee), comme pour le passage en signale par une modification. SQLite memoire, audit capte. Donnees fictives.
ASCII strict."""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, create_engine  # noqa: E402

from app import tickets  # noqa: E402
from app.models import Confirmation, Ticket, TicketSecurityDetail  # noqa: E402


@pytest.fixture()
def session(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Ticket.__table__.create(moteur)
    TicketSecurityDetail.__table__.create(moteur)
    Confirmation.__table__.create(moteur)
    traces = []
    enregistrer = lambda acteur, action, **kw: traces.append((acteur, action, kw.get("target"), kw.get("detail")))
    monkeypatch.setattr(tickets, "audit", enregistrer)
    monkeypatch.setattr(tickets, "sceller", lambda _s, entrees, **_k: [enregistrer(e["actor"], e["action"], target=e.get("target"), detail=e.get("detail")) for e in entrees])
    monkeypatch.setattr(tickets, "ecrire_dans_session", lambda _s, acteur, action, **kw: enregistrer(acteur, action, **kw))
    with Session(moteur) as s:
        s.traces = traces
        yield s


def ajouter(session, suspicion, niveau="aucun", reference="TKT-ZZ-0001"):
    ticket = Ticket(reference=reference, nature_code="autre", titre="ZZ fictif", niveau_securite=niveau, suspicion_securite=suspicion)
    session.add(ticket)
    session.commit()
    return ticket.id


def qualifier(session, ident, niveau="signale", **kw):
    return tickets.changer_niveau_securite(session, None, ident, niveau, actor_name="zz_test", **kw)


@pytest.mark.parametrize("avant", ["phishing", "vol", "ecartee"])
def test_la_qualification_trace_la_suspicion_qu_elle_remplace(session, avant):
    ticket, _ = qualifier(session, ajouter(session, avant))
    assert ticket.suspicion_securite == "aucune" and ticket.niveau_securite == "signale"
    assert session.traces == [
        ("zz_test", "ticket_securite_niveau", "TKT-ZZ-0001", "aucun->signale"),
        ("zz_test", "ticket_suspicion_effacee", "TKT-ZZ-0001", f"suspicion={avant}->aucune"),
    ]


def test_sans_suspicion_la_qualification_ne_trace_que_le_niveau(session):
    qualifier(session, ajouter(session, "aucune"))
    assert [t[1] for t in session.traces] == ["ticket_securite_niveau"]


def test_voie_v1_sans_ecriture_d_audit_aucune_trace_ni_double(session):
    # La voie /v1 qualifie avec ecrire_audit=False (simulation) ou True au moment de la confirmation : une seule des deux ecrit.
    ticket, _ = qualifier(session, ajouter(session, "phishing"), commit=False, ecrire_audit=False)
    assert ticket.suspicion_securite == "aucune" and session.traces == []


def test_une_qualification_refusee_ne_touche_ni_la_suspicion_ni_l_audit(session):
    ident = ajouter(session, "vol", niveau="aucun")
    with pytest.raises(HTTPException) as erreur:
        qualifier(session, ident, "aucun")
    assert erreur.value.status_code == 409
    assert session.get(Ticket, ident).suspicion_securite == "vol" and session.traces == []
