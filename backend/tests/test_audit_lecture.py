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

"""Trace obligatoire d'une lecture de donnees personnelles (audit.audit_lecture) : au journal ou en file, sinon 503 ; et le
detail des traces de salaries (routers/api_v1._tracer_salaries). Les routes sont couvertes par tests/lectures_tracees_check.py."""
import asyncio
import inspect
import logging
import re
from types import SimpleNamespace

from fastapi import FastAPI, Request
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeoutError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, select

from app import audit as audit_mod, audit_attente, audit_chaine
from app.auth import get_current_account
from app.codes_erreurs import code_pour_message
from app.db import get_session
from app import lectures_regles
from app.models import Account, AuditAttente, AuditLog, Ticket, TicketSecurityDetail
from app.routers import api_v1, glpi_admin, tickets as tickets_router

ACTEUR, CIBLE, DETAIL = "api:ZZ-TEST", "users/1", "jeton=1 lignes=1 filtre=non ids=1"


@pytest.fixture
def moteur(monkeypatch, origine_implicite):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    monkeypatch.setattr(audit_mod, "engine_annexe", moteur)
    monkeypatch.setattr(audit_attente, "_direct_jusqu_a", 0.0)
    monkeypatch.setattr(audit_attente, "_pertes", 0)
    return moteur


def _lignes(moteur, modele):
    with Session(moteur) as s:
        return list(s.exec(select(modele)).all())


def _tracer():
    audit_mod.audit_lecture(ACTEUR, "api_salarie_lu", target=CIBLE, ip="192.0.2.7", detail=DETAIL)


def _bloquer_le_journal(monkeypatch):
    def refus(*args, **kwargs):
        raise RuntimeError("journal occupe")
    monkeypatch.setattr(audit_chaine, "ecrire_entree", refus)


def test_journal_libre_une_entree_avec_adresse(moteur):
    _tracer()
    [ligne] = _lignes(moteur, AuditLog)
    assert (ligne.actor, ligne.action, ligne.target, ligne.status, ligne.ip, ligne.detail) == (
        ACTEUR, "api_salarie_lu", CIBLE, 200, "192.0.2.7", DETAIL)


def test_journal_refuse_entree_en_file(moteur, monkeypatch):
    _bloquer_le_journal(monkeypatch)
    _tracer()
    assert [e.action for e in _lignes(moteur, AuditAttente)] == ["api_salarie_lu"] and not _lignes(moteur, AuditLog)


@pytest.mark.parametrize("panne", ["base", "reserve"])
def test_ni_journal_ni_file_503_sans_perte_comptee(moteur, monkeypatch, caplog, panne):
    if panne == "base":
        monkeypatch.setattr(audit_mod, "engine_annexe", create_engine("sqlite:////nonexistent/zz.db"))
    else:
        def epuisee(*args, **kwargs):
            raise PoolTimeoutError("reserve epuisee")
        monkeypatch.setattr(audit_mod, "ecrire_ou_ranger", epuisee)
    with caplog.at_level(logging.WARNING, logger="kikan.audit"), pytest.raises(audit_mod.JournalOccupe) as refus:
        _tracer()
    assert refus.value.status_code == 503 and refus.value.headers["Retry-After"]
    assert "n'a pas \u00e9t\u00e9 rendue" in refus.value.detail and "enregistr\u00e9" not in refus.value.detail
    assert code_pour_message(refus.value.detail) == "lecture_non_tracee"
    assert audit_attente._pertes == 0
    assert not any(v in caplog.text for v in (ACTEUR, CIBLE, DETAIL, "192.0.2.7"))


@pytest.mark.parametrize("appel, bornes", [(_tracer, 2), (lambda: audit_mod.audit(ACTEUR, "zz_action"), 1)])
def test_seule_une_lecture_borne_aussi_la_mise_en_file(moteur, monkeypatch, appel, bornes):
    vues = []
    monkeypatch.setattr(audit_attente, "borner", vues.append)
    _bloquer_le_journal(monkeypatch)
    appel()
    assert len(vues) == bornes and len(_lignes(moteur, AuditAttente)) == 1


def test_passage_direct_borne_quand_meme_la_file_d_une_lecture(moteur, monkeypatch):
    vues = []
    monkeypatch.setattr(audit_attente, "borner", vues.append)
    monkeypatch.setattr(audit_attente, "passage_direct", lambda: True)
    _tracer()
    assert len(vues) == 1 and len(_lignes(moteur, AuditAttente)) == 1


def test_defaut_de_notre_code_reste_une_500(moteur, monkeypatch):
    _bloquer_le_journal(monkeypatch)

    def defaut(*args, **kwargs):
        raise TypeError("defaut")
    monkeypatch.setattr(audit_attente, "ajouter", defaut)
    with pytest.raises(TypeError):
        _tracer()


@pytest.mark.parametrize("ids, lignes, attendu", [
    ([], None, "lignes=0 filtre=non ids=aucun"),
    ([3, 1, 2], None, "lignes=3 filtre=non ids=1,2,3"),
    (list(range(1, 51)), None, "lignes=50 filtre=non ids=" + ",".join(map(str, range(1, 51)))),
    (list(range(51, 0, -1)), None, "lignes=51 filtre=non ids=1..51"),
    ([7], 4, "lignes=4 filtre=non ids=7"),
])
def test_detail_des_salaries_lus(monkeypatch, ids, lignes, attendu):
    traces = []
    monkeypatch.setattr(api_v1, "audit_lecture", lambda actor, action, **champs: traces.append(champs))
    monkeypatch.setattr(api_v1, "client_ip", lambda request: "192.0.2.7")
    auth = SimpleNamespace(token=SimpleNamespace(id=9), actor=ACTEUR, assistant=False, account=None)
    api_v1._tracer_salaries(auth, None, "api_salaries_lus", ids, lignes=lignes)
    assert traces == [{"target": None, "ip": "192.0.2.7", "detail": f"jeton=9 {attendu}"}]


def _lectures_declarees():
    for route in api_v1.router.routes:
        for methode in route.methods:
            cle = f"{methode} {route.path}"
            if cle in lectures_regles.LECTURES_TRACEES:
                yield cle, route.endpoint


def test_toute_lecture_tracee_passe_par_l_aide_commune_et_aucune_n_attend():
    lectures = dict(_lectures_declarees())
    assert set(lectures) == set(lectures_regles.LECTURES_TRACEES) and not lectures_regles.LECTURES_A_TRACER
    fautives = []
    for cle, fonction in sorted(lectures.items()):
        source = inspect.getsource(fonction)
        if "_apercu_glpi(" in source:
            source = inspect.getsource(api_v1._apercu_glpi)
        if len(re.findall(r"\b(_auditer_lecture|_tracer_salaries)\(", source)) < 1 or re.search(r"(?<![\w.])audit\(", source):
            fautives.append(cle)
    assert fautives == []


def _journal_et_file_refusent(monkeypatch):
    monkeypatch.setattr(audit_mod, "engine_annexe", create_engine("sqlite:////nonexistent/zz.db"))


def _assistant():
    return SimpleNamespace(token=SimpleNamespace(id=9), actor=ACTEUR, assistant=False, account=None, ip="192.0.2.7",
                           scope=None, need=lambda droit: None)


@pytest.mark.parametrize("route", [api_v1.apercu_import_glpi_v1, api_v1.apercu_export_glpi_v1])
def test_apercu_glpi_ni_journal_ni_file_503_sans_donnee(moteur, monkeypatch, route):
    _journal_et_file_refusent(monkeypatch)
    monkeypatch.setattr(api_v1, "_connecteur_assistant", lambda auth: None)
    monkeypatch.setattr(api_v1.connecteurs_actions, "apercu_glpi", lambda *a, **k: {"salaries": ["ZZ"]})
    with pytest.raises(audit_mod.JournalOccupe) as refus:
        route(request=None, auth=_assistant(), session=None)
    assert refus.value.status_code == 503 and audit_attente._pertes == 0


def _integrite(monkeypatch, rapport):
    monkeypatch.setattr(api_v1, "_exiger_portee_globale", lambda auth: None)
    monkeypatch.setattr(api_v1.audit_log, "integrite_audit", rapport)
    with Session(create_engine("sqlite://")) as session:
        return api_v1.journal_audit_integrite_v1(auth=_assistant(), session=session)


def test_integrite_ni_journal_ni_file_rend_le_rapport_et_compte_la_perte(moteur, monkeypatch):
    _journal_et_file_refusent(monkeypatch)
    assert _integrite(monkeypatch, lambda session: {"statut": "ok"}) == {"statut": "ok"}
    assert audit_attente._pertes == 1


def _erreur_de_base(pgcode):
    origine = Exception("erreur")
    origine.pgcode = pgcode

    def rapport(session):
        raise OperationalError("SELECT", {}, origine)
    return rapport


def test_integrite_file_illisible_503_sans_rien_compter(moteur, monkeypatch):
    with pytest.raises(audit_mod.JournalOccupe) as refus:
        _integrite(monkeypatch, _erreur_de_base(audit_attente.VERROU_REFUSE))
    assert refus.value.status_code == 503 and audit_attente._pertes == 0 and not _lignes(moteur, AuditLog)


@pytest.mark.parametrize("pgcode", ["42P01", None])
def test_integrite_autre_erreur_de_base_non_masquee(moteur, monkeypatch, pgcode):
    with pytest.raises(OperationalError):
        _integrite(monkeypatch, _erreur_de_base(pgcode))
    assert audit_attente._pertes == 0 and not _lignes(moteur, AuditLog)


def _preparer_ticket_securite(moteur, avec_dossier):
    with Session(moteur) as s:
        ticket = Ticket(
            reference="ZZ-S6-1" if avec_dossier else "ZZ-S6-2",
            nature_code="autre",
            titre="ZZ-TEST",
            niveau_securite="incident" if avec_dossier else "aucun",
        )
        s.add(ticket)
        s.flush()
        if avec_dossier:
            s.add(TicketSecurityDetail(
                ticket_id=ticket.id,
                signale_par="informatique",
                cause_racine="ZZ-CAUSE-CONFIDENTIELLE",
            ))
        s.commit()
        return ticket.id


def test_dossier_securite_ni_journal_ni_file_503_sans_champ(moteur, monkeypatch):
    ticket_id = _preparer_ticket_securite(moteur, avec_dossier=True)
    _journal_et_file_refusent(monkeypatch)
    admin = Account(id=1, username="zz_admin", role="informatique")
    with Session(moteur) as s, pytest.raises(audit_mod.JournalOccupe) as refus:
        tickets_router.get_ticket_securite(ticket_id, session=s, admin=admin)
    assert refus.value.status_code == 503 and refus.value.headers["Retry-After"]
    assert "ZZ-CAUSE-CONFIDENTIELLE" not in str(refus.value.detail)
    assert audit_attente._pertes == 0


def test_dossier_securite_journal_bloque_200_et_trace_en_file(moteur, monkeypatch):
    ticket_id = _preparer_ticket_securite(moteur, avec_dossier=True)
    _bloquer_le_journal(monkeypatch)
    admin = Account(id=1, username="zz_admin", role="informatique")
    with Session(moteur) as s:
        rendu = tickets_router.get_ticket_securite(ticket_id, session=s, admin=admin)
    assert rendu["cause_racine"] == "ZZ-CAUSE-CONFIDENTIELLE"
    en_file = _lignes(moteur, AuditAttente)
    assert [(e.action, e.target) for e in en_file] == [("ticket_securite_lecture", "ZZ-S6-1")]


def test_dossier_securite_absent_sans_trace(moteur, monkeypatch):
    ticket_id = _preparer_ticket_securite(moteur, avec_dossier=False)
    _journal_et_file_refusent(monkeypatch)
    admin = Account(id=1, username="zz_admin", role="informatique")
    with Session(moteur) as s:
        rendu = tickets_router.get_ticket_securite(ticket_id, session=s, admin=admin)
    assert rendu == {"ticket_id": ticket_id, "niveau_securite": "aucun", "dossier": None}
    assert audit_attente._pertes == 0


def test_lecture_connecteur_ni_journal_ni_file_rend_et_compte_perte(moteur, monkeypatch):
    _journal_et_file_refusent(monkeypatch)
    appels = []
    vrai_audit_lecture = audit_mod.audit_lecture

    def espion(*args, **kwargs):
        appels.append(kwargs)
        return vrai_audit_lecture(*args, **kwargs)

    monkeypatch.setattr(api_v1, "audit_lecture", espion)
    monkeypatch.setattr(api_v1, "_exiger_portee_globale", lambda auth: None)
    api_v1._lecture_connecteur(_assistant(), "api_etat_sso_lu")
    assert appels and appels[0].get("perte_admise") is True
    assert audit_attente._pertes == 1


@pytest.mark.parametrize("assistant, detail_attendu", [
    (False, None),
    (True, "pour zz_alice, delegation 7"),
])
def test_lecture_connecteur_journal_libre_detail_identique(moteur, monkeypatch, assistant, detail_attendu):
    monkeypatch.setattr(api_v1, "_exiger_portee_globale", lambda auth: None)
    auth = _assistant()
    if assistant:
        auth.assistant = True
        auth.account = SimpleNamespace(username="zz_alice")
        auth.delegation = SimpleNamespace(id=7)
    api_v1._lecture_connecteur(auth, "api_etat_sso_lu")
    [ligne] = _lignes(moteur, AuditLog)
    assert (ligne.actor, ligne.action, ligne.status, ligne.detail) == (
        ACTEUR, "api_etat_sso_lu", 200, detail_attendu)


def _simuler_glpi_ecran(monkeypatch):
    cfg = SimpleNamespace(profil="Self-Service")
    snap = SimpleNamespace(profils={"Self-Service"})
    monkeypatch.setattr(glpi_admin, "lire_glpi", lambda session: (cfg, None, snap))
    monkeypatch.setattr(glpi_admin.glpi, "import_proposals", lambda session, c, s: {
        "actifs": [{"externe_id": "Computer:1", "nom": "ZZ-PC-1"}],
        "salaries": [{"externe_id": "User:1", "login": "zz.salarie", "nom": "ZZ-SALARIE-1"}],
    })
    monkeypatch.setattr(glpi_admin.glpi, "type_for", lambda c, k: "PC" if k == "Computer" else "Tel")
    monkeypatch.setattr(glpi_admin.glpi, "export_proposals", lambda session, c, s: [
        {"id": 1, "nom": "ZZ-SALARIE-1", "email": "zz@exemple.test"},
    ])


def _requete_glpi(ip="192.0.2.10"):
    return Request({"type": "http", "headers": [], "client": (ip, 12345)})


@pytest.mark.parametrize("route", [glpi_admin.import_preview, glpi_admin.export_preview])
def test_apercu_glpi_ecran_ni_journal_ni_file_503_sans_donnee(moteur, monkeypatch, route):
    _simuler_glpi_ecran(monkeypatch)
    _journal_et_file_refusent(monkeypatch)
    admin = Account(id=1, username="zz_admin", role="informatique")
    with pytest.raises(audit_mod.JournalOccupe) as refus:
        route(request=_requete_glpi(), session=None, admin=admin)
    assert refus.value.status_code == 503 and refus.value.headers["Retry-After"]
    assert code_pour_message(refus.value.detail) == "lecture_non_tracee"
    assert "ZZ-SALARIE-1" not in str(refus.value.detail) and "ZZ-PC-1" not in str(refus.value.detail)
    assert audit_attente._pertes == 0


@pytest.mark.parametrize("route, action_attendue, detail_attendu", [
    (glpi_admin.import_preview, "glpi_import_apercu", "1 actif(s), 1 salarie(s) lus"),
    (glpi_admin.export_preview, "glpi_export_apercu", "1 salarie(s) examines"),
])
def test_apercu_glpi_ecran_journal_libre_detail_identique(moteur, monkeypatch, route, action_attendue, detail_attendu):
    _simuler_glpi_ecran(monkeypatch)
    admin = Account(id=1, username="zz_admin", role="informatique")
    rendu = route(request=_requete_glpi("192.0.2.10"), session=None, admin=admin)
    assert "salaries" in rendu
    [ligne] = _lignes(moteur, AuditLog)
    assert (ligne.actor, ligne.action, ligne.status, ligne.ip, ligne.detail) == (
        "zz_admin", action_attendue, 200, "192.0.2.10", detail_attendu)


@pytest.mark.parametrize("route, action_attendue, detail_attendu", [
    (glpi_admin.import_preview, "glpi_import_apercu", "1 actif(s), 1 salarie(s) lus"),
    (glpi_admin.export_preview, "glpi_export_apercu", "1 salarie(s) examines"),
])
def test_apercu_glpi_ecran_journal_bloque_200_et_trace_en_file(moteur, monkeypatch, route, action_attendue, detail_attendu):
    _simuler_glpi_ecran(monkeypatch)
    _bloquer_le_journal(monkeypatch)
    admin = Account(id=1, username="zz_admin", role="informatique")
    rendu = route(request=_requete_glpi("192.0.2.10"), session=None, admin=admin)
    assert "salaries" in rendu
    en_file = _lignes(moteur, AuditAttente)
    assert [(e.actor, e.action, e.status, e.ip, e.detail) for e in en_file] == [
        ("zz_admin", action_attendue, 200, "192.0.2.10", detail_attendu)]


def _appel_asgi_post(app, chemin):
    statut = None

    async def recevoir():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def envoyer(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": chemin, "raw_path": chemin.encode(),
        "query_string": b"", "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 12345), "server": ("testserver", 80),
    }
    asyncio.run(app(scope, recevoir, envoyer))
    return statut


@pytest.mark.parametrize("chemin", ["/glpi/import/apercu", "/glpi/export/apercu"])
def test_apercu_glpi_ecran_rh_refuse_403_sans_trace(moteur, monkeypatch, chemin):
    appels_glpi = []
    monkeypatch.setattr(glpi_admin, "lire_glpi", lambda session: appels_glpi.append(1))
    app = FastAPI()
    app.include_router(glpi_admin.router)
    app.dependency_overrides[get_current_account] = lambda: Account(id=2, username="zz_rh", role="rh")
    app.dependency_overrides[get_session] = lambda: None
    assert _appel_asgi_post(app, chemin) == 403
    assert appels_glpi == [] and not _lignes(moteur, AuditLog) and not _lignes(moteur, AuditAttente)



