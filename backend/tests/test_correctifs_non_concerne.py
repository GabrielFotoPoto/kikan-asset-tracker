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
"""Etape 5 du lot T2 : Non concerne resout le ticket, en une seule ecriture du ticket. SQLite memoire. ASCII strict.
"""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import BackgroundTasks, HTTPException  # noqa: E402
from sqlalchemy import event  # noqa: E402

from app import arrivees, correctifs, tickets as svc  # noqa: E402
from app.models import Ticket, TicketCorrectif, User  # noqa: E402
from app.scope import GLOBAL  # noqa: E402
from tests.test_correctifs_appareils import ajouter, base_correctifs, modifier, lignes, parc  # noqa: E402,F401

NON_CONCERNE = {"applicabilite": "non_concerne", "analyse": "ZZ composant absent"}


@pytest.fixture()
def ecritures(parc):  # noqa: F811
    """Ordres UPDATE sur la table tickets : PostgreSQL reverrouille les cles etrangeres au second."""
    vus = []

    def noter(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE tickets "):
            vus.append(statement)

    moteur = parc[0].get_bind()
    event.listen(moteur, "before_cursor_execute", noter)
    yield vus
    event.remove(moteur, "before_cursor_execute", noter)


def relu(parc):
    s, _, _, ticket, _ = parc
    s.rollback()
    return s.get(Ticket, ticket.id), s.get(TicketCorrectif, ticket.id)


def placer(parc, statut):
    s, acc, audits, ticket, _ = parc
    if statut != "nouveau":
        svc.changer_statut(s, acc, ticket.id, "en_cours")
    if statut not in ("nouveau", "en_cours"):
        svc.changer_statut(s, acc, ticket.id, statut)
    audits.clear()


def enregistrer(parc, champs, **options):
    s, acc, _, ticket, _ = parc
    return correctifs.modifier_fiche(s, acc, ticket.id, champs, scope_appareils=GLOBAL, **options)


def statuts(parc):
    return [a["detail"] for a in parc[2] if a["action"] == "ticket_statut"]


@pytest.mark.parametrize("depart", ["nouveau", "en_cours", "en_attente"])
def test_non_concerne_resout_en_une_seule_ecriture(parc, ecritures, depart):
    placer(parc, depart)
    ecritures.clear()
    enregistrer(parc, NON_CONCERNE)
    assert len(ecritures) == 1
    ticket, cor = relu(parc)
    assert (ticket.statut, cor.applicabilite) == ("resolu", "non_concerne")
    assert ticket.resolu_le is not None and ticket.premiere_reponse_le is not None
    assert ticket.en_attente_depuis is None
    assert statuts(parc) == [f"{depart}->resolu"]


def test_avec_changement_d_importance_une_seule_ecriture(parc, ecritures):
    placer(parc, "en_cours")
    ecritures.clear()
    enregistrer(parc, {**NON_CONCERNE, "importance_choisie": "faible"})
    assert len(ecritures) == 1
    ticket, cor = relu(parc)
    assert (ticket.statut, ticket.criticite, cor.importance_choisie) == ("resolu", "faible", "faible")


def test_appareil_restant_409_avec_le_nombre_et_rien_d_ecrit(parc):
    ajouter(parc, libelle="ZZ Serveur")
    placer(parc, "en_cours")
    with pytest.raises(HTTPException) as exc:
        enregistrer(parc, {**NON_CONCERNE, "importance_choisie": "faible"})
    assert exc.value.status_code == 409 and ": 1." in exc.value.detail
    ticket, cor = relu(parc)
    assert (ticket.statut, cor.applicabilite, cor.analyse, cor.importance_choisie) == ("en_cours", "a_analyser", None, None)
    assert statuts(parc) == []
    modifier(parc, lignes(parc)[0].id, etat="non_concerne", motif="ZZ")
    enregistrer(parc, NON_CONCERNE)
    assert relu(parc)[0].statut == "resolu"


def test_sans_droit_de_statut_403_et_rien_d_ecrit(parc):
    s, _, _, ticket, _ = parc
    placer(parc, "en_cours")
    with pytest.raises(arrivees.Refus) as exc:
        correctifs.modifier_par_reference(s, GLOBAL, ticket.reference, NON_CONCERNE, account=None, acteur="api:zz")
    assert exc.value.code == 403
    ticket, cor = relu(parc)
    assert (ticket.statut, cor.applicabilite) == ("en_cours", "a_analyser")


def test_ticket_deja_resolu_ni_second_statut_ni_seconde_notification(parc):
    s, _, _, ticket, _ = parc
    s.add(User(id=1, matricule="ZZ-TEST-1", nom="ZZ", prenom="Test", email="zz@exemple.test"))
    ticket.user_id = 1
    s.add(ticket)
    s.commit()
    placer(parc, "en_cours")
    taches = BackgroundTasks()
    enregistrer(parc, NON_CONCERNE, taches=taches)
    assert len(taches.tasks) == 1
    enregistrer(parc, {"applicabilite": "concerne"}, taches=taches)
    enregistrer(parc, NON_CONCERNE, taches=taches)
    assert len(taches.tasks) == 1 and statuts(parc) == ["en_cours->resolu"]


def test_valeur_inchangee_sur_un_ticket_rouvert_ne_le_resout_pas(parc):
    s, acc, _, ticket, _ = parc
    placer(parc, "en_cours")
    enregistrer(parc, NON_CONCERNE)
    svc.changer_statut(s, acc, ticket.id, "en_cours")
    enregistrer(parc, {**NON_CONCERNE, "contournement": "ZZ"})
    assert relu(parc)[0].statut == "en_cours"


def test_retour_en_suivi_d_un_ticket_resolu_une_seule_ecriture(parc, ecritures):
    s, acc, _, ticket, _ = parc
    ajouter(parc, libelle="ZZ Serveur")
    modifier(parc, lignes(parc)[0].id, etat="corrige")
    svc.modifier_ticket(s, acc, ticket.id, nature_code="incident_logiciel")
    placer(parc, "resolu")
    ecritures.clear()
    svc.modifier_ticket(s, acc, ticket.id, nature_code="correctif_securite", criticite="faible")
    assert len(ecritures) == 1
    assert relu(parc)[1].actif is True
