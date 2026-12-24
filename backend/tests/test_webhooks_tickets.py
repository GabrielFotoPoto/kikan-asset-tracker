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

"""Evenements sortants des tickets (issue #747) : ticket.cree, ticket.statut_modifie, ticket.clos.

Les vraies fonctions de service des tickets sont appelees sur une base en memoire ; le recepteur d'essai
est local (127.0.0.1). La numerotation des tickets (propre a PostgreSQL) est remplacee.
"""
import itertools
import logging
import os
from datetime import timedelta
from types import SimpleNamespace

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import event as sa_event
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import tickets, webhooks
from app.models import Entite, Setting, Ticket, TicketNature, utcnow
from app.routers import api_v1
from app.scope import Scope
from test_webhooks_evenements import (  # noqa: F401 (fixtures pytest reprises)
    _activer,
    _charge,
    _env_propre,
    _moteur_memoire,
    _sans_delais,
    _verifier_signature,
    rec,
)

TYPES_ATTENDUS_PAR_DEFAUT = {"remise.signee", "restitution.signee", "depart.declare", "depart.cloture"}
TYPES_TICKETS = {"ticket.cree", "ticket.statut_modifie", "ticket.clos"}
DELAI_RIEN = 1.0


@pytest.fixture(autouse=True)
def _sans_effets_annexes(monkeypatch):
    numeros = itertools.count(1)
    monkeypatch.setattr(tickets, "prochaine_reference", lambda session, annee: f"TKT-{annee}-{next(numeros):04d}")
    monkeypatch.setattr(tickets, "audit", lambda *a, **kw: None)
    monkeypatch.setattr(api_v1, "audit", lambda *a, **kw: None)
    _sans_delais(monkeypatch)
    yield
    webhooks.obtenir_expediteur().arreter()


def _moteur_avec_points_de_sauvegarde():
    """Le pilote SQLite ouvre ses transactions trop tard pour les points de sauvegarde : BEGIN explicite."""
    moteur = _moteur_memoire()
    with moteur.connect() as connexion:
        connexion.connection.dbapi_connection.isolation_level = None
    sa_event.listen(moteur, "begin", lambda connexion: connexion.exec_driver_sql("BEGIN"))
    return moteur


@pytest.fixture
def session():
    with Session(_moteur_avec_points_de_sauvegarde()) as s:
        s.add(TicketNature(code="panne", libelle="ZZ-TEST panne"))
        s.add(TicketNature(code="secu", libelle="ZZ-TEST securite", signale_securite=True))
        s.add(TicketNature(code="correctif", libelle="ZZ-TEST correctif", suivi_correctif=True))
        s.commit()
        yield s


def _creer(session, **surcharge):
    champs = dict(nature_code="panne", titre="ZZ-TEST titre libre", description="ZZ-TEST texte libre")
    champs.update(surcharge)
    return tickets.creer_ticket(session, None, **champs)


def _statut(session, ticket, statut, **kw):
    return tickets.changer_statut(session, None, ticket.id, statut, actor_name="ZZ-TEST", **kw)


def _recus(rec, attendus):
    """Couples (type, reference) recus ; on attend un de plus que prevu pour voir un envoi en trop."""
    requetes = rec.attendre(attendus + 1, delai=DELAI_RIEN)
    return sorted((_charge(r)["type"], _charge(r)["reference"]) for r in requetes)


def test_types_tickets_absents_de_la_liste_par_defaut(monkeypatch):
    assert webhooks._evenements_config() == frozenset(TYPES_ATTENDUS_PAR_DEFAUT)
    monkeypatch.setenv("KIKAN_WEBHOOK_EVENEMENTS", "ticket.cree,ticket.statut_modifie,ticket.clos")
    assert webhooks._evenements_config() == frozenset(TYPES_TICKETS)
    assert webhooks.TYPES_EVENEMENTS == frozenset(TYPES_ATTENDUS_PAR_DEFAUT | TYPES_TICKETS)


def test_creation_envoie_un_seul_evenement_signe_a_cinq_champs(rec, session):
    _activer(rec)
    ticket = _creer(session)
    requetes = rec.attendre(2, delai=DELAI_RIEN)
    assert len(requetes) == 1
    _verifier_signature(requetes[0])
    charge = _charge(requetes[0])
    assert set(charge) == {"version", "id", "type", "reference", "survenu_le"}
    assert (charge["type"], charge["reference"]) == ("ticket.cree", ticket.reference)
    assert b"ZZ-TEST" not in requetes[0]["corps"]


def test_changements_de_statut_et_cloture(rec, session):
    _activer(rec)
    ticket = _creer(session)
    _statut(session, ticket, "en_cours")
    _statut(session, ticket, "resolu")
    _statut(session, ticket, "ferme")
    autre = _creer(session)
    _statut(session, autre, "annule")
    ref, ref2 = ticket.reference, autre.reference
    assert _recus(rec, 6) == sorted([
        ("ticket.cree", ref), ("ticket.statut_modifie", ref), ("ticket.statut_modifie", ref), ("ticket.clos", ref),
        ("ticket.cree", ref2), ("ticket.clos", ref2),
    ])


def test_prise_en_charge_enchainee_un_seul_evenement(rec, session):
    ticket = _creer(session)
    _activer(rec)
    _statut(session, ticket, "resolu", directement=True)
    assert _recus(rec, 1) == [("ticket.statut_modifie", ticket.reference)]


def test_reprise_automatique_sur_commentaire(rec, session):
    ticket = _creer(session)
    _statut(session, ticket, "en_cours")
    _statut(session, ticket, "en_attente")
    _activer(rec)
    tickets.ajouter_commentaire(session, None, ticket.id, contenu="ZZ-TEST note", interne=True, actor_name="ZZ-TEST")
    tickets.ajouter_commentaire(session, None, ticket.id, contenu="ZZ-TEST reponse", interne=False,
                                actor_name="ZZ-TEST", reprendre_si_en_attente=True)
    assert _recus(rec, 1) == [("ticket.statut_modifie", ticket.reference)]


def test_statut_puis_cloture_dans_la_meme_transaction_seule_la_cloture_part(rec, session):
    ticket = _creer(session)
    _activer(rec)
    _statut(session, ticket, "en_cours", commit=False)
    _statut(session, ticket, "resolu", commit=False)
    _statut(session, ticket, "ferme", commit=False)
    session.commit()
    assert _recus(rec, 1) == [("ticket.clos", ticket.reference)]


def test_cloture_automatique(rec, session, monkeypatch):
    monkeypatch.setattr(tickets, "cloture_auto_jours", lambda s: 7)
    ticket = _creer(session)
    _statut(session, ticket, "resolu", directement=True)
    _activer(rec)
    assert tickets.cloturer_tickets_resolus_echus(session, utcnow() + timedelta(days=30)) == 1
    assert _recus(rec, 1) == [("ticket.clos", ticket.reference)]


def test_plus_de_50_clotures_une_seule_ligne_avec_le_nombre_non_envoye(rec, session, monkeypatch, caplog):
    monkeypatch.setattr(tickets, "cloture_auto_jours", lambda s: 7)
    ids = [_creer(session).id for _ in range(53)]
    for ticket_id in ids:
        tickets.changer_statut(session, None, ticket_id, "resolu", directement=True, actor_name="ZZ-TEST")
    _activer(rec)
    with caplog.at_level(logging.WARNING, logger=webhooks.log.name):
        assert tickets.cloturer_tickets_resolus_echus(session, utcnow() + timedelta(days=30)) == 53
    assert len(rec.attendre(51, delai=3.0)) == 50
    lignes = [r.getMessage() for r in caplog.records if "plafond" in r.getMessage()]
    assert len(lignes) == 1
    assert "3 evenement(s) non envoye(s)" in lignes[0]
    assert "TKT-" not in lignes[0]


def test_les_tickets_exclus_ne_consomment_pas_le_plafond(rec, session, caplog):
    _activer(rec)
    for _ in range(52):
        _creer(session, nature_code="secu", commit=False)
    ticket = _creer(session, commit=False)
    session.commit()
    assert _recus(rec, 1) == [("ticket.cree", ticket.reference)]
    assert "plafond" not in caplog.text


def test_liste_vide_aucun_ticket_les_autres_types_continuent(rec, session):
    _activer(rec, evenements=webhooks._evenements_config())
    ticket = _creer(session)
    _statut(session, ticket, "annule")
    webhooks.declarer(session, "remise.signee", 7)
    session.commit()
    assert _recus(rec, 1) == [("remise.signee", "7")]


def test_seuls_les_types_cites_partent(rec, session):
    _activer(rec, evenements=frozenset({"ticket.clos"}))
    ticket = _creer(session)
    _statut(session, ticket, "annule")
    assert _recus(rec, 1) == [("ticket.clos", ticket.reference)]


@pytest.mark.parametrize("exclusion", [
    {"nature_code": "secu"},
    {"signaler_securite": True},
    {"nature_code": "correctif"},
    {"canal": "email", "suspicion_securite": "phishing"},
    {"canal": "email", "suspicion_securite": "vol"},
])
def test_ticket_exclu_rien_a_la_creation_ni_ensuite(rec, session, exclusion):
    _activer(rec)
    ticket = _creer(session, **exclusion)
    _statut(session, ticket, "en_cours")
    if ticket.niveau_securite == "aucun":
        _statut(session, ticket, "resolu")
        _statut(session, ticket, "ferme")
    assert _recus(rec, 0) == []


@pytest.mark.parametrize("niveau", ["signale", "incident", "sans_suite"])
def test_tout_niveau_securite_exclut(rec, session, niveau):
    ticket = _creer(session)
    ticket.niveau_securite = niveau
    session.add(ticket)
    session.commit()
    _activer(rec)
    _statut(session, ticket, "en_cours")
    assert _recus(rec, 0) == []


def test_suspicion_ecartee_les_envois_reprennent(rec, session):
    ticket = _creer(session, canal="email", suspicion_securite="phishing")
    ticket.suspicion_securite = "ecartee"
    session.add(ticket)
    session.commit()
    _activer(rec)
    _statut(session, ticket, "en_cours")
    assert _recus(rec, 1) == [("ticket.statut_modifie", ticket.reference)]


def test_suspicion_posee_apres_la_creation_dans_la_meme_transaction(rec, session):
    _activer(rec)
    with session.begin_nested():
        ticket = _creer(session, canal="email", commit=False)
    ticket.suspicion_securite = "phishing"
    session.add(ticket)
    session.commit()
    assert _recus(rec, 0) == []


def test_anonymisation_nenvoie_rien(rec, session):
    ticket = _creer(session)
    _activer(rec)
    _statut(session, ticket, "en_cours", commit=False)
    ticket.anonymise_le = utcnow()
    session.add(ticket)
    session.commit()
    assert _recus(rec, 0) == []


def test_verification_impossible_rien_ne_part(rec, session):
    """Une declaration dont l'etat du ticket n'a pas ete verifie n'est jamais envoyee."""
    _activer(rec)
    webhooks.declarer(session, "ticket.cree", "TKT-2026-9999")
    session.commit()
    assert _recus(rec, 0) == []


def _casser_la_lecture_d_exclusion(session, pannes=None):
    """Remplace la requete d'exclusion par une requete que la base refuse (vraie erreur SQL, `pannes` fois au plus)."""
    restantes = [pannes]

    def reecrire(connexion, curseur, requete, parametres, contexte, plusieurs):
        if requete.startswith("SELECT tickets.reference") and "ticket_natures" in requete and restantes[0] != 0:
            if restantes[0] is not None:
                restantes[0] -= 1
            return "SELECT 1 FROM zz_table_absente", ()
        return requete, parametres

    sa_event.listen(session.get_bind(), "before_cursor_execute", reecrire, retval=True)


def test_lecture_d_exclusion_en_echec_l_operation_est_validee_sans_envoi(rec, session, monkeypatch, caplog):
    monkeypatch.setattr(tickets, "cloture_auto_jours", lambda s: 7)
    ticket = _creer(session)
    _statut(session, ticket, "resolu", directement=True)
    _activer(rec)
    _casser_la_lecture_d_exclusion(session)
    with caplog.at_level(logging.WARNING, logger=webhooks.log.name):
        with session.begin_nested():
            cree = _creer(session, commit=False)
        webhooks.declarer(session, "remise.signee", 7)
        session.commit()
        assert tickets.cloturer_tickets_resolus_echus(session, utcnow() + timedelta(days=30)) == 1
        autre = _creer(session)
        _statut(session, autre, "en_cours")
    session.expire_all()
    assert [session.get(Ticket, t.id).statut for t in (ticket, cree, autre)] == ["ferme", "nouveau", "en_cours"]
    assert _recus(rec, 1) == [("remise.signee", "7")]
    lignes = [r.getMessage() for r in caplog.records]
    assert len(lignes) == 4, "une ligne par operation, pas par point de sauvegarde"
    assert all("exclusion" in ligne for ligne in lignes)
    assert not any(mot in caplog.text for mot in ("TKT-", "zz_table_absente", "SELECT"))


def test_lecture_en_echec_le_resultat_d_une_lecture_precedente_n_est_pas_repris(rec, session):
    _activer(rec)
    with session.begin_nested():
        ticket = _creer(session, commit=False)  # premiere lecture, reussie, a la liberation du point
    _casser_la_lecture_d_exclusion(session)
    session.commit()
    assert session.get(Ticket, ticket.id) is not None
    assert _recus(rec, 0) == []


def test_echec_de_l_ecriture_metier_fait_echouer_l_operation(rec, session):
    _activer(rec)
    _creer(session, commit=False)
    session.add(TicketNature(code="panne", libelle="ZZ-TEST doublon"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    assert session.exec(select(Ticket)).all() == []
    assert _recus(rec, 0) == []


def test_refus_et_annulation_nenvoient_rien(rec, session):
    ticket = _creer(session)
    _activer(rec)
    with pytest.raises(HTTPException) as refus:
        _statut(session, ticket, "ferme")
    assert refus.value.status_code == 409
    _statut(session, ticket, "en_cours", commit=False)
    session.rollback()
    session.commit()
    assert _recus(rec, 0) == []


def _jeton(portee, droits=("tickets_ecriture", "tickets_lecture")):
    def need(droit):
        if droit not in droits:
            raise HTTPException(403, "Droit insuffisant pour ce jeton")

    def need_un(*cites):
        if not set(cites) & set(droits):
            raise HTTPException(403, "Droit insuffisant pour ce jeton")

    return SimpleNamespace(
        need=need, need_un=need_un, has=lambda d: d in droits, scope=portee, systeme="zz-test", actor="api:ZZ-TEST",
        assistant=False, token=SimpleNamespace(id=1, nom="ZZ-TEST", mode_strict=False, confirmation_requise=False),
    )


def test_simulation_v1_nenvoie_rien(rec, session, monkeypatch):
    monkeypatch.setattr(api_v1.plafond_tickets, "controler", lambda *a, **kw: None)
    monkeypatch.setattr(api_v1.plafond_tickets, "identite", lambda auth: None)
    _activer(rec)
    donnees = api_v1.TicketPut(nature_code="panne", titre="ZZ-TEST simulation", canal="api")
    reponse = api_v1.put_ticket_v1("ZZ-TEST-1", donnees, BackgroundTasks(), dry_run=True,
                                   auth=_jeton(Scope(globale=True)), session=session)
    assert reponse["simulation"] is True
    assert session.exec(select(Ticket)).all() == []
    assert _recus(rec, 0) == []


def test_jeton_sans_droit_nenvoie_rien(rec, session):
    ticket = _creer(session)
    _activer(rec)
    with pytest.raises(HTTPException) as refus:
        api_v1.change_ticket_statut_v1(ticket.reference, api_v1.TicketStatutIn(statut="en_cours"), BackgroundTasks(),
                                       auth=_jeton(Scope(globale=True), droits=("tickets_lecture",)), session=session)
    assert refus.value.status_code == 403
    assert _recus(rec, 0) == []


def test_reference_recue_hors_entite_du_jeton_404(rec, session):
    ici, ailleurs = Entite(code="ZZTA", nom="ZZ-TEST A"), Entite(code="ZZTB", nom="ZZ-TEST B")
    session.add(ici)
    session.add(ailleurs)
    session.commit()
    _activer(rec)
    ticket = _creer(session, entite_id_override=ici.id)
    reference = _recus(rec, 1)[0][1]
    assert reference == ticket.reference
    with pytest.raises(HTTPException) as refus:
        api_v1.get_ticket_v1(None, reference, auth=_jeton(Scope(globale=False, ids=frozenset({ailleurs.id}))),
                             session=session)
    assert refus.value.status_code == 404


def test_destinataire_en_panne_operation_reussie_sans_reference_dans_les_journaux(session, monkeypatch, caplog):
    audits = []
    monkeypatch.setattr(webhooks, "audit", lambda *a, **kw: audits.append(repr((a, kw))))
    ferme = SimpleNamespace(port=1)
    _activer(ferme, tentatives=2)
    with caplog.at_level(logging.WARNING, logger=webhooks.log.name):
        ticket = _creer(session)
        assert webhooks.obtenir_expediteur().vider()
    assert session.get(Ticket, ticket.id).statut == "nouveau"
    assert audits, "l'echec d'envoi est trace"
    assert ticket.reference not in " ".join(audits) + caplog.text


@pytest.mark.parametrize("drapeau", ["signale_securite", "suivi_correctif"])
def test_nature_devenue_sensible_apres_la_creation_plus_aucun_envoi(rec, session, drapeau):
    ticket = _creer(session)
    nature = session.exec(select(TicketNature).where(TicketNature.code == "panne")).one()
    setattr(nature, drapeau, True)
    session.add(nature)
    session.commit()
    _activer(rec)
    _statut(session, ticket, "en_cours")
    assert _recus(rec, 0) == []


def test_fiche_correctif_sortie_du_suivi_reste_exclue(rec, session):
    ticket = _creer(session, nature_code="correctif")
    ticket.nature_code = "panne"
    session.add(ticket)
    session.commit()
    _activer(rec)
    _statut(session, ticket, "en_cours")
    assert _recus(rec, 0) == []


def test_deux_statuts_dans_la_meme_transaction_un_seul_evenement(rec, session):
    ticket = _creer(session)
    _activer(rec)
    _statut(session, ticket, "en_cours", commit=False)
    _statut(session, ticket, "en_attente", commit=False)
    session.commit()
    assert _recus(rec, 1) == [("ticket.statut_modifie", ticket.reference)]


def test_la_verification_ecrit_elle_meme_les_changements_en_attente(rec, session):
    """La lecture passe par la connexion, sans autoflush. Au commit racine, une ecoute de models.py ecrit avant celle-ci :
    elle est donc appelee seule, pour ne pas dependre de cet ordre."""
    ticket = _creer(session)
    _activer(rec)
    webhooks.declarer(session, "ticket.statut_modifie", ticket.reference)
    ticket.suspicion_securite = "phishing"
    webhooks._verifier_tickets_webhooks(session)
    assert session.info["_webhooks_tickets_diffusables"] == set()
    session.rollback()
