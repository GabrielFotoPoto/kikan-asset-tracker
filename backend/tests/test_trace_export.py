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

"""Trace obligatoire des exports a l'ecran (app/trace_export.py) : contenu, refus sans trace, journal ordinaire inchange.
Les routes, les droits et le verrou reel sont couverts par tests/exports_trace_check.py."""
import os
import secrets
import time
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import audit as journal, revue_acces, trace_export  # noqa: E402
from app.models import Account, AuditAncre, AuditLog, Role  # noqa: E402
from app.routers import reports  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402

COMPTE = Account(username="zz-test-export", role=Role.rh)


@pytest.fixture
def base():
    """Session d'une base vide : sans table du journal, l'ecriture echoue vraiment."""
    with Session(create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)) as session:
        yield session


@pytest.fixture
def journal_ouvert(base):
    SQLModel.metadata.create_all(base.get_bind(), tables=[AuditLog.__table__, AuditAncre.__table__])
    return base


def exporter(session, scope=GLOBAL, lignes=1, filtre=False):
    trace_export.tracer_export(session, COMPTE, scope, "export_acces", format="csv", lignes=lignes, filtre=filtre)


@pytest.mark.parametrize("scope, lignes, filtre, attendu", [
    (GLOBAL, 12, False, "format=csv lignes=12 filtre=non portee=globale"),
    (Scope(False, frozenset({12, 3})), 0, True, "format=csv lignes=0 filtre=oui portee=3,12"),
    (Scope(False), 0, False, "format=csv lignes=0 filtre=non portee=aucune"),
    (GLOBAL, None, False, "format=csv lignes=inconnu filtre=non portee=globale"),
])
def test_contenu_de_l_entree(journal_ouvert, scope, lignes, filtre, attendu):
    exporter(journal_ouvert, scope, lignes, filtre)
    [entree] = journal_ouvert.exec(select(AuditLog)).all()
    assert (entree.actor, entree.action, entree.target, entree.status, entree.ip) == ("zz-test-export", "export_acces", None, 200, None)
    assert entree.detail == attendu


def test_sans_trace_l_export_est_refuse_en_503(base):
    with pytest.raises(HTTPException) as refus:
        exporter(base)
    assert refus.value.status_code == 503 and refus.value.detail == trace_export.EXPORT_NON_TRACE
    assert refus.value.headers == {"Retry-After": "5"}


def test_generation_trop_longue_ni_fichier_ni_entree(journal_ouvert):
    jeton = trace_export.debut_requete.set(time.monotonic() - trace_export.LIMITE_SEC)
    try:
        with pytest.raises(HTTPException) as refus:
            exporter(journal_ouvert)
    finally:
        trace_export.debut_requete.reset(jeton)
    assert refus.value.status_code == 503 and journal_ouvert.exec(select(AuditLog)).all() == []


@pytest.fixture
def detentions(monkeypatch):
    """Export des detentions, 300 lignes et plusieurs pages, sous une horloge qui avance de `par_lecture` secondes a chaque
    lecture : le PDF seul la lit pendant sa production. `deja_passe` : attente avant la production."""
    lignes = [{cle: "zz" for cle, _ in reports.COLUMNS} | {"date_remise": "2026-12-01"}] * 300
    monkeypatch.setattr(reports, "lignes_detention", lambda *a, **k: lignes)
    monkeypatch.setattr(reports, "load_template", lambda session: None)

    def exporter_detentions(session, format, *, par_lecture=0.0, deja_passe=0.0):
        heure = [1000.0 + deja_passe]

        def lire():
            heure[0] += par_lecture
            return heure[0]

        monkeypatch.setattr(trace_export, "time", SimpleNamespace(monotonic=lire))
        jeton = trace_export.debut_requete.set(1000.0)
        try:
            return reports.holdings_report(format=format, entite_id=None, service=None, session=session, scope=GLOBAL, account=COMPTE)
        finally:
            trace_export.debut_requete.reset(jeton)

    return exporter_detentions


def refus_de(export, *args, **kwargs):
    with pytest.raises(HTTPException) as refus:
        export(*args, **kwargs)
    assert refus.value.status_code == 503
    return refus.value


def test_pdf_trop_long_conseille_un_autre_format_et_s_arrete_a_la_limite(journal_ouvert, detentions, monkeypatch):
    monkeypatch.setattr(reports, "ajouter_structure", lambda *a: pytest.fail("production menee au bout malgre la limite"))
    refus = refus_de(detentions, journal_ouvert, "pdf", par_lecture=10)
    assert refus.detail == trace_export.EXPORT_PDF_TROP_LONG
    assert not refus.headers   # reessayer a l'identique echouerait encore
    assert journal_ouvert.exec(select(AuditLog)).all() == []


def test_limite_passee_apres_la_derniere_page_meme_conseil(journal_ouvert, detentions, monkeypatch):
    def lente(*_):
        trace_export.time = SimpleNamespace(monotonic=lambda: 1046.0)
        return b"%PDF"

    monkeypatch.setattr(reports, "ajouter_structure", lente)
    assert refus_de(detentions, journal_ouvert, "pdf").detail == trace_export.EXPORT_PDF_TROP_LONG
    assert journal_ouvert.exec(select(AuditLog)).all() == []


@pytest.mark.parametrize("format", ["csv", "xlsx"])
def test_les_autres_formats_passent_sous_la_meme_horloge(journal_ouvert, detentions, format):
    assert detentions(journal_ouvert, format, par_lecture=10).status_code == 200
    assert len(journal_ouvert.exec(select(AuditLog)).all()) == 1


def test_pdf_dans_les_temps_rendu_et_trace(journal_ouvert, detentions):
    assert detentions(journal_ouvert, "pdf", par_lecture=0.1).body.startswith(b"%PDF")
    assert len(journal_ouvert.exec(select(AuditLog)).all()) == 1


def test_attente_avant_la_production_ne_conseille_pas_un_autre_format(journal_ouvert, detentions):
    assert refus_de(detentions, journal_ouvert, "pdf", par_lecture=1, deja_passe=40).detail == trace_export.EXPORT_NON_TRACE


def test_journal_bloque_apres_un_pdf_rapide_garde_son_message(base, detentions):
    assert refus_de(detentions, base, "pdf", par_lecture=0.1).detail == trace_export.EXPORT_NON_TRACE


def test_l_attente_du_verrou_deduit_le_temps_deja_passe(base, monkeypatch):
    recu = {}
    monkeypatch.setattr(trace_export, "audit_obligatoire", lambda *a, **k: recu.update(k))
    jeton = trace_export.debut_requete.set(time.monotonic() - 30)
    try:
        exporter(base)
    finally:
        trace_export.debut_requete.reset(jeton)
    assert 14 < recu["attente_sec"] <= 15


def test_les_autres_entrees_ne_font_toujours_pas_echouer_l_action(base, monkeypatch):
    monkeypatch.setattr(journal, "engine_annexe", base.get_bind())
    journal.audit("zz-test-export", "essai")


@pytest.mark.parametrize("details, attendu", [
    (["2 acces revus, 0 passe(s) a non, empreinte 0123456789ab"], 2),
    ([], None),                                                              # entree purgee avec le journal, ou jamais ecrite
    (["2 acces revus, 0 passe(s) a non", "3 acces revus, 0 passe(s) a non"], None),
    (["0 acc\u00e8s revus : essai"], None),
    ([None], None),
])
def test_lignes_du_rapport_viennent_de_la_cloture_ou_sont_inconnues(journal_ouvert, details, attendu):
    for detail in details:
        journal.ecrire_dans_session(journal_ouvert, "zz-test-export", "revue_cloturee", target="revue/4", detail=detail)
    journal.ecrire_dans_session(journal_ouvert, "zz-test-export", "revue_cloturee", target="revue/44", detail="9 acces revus, 0 passe(s)")
    assert revue_acces.lignes_du_rapport(journal_ouvert, 4) == attendu
