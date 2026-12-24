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

"""File d'attente du journal d'audit : entrees rangees, versees une fois avec leur date, alterees, perdues ; migration 0056.
SQLite memoire, donnees fictives. ASCII strict. Le blocage reel du journal : tests/audit_attente_check.py."""
import importlib.util
import logging
import os
import pathlib
import secrets
from datetime import datetime

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
import sqlalchemy as sa  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

import app  # noqa: E402
from app import appsettings, audit as audit_mod, audit_attente, audit_chaine, purge, siem  # noqa: E402
from app.models import AuditAttente, AuditLog, utcnow  # noqa: E402

VERSIONS = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions"
ACTEUR, CIBLE, DETAIL = "zz_acteur", "users/ZZ-TEST-1", "ZZ-TEST detail"


def _moteur():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    return moteur


@pytest.fixture
def moteur(monkeypatch, origine_implicite):
    moteur = _moteur()
    monkeypatch.setattr(audit_mod, "engine_annexe", moteur)
    monkeypatch.setattr(audit_attente, "engine", moteur)
    for nom, valeur in (("_direct_jusqu_a", 0.0), ("_pertes", 0), ("_pertes_tracees", 0), ("_derniere_perte", None)):
        monkeypatch.setattr(audit_attente, nom, valeur)
    return moteur


def _journal(moteur):
    with Session(moteur) as s:
        return list(s.exec(select(AuditLog).order_by(AuditLog.id)).all())


def _attente(moteur):
    with Session(moteur) as s:
        return list(s.exec(select(AuditAttente).order_by(AuditAttente.id)).all())


def _bloquer_le_journal(monkeypatch):
    def refus(*args, **kwargs):
        raise RuntimeError("journal occupe")
    monkeypatch.setattr(audit_chaine, "ecrire_entree", refus)


def _ranger_une_entree(moteur, monkeypatch):
    with monkeypatch.context() as blocage:
        _bloquer_le_journal(blocage)
        audit_mod.audit(ACTEUR, "zz_action", target=CIBLE, status=201, ip="192.0.2.7", detail=DETAIL)


def test_journal_libre_ecriture_directe_sans_file(moteur):
    audit_mod.audit(ACTEUR, "zz_action")
    assert [ligne.action for ligne in _journal(moteur)] == ["zz_action"] and not _attente(moteur)


def test_journal_refuse_entree_rangee_puis_versee_une_fois_avec_sa_date(moteur, monkeypatch):
    _ranger_une_entree(moteur, monkeypatch)
    [rangee] = _attente(moteur)
    assert not _journal(moteur)
    assert (audit_attente.verser(), audit_attente.verser()) == (1, 0)
    [ligne] = _journal(moteur)
    assert (ligne.ts, ligne.actor, ligne.action, ligne.target, ligne.status, ligne.ip, ligne.detail) == (
        rangee.ts, ACTEUR, "zz_action", CIBLE, 201, "192.0.2.7", DETAIL)
    assert not _attente(moteur)


def test_versement_interrompu_rien_de_perdu_ni_de_double(moteur, monkeypatch):
    for _ in range(3):
        _ranger_une_entree(moteur, monkeypatch)
    ecrire, appels = audit_chaine.ecrire_entree, []

    def casse_au_troisieme(*args, **kwargs):
        appels.append(1)
        if len(appels) == 3:
            raise RuntimeError("base redemarree")
        return ecrire(*args, **kwargs)

    with monkeypatch.context() as panne:
        panne.setattr(audit_chaine, "ecrire_entree", casse_au_troisieme)
        assert audit_attente.Versement().passer() is False
    assert len(_attente(moteur)) == 3 and not _journal(moteur)
    assert audit_attente.verser() == 3 and len(_journal(moteur)) == 3


def test_entree_modifiee_en_base_non_signee_au_journal(moteur, monkeypatch):
    _ranger_une_entree(moteur, monkeypatch)
    with Session(moteur) as s:
        ligne = s.exec(select(AuditAttente)).one()
        ligne.actor = "zz_autre"
        s.add(ligne)
        s.commit()
    audit_attente.verser()
    assert [(e.actor, e.action) for e in _journal(moteur)] == [("systeme", "audit_attente_alteree")]
    assert audit_attente.verser() == 0
    with Session(moteur) as s:
        assert (audit_attente.etat(s)["alterees"], audit_attente.etat(s)["en_attente"]) == (1, 0)


def test_base_indisponible_perte_comptee_sans_contenu_puis_tracee(moteur, monkeypatch, caplog):
    fermee = create_engine("sqlite:////nonexistent/zz.db")
    monkeypatch.setattr(audit_mod, "engine_annexe", fermee)
    with caplog.at_level(logging.WARNING, logger="kikan.audit"):
        for _ in range(2):
            audit_mod.audit(ACTEUR, "zz_action", target=CIBLE, detail=DETAIL)
    assert "2 depuis le demarrage" in caplog.text
    assert all(valeur not in caplog.text for valeur in (ACTEUR, "zz_action", CIBLE, DETAIL))
    with Session(moteur) as s:
        etat = audit_attente.etat(s)
    assert etat["perdues"] == 2 and etat["derniere_perte"].endswith("Z")
    audit_attente.tracer_pertes()
    audit_attente.tracer_pertes()
    assert [(e.action, e.target) for e in _journal(moteur)] == [("audit_perte", "nombre=2")]


@pytest.mark.parametrize("siem_actif, restantes", [(False, 1), (True, 2)])
def test_conservation_appliquee_a_la_file(moteur, monkeypatch, siem_actif, restantes):
    for _ in range(2):
        _ranger_une_entree(moteur, monkeypatch)
    with Session(moteur) as s:
        ancienne = s.exec(select(AuditAttente).order_by(AuditAttente.id)).first()
        ancienne.ts = datetime(2000, 1, 1)
        s.add(ancienne)
        s.commit()
        audit_attente.purger(s, datetime(2001, 1, 1), siem_actif=siem_actif)
        s.commit()
    assert len(_attente(moteur)) == restantes
    assert purge.audit_attente is audit_attente


def _recopie(ligne):
    return AuditAttente(**ligne.model_dump(exclude={"id"}))


def _actions(moteur):
    return [ligne.action for ligne in _journal(moteur)]


def _etat(moteur):
    with Session(moteur) as s:
        return audit_attente.etat(s)


def test_ligne_recopiee_dans_la_file_une_seule_trace(moteur, monkeypatch):
    _ranger_une_entree(moteur, monkeypatch)
    [rangee] = _attente(moteur)
    with Session(moteur) as s:
        s.add(_recopie(rangee))
        s.commit()
    audit_attente.verser()
    assert _actions(moteur) == ["zz_action", "audit_attente_deja_au_journal"]
    assert not _attente(moteur) and _etat(moteur)["alterees"] == 0


def test_ligne_reinseree_apres_versement_une_seule_trace(moteur, monkeypatch):
    _ranger_une_entree(moteur, monkeypatch)
    copie = _recopie(_attente(moteur)[0])
    audit_attente.verser()
    with Session(moteur) as s:
        s.add(copie)
        s.commit()
    audit_attente.verser()
    assert _actions(moteur) == ["zz_action", "audit_attente_deja_au_journal"]
    assert not _attente(moteur) and _etat(moteur)["alterees"] == 0


def test_connexion_coupee_a_la_validation_une_seule_trace(moteur, monkeypatch):
    valider, appels = Session.commit, []

    def valider_puis_couper(session):
        valider(session)
        appels.append(1)
        if len(appels) == 1:
            raise RuntimeError("connexion coupee")

    with monkeypatch.context() as coupure:
        coupure.setattr(Session, "commit", valider_puis_couper)
        audit_mod.audit(ACTEUR, "zz_action", target=CIBLE)
    assert len(_attente(moteur)) == 1
    audit_attente.verser()
    assert _actions(moteur) == ["zz_action", "audit_attente_deja_au_journal"]
    assert _etat(moteur)["alterees"] == 0


@pytest.mark.parametrize("fausse_signature", [False, True], ids=["non signee", "empreinte fausse"])
def test_fausse_ligne_au_journal_ne_fait_pas_ecarter_la_vraie_entree(moteur, monkeypatch, fausse_signature):
    _ranger_une_entree(moteur, monkeypatch)
    [rangee] = _attente(moteur)
    chaine = {"chaine_seq": 999, "chaine_precedent": "0" * 64, "chaine_empreinte": "0" * 64} if fausse_signature else {}
    with Session(moteur) as s:
        s.add(AuditLog(**{champ: getattr(rangee, champ) for champ in audit_attente.CHAMPS}, **chaine))
        s.commit()
    audit_attente.verser()
    assert _actions(moteur) == ["zz_action", "zz_action"] and not _attente(moteur)


def test_la_purge_du_journal_efface_les_lignes_echues_de_la_file(moteur, monkeypatch):
    monkeypatch.delenv("KIKAN_SIEM_ACTIF", raising=False)
    siem.recharger(siem.ConfigSiem(actif=False))
    for _ in range(2):
        _ranger_une_entree(moteur, monkeypatch)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        ancienne = s.exec(select(AuditAttente).order_by(AuditAttente.id)).first()
        ancienne.ts = datetime(2000, 1, 1)
        s.add(ancienne)
        s.commit()
        purge.purger_audit(s, "zz_admin", now_utc=utcnow())
    assert len(_attente(moteur)) == 1


def test_le_fil_de_versement_trace_les_pertes(moteur):
    audit_attente.compter_perte(RuntimeError())
    assert audit_attente.Versement().passer() is True
    assert [(e.action, e.target) for e in _journal(moteur)] == [("audit_perte", "nombre=1")]


@pytest.mark.parametrize("action, severite", [("audit_perte", 4), ("audit_attente_alteree", 4),
                                              ("audit_attente_deja_au_journal", 6)])
def test_niveau_siem_des_pertes_et_alterations(action, severite):
    entree = siem.EntreeSiem(id=1, ts=datetime(2026, 12, 2), actor="systeme", action=action, target=None, status=None,
                             ip=None, confirme_par=None, chaine_seq=1, chaine_empreinte="0" * 64)
    trame = siem.formater_rfc5424(entree, siem.ConfigSiem(actif=True, hote="127.0.0.1"))
    assert trame.startswith(f"<{80 + severite}>1 ".encode())


def test_migration_0056_montee_descente_remontee():
    spec = importlib.util.spec_from_file_location("m0056", VERSIONS / "0056_audit_attente.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "0055"
    with sa.create_engine("sqlite://").begin() as c, Operations.context(MigrationContext.configure(c)):
        for _ in range(2):
            migration.upgrade()
            colonnes = {col["name"] for col in sa.inspect(c).get_columns("audit_attente")}
            assert colonnes == set(AuditAttente.__table__.columns.keys())
            migration.downgrade()
            assert not sa.inspect(c).has_table("audit_attente")
