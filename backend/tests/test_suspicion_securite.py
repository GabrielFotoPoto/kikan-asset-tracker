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

"""Suspicion de securite (lot 1 anti-hameconnage de masse) : liste fermee, requete du compteur, report sur le parent d'une campagne.
Sans base de donnees (session factice). Les droits, le compteur reel, la campagne et l'effacement sont dans
tests/tickets_suspicion_check.py. Donnees fictives uniquement. ASCII strict."""
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402

from app import campagnes, tickets  # noqa: E402
from app.routers import api_v1  # noqa: E402
from app.routers import tickets as routeur_tickets  # noqa: E402


class SessionFactice:
    def add(self, objet):
        pass

    def flush(self):
        pass


def parent(suspicion="aucune", niveau="aucun"):
    return SimpleNamespace(id=7, nb_mails=1, maj_le=None, suspicion_securite=suspicion, niveau_securite=niveau)


def regrouper(p, suspicion):
    campagnes.regrouper(SessionFactice(), p, systeme="zz", externe_id="ZZ-1", nature_code="autre", criticite="moyenne", suspicion=suspicion)
    return p


def test_la_liste_fermee_est_celle_du_contrat():
    assert tickets.SUSPICIONS_SECURITE == ("aucune", "phishing", "vol")
    schema = api_v1.TicketPut.model_json_schema()["properties"]["suspicion_securite"]
    assert set(schema["enum"]) == set(tickets.SUSPICIONS_SECURITE) and schema["default"] == "aucune"


def corps(**plus):
    return {"nature_code": "autre", "titre": "ZZ mail", **plus}


def test_un_client_existant_n_envoie_pas_de_suspicion():
    assert api_v1.TicketPut(**corps()).suspicion_securite == "aucune"


@pytest.mark.parametrize("valeur", ["phishing", "vol", "aucune"])
def test_valeurs_acceptees(valeur):
    assert api_v1.TicketPut(**corps(suspicion_securite=valeur)).suspicion_securite == valeur


@pytest.mark.parametrize("valeur", ["incident", "signale", "", "PHISHING", None, True])
def test_valeurs_refusees(valeur):
    with pytest.raises(ValidationError):
        api_v1.TicketPut(**corps(suspicion_securite=valeur))


def test_le_compteur_compte_signale_ou_suspect_non_qualifie_une_fois_par_ticket():
    sql = str(routeur_tickets._securite_a_qualifier().compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "niveau_securite = 'signale'" in sql
    assert "niveau_securite = 'aucun'" in sql and "suspicion_securite != 'aucune'" in sql
    assert " OR " in sql and sql.count(" OR ") == 1  # une seule alternative : un ticket ne compte jamais deux fois


def test_un_mail_suspect_donne_sa_suspicion_a_un_parent_sans_suspicion():
    assert regrouper(parent(), "phishing").suspicion_securite == "phishing"


def test_un_parent_garde_sa_suspicion():
    assert regrouper(parent("vol"), "phishing").suspicion_securite == "vol"


def test_un_mail_anodin_n_efface_pas_la_suspicion_du_parent():
    assert regrouper(parent("phishing"), "aucune").suspicion_securite == "phishing"


@pytest.mark.parametrize("niveau", ["signale", "incident", "sans_suite"])
def test_un_parent_deja_qualifie_ne_recoit_pas_de_suspicion(niveau):
    assert regrouper(parent(niveau=niveau), "phishing").suspicion_securite == "aucune"


def test_le_mail_regroupe_est_compte_meme_sans_suspicion():
    p = regrouper(parent(), "aucune")
    assert p.nb_mails == 2 and p.suspicion_securite == "aucune"
