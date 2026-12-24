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

"""Origine signee de la chaine d'audit : seule l'activation la cree, et son absence reste une rupture."""
from datetime import datetime, timedelta
import os

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from sqlalchemy import delete, update
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import appsettings, audit_chaine, purge, siem
from app.models import AuditAncre, AuditAttente, AuditLog, Setting

MAINTENANT = datetime(2026, 12, 2, 12, 0, 0)
VIEUX = MAINTENANT - timedelta(days=300)
RECENT = MAINTENANT - timedelta(days=10)
COLONNES = ("chaine_seq", "chaine_precedent", "chaine_empreinte")


@pytest.fixture(autouse=True)
def _env_propre(monkeypatch):
    monkeypatch.delenv("KIKAN_AUDIT_HMAC_KEY", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_ACTIF", raising=False)
    siem.recharger(siem.ConfigSiem(actif=False))


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for modele in (AuditLog, AuditAncre, AuditAttente, Setting):
        modele.__table__.create(moteur)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        yield s


def _ecrire(session, *horodatages):
    for ts in horodatages:
        audit_chaine.ecrire_entree(session, "zz-test", "zz_action", ts=ts)
    session.commit()


def _statut(session):
    return audit_chaine.verifier_chaine(session)["statut"]


def _chaine_active(session, *horodatages, activee_le=None):
    audit_chaine.ecrire_entree(session, "systeme", "audit_chaine_activee", ts=activee_le, activation=True)
    _ecrire(session, *horodatages)
    assert _statut(session) == "ok"


def _vider(session, colonnes=COLONNES, *conditions):
    session.execute(update(AuditLog).where(*conditions).values({c: None for c in colonnes}))
    session.commit()


def test_activation_apres_des_lignes_anterieures(session):
    session.add(AuditLog(actor="zz-test", action="zz_historique"))
    session.commit()
    audit_chaine.activer_chaine(session)
    _ecrire(session, RECENT)
    rapport = audit_chaine.verifier_chaine(session)
    assert (rapport["non_chainees_avant"], rapport["chainees"], rapport["dernier_seq"]) == (1, 2, 2)
    origine = session.exec(select(AuditLog).where(AuditLog.chaine_seq == 1)).one()
    assert (origine.actor, origine.action) == ("systeme", "audit_chaine_activee")


def test_activation_refusee_si_la_chaine_existe_deja(session):
    _chaine_active(session)
    with pytest.raises(RuntimeError):
        audit_chaine.activer_chaine(session)


def test_journal_jamais_active_en_rupture(session):
    rapport = audit_chaine.verifier_chaine(session)
    assert (rapport["statut"], rapport["motif_rupture"]) == ("rupture", "origine_absente")


@pytest.mark.parametrize("ancres_videes", [False, True])
@pytest.mark.parametrize("purge_prealable", [False, True])
@pytest.mark.parametrize("colonnes", [COLONNES, *[(c,) for c in COLONNES], COLONNES[:2], COLONNES[1:]])
@pytest.mark.parametrize("etendue", ["tout", "debut", "fin"])
def test_colonnes_videes_restent_en_rupture(session, etendue, colonnes, purge_prealable, ancres_videes):
    _chaine_active(session, VIEUX, RECENT, RECENT, RECENT, activee_le=VIEUX)
    if purge_prealable:
        assert purge.purger_audit(session, "zz-test", now_utc=MAINTENANT)["supprimees"] == 2
    milieu = 3 if not purge_prealable else 4
    portee = {"tout": [], "debut": [AuditLog.id <= milieu], "fin": [AuditLog.id > milieu]}[etendue]
    _vider(session, colonnes, *portee)
    if ancres_videes:
        session.execute(delete(AuditAncre))
        session.commit()
    assert _statut(session) == "rupture"
    _ecrire(session, RECENT, RECENT)
    assert _statut(session) == "rupture"


@pytest.mark.parametrize("etendue", ["tout", "debut", "fin"])
@pytest.mark.parametrize("ancres_videes", [False, True])
@pytest.mark.parametrize("purge_prealable", [False, True])
@pytest.mark.parametrize("colonnes", [COLONNES, *[(c,) for c in COLONNES], COLONNES[:2], COLONNES[1:]])
def test_une_purge_ne_retablit_pas_une_chaine_videe(session, etendue, ancres_videes, purge_prealable, colonnes):
    _chaine_active(session, VIEUX, RECENT, RECENT, RECENT, activee_le=VIEUX)
    if purge_prealable:
        purge.purger_audit(session, "zz-test", now_utc=MAINTENANT)
    portee = {"tout": [], "debut": [AuditLog.id <= 4], "fin": [AuditLog.id > 4]}[etendue]
    _vider(session, colonnes, *portee)
    if ancres_videes:
        session.execute(delete(AuditAncre))
        session.commit()
    _ecrire(session, RECENT)
    for jours in (400, 800):
        purge.purger_audit(session, "zz-test", now_utc=MAINTENANT + timedelta(days=jours))
        assert _statut(session) == "rupture"


def test_journal_entierement_supprime_reste_en_rupture(session):
    _chaine_active(session, RECENT)
    session.execute(delete(AuditLog))
    session.commit()
    assert _statut(session) == "rupture"
    _ecrire(session, RECENT)
    rapport = audit_chaine.verifier_chaine(session)
    assert (rapport["statut"], rapport["motif_rupture"]) == ("rupture", "origine_absente")
    resultat = purge.purger_audit(session, "zz-test", now_utc=MAINTENANT + timedelta(days=400))
    assert resultat["raison_suspension_chaine"] == "origine_absente"
    assert purge._resultat_execution(resultat) == (0, "suspendue", "origine_absente")
    trace = session.exec(select(AuditLog).where(AuditLog.action == "audit_purge")).one()
    assert trace.detail.endswith("suspendue (origine_absente)")
    assert _statut(session) == "rupture"


@pytest.mark.parametrize("precedent", [audit_chaine.GENESIS_HASH, "a" * 64])
def test_une_purge_ne_valide_pas_une_origine_reecrite(session, precedent):
    _chaine_active(session, RECENT)
    session.execute(delete(AuditLog))
    _ecrire(session, RECENT)
    session.execute(update(AuditLog).values(chaine_precedent=precedent))
    session.commit()
    for jours in (400, 800):
        resultat = purge.purger_audit(session, "zz-test", now_utc=MAINTENANT + timedelta(days=jours))
        assert (resultat["supprimees"], resultat["raison_suspension_chaine"]) == (0, "origine_absente")
        assert _statut(session) == "rupture"


ANCRE_FACTICE = {"motif": "purge_rgpd", "nb_supprimees": 0, "ancre_precedente": audit_chaine.GENESIS_HASH, "ancre_empreinte": "0" * 64}


@pytest.mark.parametrize("tete", [
    AuditLog(actor="zz-test", action="zz_factice", chaine_seq=0, chaine_empreinte=audit_chaine.GENESIS_HASH),
    AuditLog(actor="zz-test", action="zz_factice", chaine_seq=0, chaine_empreinte="a" * 64),
    AuditAncre(dernier_seq_purge=0, prochain_seq=1, dernier_empreinte_purgee=audit_chaine.GENESIS_HASH, **ANCRE_FACTICE),
])
def test_une_tete_factice_ne_fait_pas_signer_une_origine(session, tete):
    _chaine_active(session, RECENT)
    session.execute(delete(AuditLog))
    modele = type(tete)
    session.add(modele(**tete.model_dump()))
    _ecrire(session, RECENT, RECENT)
    session.execute(delete(AuditAncre))
    session.execute(delete(AuditLog).where(AuditLog.action == "zz_factice"))
    session.commit()
    rapport = audit_chaine.verifier_chaine(session)
    assert (rapport["statut"], rapport["motif_rupture"]) == ("rupture", "origine_absente")


def test_une_ancre_factice_ne_fait_pas_signer_une_vraie_ancre(session):
    _chaine_active(session, VIEUX, VIEUX, RECENT, activee_le=VIEUX)
    session.execute(delete(AuditLog).where(AuditLog.chaine_seq <= 2))
    factice = AuditAncre(dernier_seq_purge=2, prochain_seq=3, dernier_empreinte_purgee="0" * 64, **ANCRE_FACTICE)
    session.add(factice)
    session.commit()
    resultat = purge.purger_audit(session, "zz-test", now_utc=MAINTENANT)
    assert (resultat["supprimees"], resultat["raison_suspension_chaine"]) == (0, "origine_absente")
    session.delete(factice)
    session.commit()
    assert _statut(session) == "rupture"


def test_suspension_affichee_meme_si_le_siem_limite_la_purge():
    resultat = {"supprimees": 0, "limitee_par_siem": True, "purge_chaine_suspendue": True, "raison_suspension_chaine": "origine_absente"}
    assert purge._resultat_execution(resultat) == (0, "suspendue", "origine_absente")


@pytest.mark.parametrize("etendue", ["tout", "debut"])
def test_une_purge_conserve_les_lignes_videes(session, etendue):
    _chaine_active(session, VIEUX, VIEUX, RECENT, activee_le=VIEUX)
    _vider(session, COLONNES, *([AuditLog.id <= 3] if etendue == "debut" else []))
    resultat = purge.purger_audit(session, "zz-test", now_utc=MAINTENANT)
    assert (resultat["supprimees"], resultat["raison_suspension_chaine"]) == (0, "origine_absente")


@pytest.mark.parametrize("valeurs", [
    {"chaine_precedent": "a" * 64}, {"chaine_empreinte": "a" * 64}, {"chaine_seq": 2}, {"chaine_empreinte": "\u00e9"}, {"chaine_precedent": "\u00e9"}, {"action": "zz_autre"},
])
def test_origine_fausse_en_rupture(session, valeurs):
    _chaine_active(session, RECENT)
    session.execute(update(AuditLog).where(AuditLog.chaine_seq == 1).values(valeurs))
    session.commit()
    assert _statut(session) == "rupture"


def test_origine_supprimee_en_rupture(session):
    _chaine_active(session, RECENT)
    session.execute(delete(AuditLog).where(AuditLog.chaine_seq == 1))
    session.commit()
    assert _statut(session) == "rupture"
    resultat = purge.purger_audit(session, "zz-test", now_utc=MAINTENANT + timedelta(days=400))
    assert purge._resultat_execution(resultat) == (0, "suspendue", "origine_absente")


def _purger(session, jours=0):
    return purge.purger_audit(session, "zz-test", now_utc=MAINTENANT + timedelta(days=jours))


def _reste_en_rupture(session, motif):
    """La rupture survit a de nouvelles ecritures et a des purges ulterieures."""
    for etape in (lambda: None, lambda: _ecrire(session, RECENT), lambda: _purger(session, 400), lambda: _purger(session, 800)):
        etape()
        rapport = audit_chaine.verifier_chaine(session)
        assert (rapport["statut"], rapport["motif_rupture"]) == ("rupture", motif)


def _deux_ancres(session):
    _chaine_active(session, VIEUX, RECENT, MAINTENANT, MAINTENANT + timedelta(days=300), activee_le=VIEUX)
    _purger(session)
    _purger(session, 200)
    assert _statut(session) == "ok"
    ancres = session.exec(select(AuditAncre).order_by(AuditAncre.id)).all()
    assert len(ancres) == 2
    return ancres


@pytest.mark.parametrize("rang", [0, 1])
def test_ancre_recopiee_en_rupture(session, rang):
    copie = _deux_ancres(session)[rang].model_dump(exclude={"id"})
    session.add(AuditAncre(**copie))
    session.commit()
    _reste_en_rupture(session, "ancre_alteree")


def test_ancienne_ancre_seule_en_rupture(session):
    session.delete(_deux_ancres(session)[1])
    session.commit()
    _reste_en_rupture(session, "sequence_rompue")


@pytest.mark.parametrize("purge_prealable", [False, True])
def test_colonnes_videes_au_milieu_seulement_en_rupture(session, purge_prealable):
    _chaine_active(session, VIEUX, RECENT, RECENT, RECENT, activee_le=VIEUX)
    if purge_prealable:
        assert _purger(session)["supprimees"] == 2
    _vider(session, COLONNES, AuditLog.chaine_seq == 4)
    _reste_en_rupture(session, "ligne_non_chainee")


def test_origine_ecrite_par_une_version_anterieure_acceptee(session):
    """Avant l'activation explicite, la premiere ecriture ordinaire portait deja l'origine signee."""
    session.add(AuditLog(actor="zz-test", action="zz_historique", ts=VIEUX))
    audit_chaine.ecrire_entree(session, "zz-test", "zz_premiere", ts=RECENT, activation=True)
    _ecrire(session, RECENT)
    assert _statut(session) == "ok"
    purge.purger_audit(session, "zz-test", now_utc=MAINTENANT)
    rapport = audit_chaine.verifier_chaine(session)
    assert (rapport["statut"], rapport["non_chainees_avant"]) == ("ok", 0)


def test_purges_successives_sans_fausse_rupture(session):
    session.add(AuditLog(actor="zz-test", action="zz_historique", ts=VIEUX))
    _chaine_active(session, VIEUX, RECENT)
    for jours in (0, 400, 800):
        purge.purger_audit(session, "zz-test", now_utc=MAINTENANT + timedelta(days=jours))
        assert _statut(session) == "ok"


@pytest.mark.parametrize("statut, code", [("ok", 0), ("rupture", 2)])
def test_code_de_sortie(monkeypatch, session, statut, code):
    from app import db
    monkeypatch.setattr(db, "engine", session.get_bind())
    if statut == "ok":
        _chaine_active(session)
    assert audit_chaine.main() == code
