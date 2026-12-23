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

"""Plafond de creations de tickets par jeton et par canal : configuration, fenetre d'une heure, seuils, Retry-After, trace unique."""
from datetime import timedelta
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from sqlalchemy import update
from sqlmodel import Session, SQLModel, create_engine

from app import plafond_tickets
from app.models import ExternalLink, Ticket, utcnow

EMAIL = "KIKAN_TICKETS_PLAFOND_EMAIL_PAR_HEURE"
API = "KIKAN_TICKETS_PLAFOND_API_PAR_HEURE"


@pytest.fixture
def session():
    moteur = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as s:
        yield s


@pytest.fixture(autouse=True)
def sans_etat(monkeypatch):
    monkeypatch.delenv(EMAIL, raising=False)
    monkeypatch.delenv(API, raising=False)
    plafond_tickets._lire.cache_clear()
    plafond_tickets._dernieres_traces.clear()
    plafond_tickets._refus_non_traces.clear()
    traces = []
    monkeypatch.setattr(plafond_tickets, "audit", lambda *a, **k: traces.append((a, k)))
    return traces


def jeton(numero=1, systeme="mail_bridge"):
    return SimpleNamespace(token=SimpleNamespace(id=numero), systeme=systeme, actor=f"api:jeton{numero}")


def refuser_si_atteint(session, auth, canal):
    """Ce que fait la route : controle, puis trace d'audit apres l'abandon de la transaction."""
    try:
        plafond_tickets.controler(session, auth, canal)
    except plafond_tickets.PlafondCreationsAtteint as refus:
        plafond_tickets.tracer(plafond_tickets.identite(auth), refus)
        raise


def creer(session, n, *, systeme="mail_bridge", canal="email", age=timedelta(minutes=1), depart=0):
    for i in range(depart, depart + n):
        t = Ticket(reference=f"ZZ-{systeme}-{canal}-{i}", nature_code="autre", canal=canal, user_id=1, cree_le=utcnow() - age)
        session.add(t)
        session.flush()
        session.add(ExternalLink(systeme=systeme, objet="ticket", kikan_id=t.id, externe_id=f"{systeme}-{canal}-{i}"))
    session.commit()


# --- Configuration ---

def test_defauts_email_plafonne_a_60_api_sans_plafond():
    assert plafond_tickets.plafond("email") == 60
    assert plafond_tickets.plafond("api") == 0


@pytest.mark.parametrize("brut, attendu", [("10", 10), (" 25 ", 25), ("0", 0), ("100000", 100000)])
def test_valeur_reglee_par_la_configuration(monkeypatch, brut, attendu):
    monkeypatch.setenv(EMAIL, brut)
    assert plafond_tickets.plafond("email") == attendu


@pytest.mark.parametrize("brut", ["abc", "-1", "100001", "12.5", "1e3", " ", ""])
def test_valeur_invalide_ou_absente_garde_le_defaut_sans_la_citer(monkeypatch, caplog, brut):
    monkeypatch.setenv(EMAIL, brut)
    with caplog.at_level("WARNING", logger="kikan.plafond_tickets"):
        assert plafond_tickets.plafond("email") == 60
    assert brut.strip() not in caplog.text or not brut.strip()


def test_le_plafond_api_se_regle_a_part(monkeypatch):
    monkeypatch.setenv(API, "5")
    assert (plafond_tickets.plafond("api"), plafond_tickets.plafond("email")) == (5, 60)


# --- Comptage : source du jeton, canal, derniere heure ---

def test_compte_seulement_la_source_le_canal_et_la_derniere_heure(session):
    creer(session, 3)
    creer(session, 2, systeme="autre_source")
    creer(session, 4, canal="api")
    creer(session, 5, age=timedelta(hours=2), depart=100)
    assert plafond_tickets.creations_recentes(session, "mail_bridge", "email") == 3
    assert plafond_tickets.creations_recentes(session, "inconnue", "email") == 0


# --- Seuils ---

def test_avant_creation_refus_a_la_valeur_du_plafond_pas_avant(session, monkeypatch):
    monkeypatch.setenv(EMAIL, "3")
    creer(session, 2)
    refuser_si_atteint(session, jeton(), "email")  # 2 sur 3 : la troisieme passe
    creer(session, 1, depart=10)
    with pytest.raises(HTTPException) as err:
        refuser_si_atteint(session, jeton(), "email")  # 3 sur 3 : la quatrieme est refusee
    assert err.value.status_code == 429


def test_creation_en_cours_deja_comptee_le_plafond_n_est_depasse_qu_au_dela(session, monkeypatch):
    monkeypatch.setenv(EMAIL, "3")
    creer(session, 3)  # la troisieme creation est dans la transaction : elle est permise
    plafond_tickets.controler(session, jeton(), "email", creation_en_cours=True)
    creer(session, 1, depart=10)
    with pytest.raises(HTTPException) as err:
        plafond_tickets.controler(session, jeton(), "email", creation_en_cours=True)
    assert err.value.status_code == 429


def test_autre_source_et_autre_canal_ne_sont_pas_touches(session, monkeypatch):
    monkeypatch.setenv(EMAIL, "2")
    creer(session, 5)
    plafond_tickets.controler(session, jeton(2, "autre_source"), "email")
    plafond_tickets.controler(session, jeton(), "api")  # canal api : pas de plafond par defaut


def test_zero_desactive_le_plafond_sans_requete(session, monkeypatch):
    monkeypatch.setenv(EMAIL, "0")
    creer(session, 200)
    refuser_si_atteint(session, jeton(), "email")
    plafond_tickets.controler(session, jeton(), "email", creation_en_cours=True)


def test_la_fenetre_glisse_les_creations_anciennes_liberent_une_place(session, monkeypatch):
    monkeypatch.setenv(EMAIL, "2")
    creer(session, 2, age=timedelta(minutes=59))
    with pytest.raises(HTTPException):
        refuser_si_atteint(session, jeton(), "email")
    session.exec(update(Ticket).values(cree_le=utcnow() - timedelta(minutes=61)))
    session.commit()
    refuser_si_atteint(session, jeton(), "email")


def test_controler_ne_trace_pas_seul_refuser_si_atteint_et_tracer_tracent(session, monkeypatch, sans_etat):
    monkeypatch.setenv(EMAIL, "1")
    creer(session, 1)
    with pytest.raises(plafond_tickets.PlafondCreationsAtteint) as refus:
        plafond_tickets.controler(session, jeton(), "email")
    assert sans_etat == [], "le controle fait sous le verrou du compteur ne touche pas au journal d'audit"
    plafond_tickets.tracer(plafond_tickets.identite(jeton()), refus.value)
    assert len(sans_etat) == 1
    with pytest.raises(HTTPException):
        refuser_si_atteint(session, jeton(), "email")
    assert len(sans_etat) == 1, "une seule ligne par heure, source et canal"


def test_canal_inconnu_n_est_pas_plafonne_et_ne_leve_pas_d_erreur(session):
    assert plafond_tickets.plafond("telephone") == 0
    plafond_tickets.controler(session, jeton(), "telephone")


def test_valeur_invalide_n_avertit_qu_une_fois_par_valeur(monkeypatch, caplog):
    monkeypatch.setenv(EMAIL, "abc")
    with caplog.at_level("WARNING", logger="kikan.plafond_tickets"):
        for _ in range(50):
            assert plafond_tickets.plafond("email") == 60
    assert caplog.text.count("invalide") == 1


# --- Retry-After ---

def test_retry_after_est_le_temps_avant_la_sortie_de_la_plus_ancienne_creation(session, monkeypatch):
    monkeypatch.setenv(EMAIL, "2")
    creer(session, 1, age=timedelta(minutes=50), depart=0)
    creer(session, 1, age=timedelta(minutes=5), depart=1)
    with pytest.raises(HTTPException) as err:
        refuser_si_atteint(session, jeton(), "email")
    attente = int(err.value.headers["Retry-After"])
    assert 9 * 60 <= attente <= 10 * 60 + 2  # la plus ancienne (50 min) sort dans 10 minutes
    assert "2" in err.value.detail and "email" in err.value.detail


def test_retry_after_attend_assez_de_places_apres_un_abaissement_du_plafond(session, monkeypatch):
    monkeypatch.setenv(EMAIL, "3")
    for minutes, i in ((55, 0), (40, 1), (25, 2), (10, 3), (5, 4)):  # 5 creations dans l'heure pour un plafond de 3
        creer(session, 1, age=timedelta(minutes=minutes), depart=i)
    with pytest.raises(HTTPException) as err:
        plafond_tickets.controler(session, jeton(), "email")
    # il faut que 3 creations sortent (5 - 3 + 1) : la troisieme plus ancienne a 25 min sort dans 35 min
    assert 34 * 60 <= int(err.value.headers["Retry-After"]) <= 35 * 60 + 2


def test_retry_after_borne_entre_1_et_3600(session, monkeypatch):
    monkeypatch.setenv(EMAIL, "1")
    creer(session, 1, age=timedelta(seconds=1))
    with pytest.raises(HTTPException) as err:
        refuser_si_atteint(session, jeton(), "email")
    assert 3590 <= int(err.value.headers["Retry-After"]) <= 3600


# --- Trace d'audit : une par heure, sans donnee personnelle ---

def test_une_seule_trace_par_heure_et_par_jeton_les_refus_suivants_sont_comptes(session, monkeypatch, sans_etat):
    monkeypatch.setenv(EMAIL, "1")
    creer(session, 1)
    for _ in range(5):
        with pytest.raises(HTTPException):
            refuser_si_atteint(session, jeton(), "email")
    assert len(sans_etat) == 1
    (actor, action), noms = sans_etat[0]
    assert (actor, action) == ("api:jeton1", "ticket_creation_plafond_refusee")
    assert noms["status"] == 429 and noms["target"] == "1"
    assert noms["detail"] == "canal=email plafond=1 par heure"
    # une heure plus tard : nouvelle trace, qui cite les 4 refus non traces
    cle = ("mail_bridge", "email")
    plafond_tickets._dernieres_traces[cle] -= plafond_tickets.INTERVALLE_TRACE_SEC + 1
    with pytest.raises(HTTPException):
        refuser_si_atteint(session, jeton(), "email")
    assert len(sans_etat) == 2
    assert "4 refus non trace(s)" in sans_etat[1][1]["detail"]


def test_un_autre_jeton_a_sa_propre_trace(session, monkeypatch, sans_etat):
    monkeypatch.setenv(EMAIL, "1")
    creer(session, 1)
    creer(session, 1, systeme="autre_source")
    for numero, systeme in ((1, "mail_bridge"), (2, "autre_source")):
        with pytest.raises(HTTPException):
            refuser_si_atteint(session, jeton(numero, systeme), "email")
    assert [t[1]["target"] for t in sans_etat] == ["1", "2"]


def test_la_trace_et_le_refus_ne_contiennent_ni_adresse_ni_contenu(session, monkeypatch, sans_etat):
    monkeypatch.setenv(EMAIL, "1")
    t = Ticket(reference="ZZ-PII", nature_code="autre", canal="email", user_id=1, titre="Objet camille.martin0@exemple.test", description="Corps du mail")
    session.add(t)
    session.flush()
    session.add(ExternalLink(systeme="mail_bridge", objet="ticket", kikan_id=t.id, externe_id="mail-0123"))
    session.commit()
    with pytest.raises(HTTPException) as err:
        refuser_si_atteint(session, jeton(), "email")
    visible = repr(sans_etat) + str(err.value.detail) + str(err.value.headers)
    for interdit in ("camille", "exemple.test", "Corps du mail", "Objet", "mail-0123"):
        assert interdit not in visible
