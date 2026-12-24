# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Tests unitaires du chainage d'audit HMAC-SHA-256, des ancres de purge, de l'ordre des verrous (rang 8)
et de l'export SIEM syslog RFC 5424 (UDP, TCP, TLS, anti-SSRF, file bornee, minimisation RGPD).
"""
from datetime import datetime, timedelta, timezone
import ipaddress
import os
import queue
import socket
import ssl
import threading
import time

os.environ.setdefault("KIKAN_ENV", "development")

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import pytest
from sqlalchemy import event, insert, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import appsettings, audit_chaine, netguard, purge, siem
from app.models import AuditAncre, AuditAttente, AuditLog, Setting
from tests.lignes_signees import ajouter_a_la_suite, poser_position_zero

pytestmark = pytest.mark.usefixtures("origine_implicite")


def _moteur_memoire():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AuditLog.__table__.create(moteur)
    AuditAncre.__table__.create(moteur)
    AuditAttente.__table__.create(moteur)
    Setting.__table__.create(moteur)
    return moteur


def _moteur_siem(tmp_path, nom="siem"):
    moteur = create_engine(f"sqlite:///{tmp_path.as_posix()}/{nom}.db", connect_args={"check_same_thread": False, "timeout": 10})

    @event.listens_for(moteur, "connect")
    def _sqlite_rapide(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=MEMORY")
        cur.execute("PRAGMA synchronous=OFF")
        cur.close()

    AuditLog.__table__.create(moteur)
    AuditAncre.__table__.create(moteur)
    AuditAttente.__table__.create(moteur)
    Setting.__table__.create(moteur)
    return moteur


def _poser_curseur_siem(moteur, valeur="0"):
    with Session(moteur) as s:
        s.add(Setting(key=siem.CLE_CURSEUR, value=valeur))
        poser_position_zero(s)


def _demarrer_siem_active(exp, moteur):
    """Position d'export posee avant le demarrage : le fil ne doit jamais lire un journal sans origine ni position,
    etat absent en production (origine ecrite par la migration 0040) qui le met en attente 30 s."""
    _poser_curseur_siem(moteur, "0")
    exp.demarrer()


def _ajouter_audit_siem(moteur, seq, action, actor="admin", status=200):
    with Session(moteur) as s:
        ajouter_a_la_suite(s, seq, action=action, actor=actor, status=status)


@pytest.fixture(autouse=True)
def _env_propre(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    monkeypatch.delenv("KIKAN_AUDIT_HMAC_KEY", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_ACTIF", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_HOTE", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_PORT", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_PROTOCOLE", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_CA_BUNDLE", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_CERT_CLIENT", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_CLE_CLIENT", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_MTLS_OBLIGATOIRE", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_NOM_SERVEUR", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_FENETRE_ALERTE_MS", raising=False)
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "autoriser")
    siem.recharger(siem.ConfigSiem(actif=False))
    yield
    siem.recharger(siem.ConfigSiem(actif=False))


# --- 1. Chainage HMAC-SHA-256 et detection d'alterations ---

def test_journal_vide_et_lignes_anterieures_non_chainees():
    moteur = _moteur_memoire()
    with Session(moteur) as s:
        r0 = audit_chaine.verifier_chaine(s)
        assert (r0["statut"], r0["motif_rupture"]) == ("rupture", "origine_absente")
        assert r0["total"] == 0
        assert r0["chainees"] == 0

        # Lignes historiques pre-migration (sans empreinte)
        s.add(AuditLog(actor="admin", action="login_ok", detail="historique 1"))
        s.add(AuditLog(actor="admin", action="login_ok", detail="historique 2"))
        s.commit()

        r1 = audit_chaine.verifier_chaine(s)
        assert (r1["statut"], r1["motif_rupture"]) == ("rupture", "origine_absente")
        assert r1["total"] == 2
        assert r1["non_chainees_avant"] == 2
        assert r1["chainees"] == 0

        # Demarrage du chainage apres les lignes historiques
        e1 = audit_chaine.ecrire_entree(s, "admin", "POST /users", target="users/1", status=201, ip="10.0.0.5")
        e2 = audit_chaine.ecrire_entree(s, "admin", "PUT /users/1", target="users/1", status=200, ip="10.0.0.5")
        s.commit()

        assert e1.chaine_seq == 1
        assert e1.chaine_precedent == audit_chaine.GENESIS_HASH
        assert e2.chaine_seq == 2
        assert e2.chaine_precedent == e1.chaine_empreinte

        r2 = audit_chaine.verifier_chaine(s)
        assert r2["statut"] == "ok"
        assert r2["total"] == 4
        assert r2["non_chainees_avant"] == 2
        assert r2["chainees"] == 2
        assert r2["premier_id_chaine"] == e1.id
        assert r2["dernier_id_chaine"] == e2.id
        assert r2["dernier_seq"] == 2
        assert r2["premiere_rupture_id"] is None


def test_detection_modification_suppression_insertion():
    moteur = _moteur_memoire()
    with Session(moteur) as s:
        e1 = audit_chaine.ecrire_entree(s, "alice_admin", "action_1", detail="donnee_privee_A")
        e2 = audit_chaine.ecrire_entree(s, "bob_admin", "action_2", detail="donnee_privee_B", status=200)
        e3 = audit_chaine.ecrire_entree(s, "carol_admin", "action_3", detail="donnee_privee_C", status=200)
        s.commit()
        id1, id2, id3 = e1.id, e2.id, e3.id
        orig_detail = e2.detail

        # A. Modification d'un champ sur e2
        s.execute(update(AuditLog).where(AuditLog.id == id2).values(detail="modifie_frauduleusement"))
        s.commit()
        r_mod = audit_chaine.verifier_chaine(s)
        assert r_mod["statut"] == "rupture"
        assert r_mod["premiere_rupture_id"] == id2
        assert r_mod["motif_rupture"] == "empreinte_invalide"
        # Aucune donnee personnelle dans le rapport
        assert "bob_admin" not in str(r_mod)
        assert "donnee_privee" not in str(r_mod)

        # Restaure e2 -> ok
        s.execute(update(AuditLog).where(AuditLog.id == id2).values(detail=orig_detail))
        s.commit()
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"

        # B. Insertion d'une ligne non chainee apres le demarrage
        intrus = AuditLog(actor="intrus", action="fake", detail="sans_empreinte")
        s.add(intrus)
        s.commit()
        r_ins = audit_chaine.verifier_chaine(s)
        assert r_ins["statut"] == "rupture"
        assert r_ins["premiere_rupture_id"] == intrus.id
        assert r_ins["motif_rupture"] == "ligne_non_chainee"
        s.delete(intrus)
        s.commit()
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"

        # C. Insertion d'une ligne avec empreinte forgee
        faux = AuditLog(
            actor="intrus",
            action="fake",
            chaine_seq=4,
            chaine_precedent=e3.chaine_empreinte,
            chaine_empreinte="a" * 64,
        )
        s.add(faux)
        s.commit()
        r_forge = audit_chaine.verifier_chaine(s)
        assert r_forge["statut"] == "rupture"
        assert r_forge["premiere_rupture_id"] == faux.id
        assert r_forge["motif_rupture"] == "empreinte_invalide"
        s.delete(faux)
        s.commit()

        # D. Suppression au milieu (e2)
        s.delete(s.get(AuditLog, id2))
        s.commit()
        r_del = audit_chaine.verifier_chaine(s)
        assert r_del["statut"] == "rupture"
        assert r_del["premiere_rupture_id"] == id3
        assert r_del["motif_rupture"] == "sequence_rompue"

        # E. Suppression en tete sans ancre (e1)
        s.delete(s.get(AuditLog, id1))
        s.commit()
        r_head = audit_chaine.verifier_chaine(s)
        assert r_head["statut"] == "rupture"
        assert r_head["premiere_rupture_id"] == id3


def test_cle_hmac_dediee_et_garde_production(monkeypatch):
    moteur = _moteur_memoire()
    monkeypatch.setenv("KIKAN_AUDIT_HMAC_KEY", "k" * 40)
    with Session(moteur) as s:
        audit_chaine.ecrire_entree(s, "admin", "action_cle")
        s.commit()
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"

        # Autre cle -> rupture detectee
        monkeypatch.setenv("KIKAN_AUDIT_HMAC_KEY", "z" * 40)
        r = audit_chaine.verifier_chaine(s)
        assert r["statut"] == "rupture"
        assert r["motif_rupture"] == "empreinte_invalide"

    # Cle trop courte en production -> RuntimeError
    from app import auth as auth_mod
    monkeypatch.setattr(auth_mod, "IS_PROD", True)
    monkeypatch.setenv("KIKAN_AUDIT_HMAC_KEY", "trop_court")
    with pytest.raises(RuntimeError):
        audit_chaine._secret_base()


# --- 2. Purge RGPD et points d'ancrage signes ---

def test_purge_partielle_totale_consecutive_et_alteration_ancre():
    moteur = _moteur_memoire()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    moyen = maintenant - timedelta(days=220)
    recent = maintenant - timedelta(days=10)

    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        audit_chaine.ecrire_entree(s, "admin", "vieux_1", ts=vieux)
        audit_chaine.ecrire_entree(s, "admin", "vieux_2", ts=vieux + timedelta(minutes=1))
        audit_chaine.ecrire_entree(s, "admin", "moyen_3", ts=moyen)
        e_rec = audit_chaine.ecrire_entree(s, "admin", "recent_4", ts=recent)
        s.commit()

        # 1. Purge partielle : 1, 2, 3 supprimes, 4 conserve + audit_purge (seq 5)
        res = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res["supprimees"] == 3
        r1 = audit_chaine.verifier_chaine(s)
        assert r1["statut"] == "ok"
        assert r1["ancres_purge"] == 1
        assert r1["chainees"] == 2
        assert r1["premier_id_chaine"] == e_rec.id
        assert r1["dernier_seq"] == 5

        # 2. Suppression en tete non autorisee apres purge -> detectee
        id_rec = e_rec.id
        sauvegarde = AuditLog(
            id=e_rec.id, ts=e_rec.ts, actor=e_rec.actor, action=e_rec.action,
            target=e_rec.target, status=e_rec.status, ip=e_rec.ip, detail=e_rec.detail,
            confirme_par=e_rec.confirme_par, chaine_seq=e_rec.chaine_seq,
            chaine_precedent=e_rec.chaine_precedent, chaine_empreinte=e_rec.chaine_empreinte,
        )
        s.delete(s.get(AuditLog, id_rec))
        s.commit()
        r_bad = audit_chaine.verifier_chaine(s)
        assert r_bad["statut"] == "rupture"
        assert r_bad["motif_rupture"] == "sequence_rompue"
        s.add(sauvegarde)
        s.commit()
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"

        # 3. Seconde purge (totale sur les lignes existantes) : une date future de 1 an purge tout
        futur = maintenant + timedelta(days=400)
        res2 = purge.purger_audit(s, "admin", now_utc=futur)
        assert res2["supprimees"] == 2
        r2 = audit_chaine.verifier_chaine(s)
        assert r2["statut"] == "ok"
        assert r2["ancres_purge"] == 2
        assert r2["chainees"] == 1  # la ligne audit_purge elle-meme
        assert r2["dernier_seq"] == 6

        # 4. Alteration d'une ancre -> detectee
        ancre = s.exec(select(AuditAncre).order_by(AuditAncre.id.asc())).first()
        s.execute(update(AuditAncre).where(AuditAncre.id == ancre.id).values(nb_supprimees=999))
        s.commit()
        r_ancre = audit_chaine.verifier_chaine(s)
        assert r_ancre["statut"] == "rupture"
        assert r_ancre["motif_rupture"] == "ancre_alteree"


def test_purge_prend_le_verrou_de_chaine_avant_la_suppression_du_lot(monkeypatch):
    """Chaque lot prend le verrou global du journal avant toute lecture ou suppression, comme l'ecrivain."""
    moteur = _moteur_memoire()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        audit_chaine.ecrire_entree(s, "admin", "vieux_1", ts=maintenant - timedelta(days=300))
        audit_chaine.ecrire_entree(s, "admin", "recent_2", ts=maintenant - timedelta(days=10))
        s.commit()

        ordre: list[str] = []
        original = audit_chaine.verrouiller_chaine
        monkeypatch.setattr(audit_chaine, "verrouiller_chaine", lambda session: (ordre.append("verrou"), original(session)))

        @event.listens_for(moteur, "before_cursor_execute")
        def _espion(_conn, _curseur, statement, *_args):
            if statement.lstrip().upper().startswith("DELETE FROM AUDIT_LOG"):
                ordre.append("delete")

        res = purge.purger_audit(s, "admin", now_utc=maintenant)
        event.remove(moteur, "before_cursor_execute", _espion)
        assert res["supprimees"] == 1
        assert ordre[0] == "verrou" and "delete" in ordre and ordre.index("verrou") < ordre.index("delete")
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"

        # Rien a supprimer : aucune ancre supplementaire (une purge concurrente a pu passer avant).
        avant = audit_chaine.verifier_chaine(s)["ancres_purge"]
        res_vide = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res_vide["supprimees"] == 0
        assert audit_chaine.verifier_chaine(s)["ancres_purge"] == avant


# --- 3. Ordre des verrous (rang 8) et non-emission SIEM en cas de rollback ---

def test_ordre_verrou_chaine_rang_8_apres_flush():
    journal = []

    class _ResVide:
        def first(self):
            return None

    class _SessionSpy:
        info = {}

        def flush(self):
            journal.append(("flush",))

        def execute(self, stmt, params=None):
            if "pg_advisory_xact_lock" in str(stmt):
                journal.append(("advisory", int((params or {}).get("cle"))))
            return _ResVide()

        def exec(self, _stmt):
            journal.append(("select_tete",))
            return _ResVide()

        def add(self, obj):
            journal.append(("add", type(obj).__name__, obj.chaine_seq))

    s = _SessionSpy()
    row = audit_chaine.ecrire_entree(s, "admin", "test_verrou")
    assert row.chaine_seq == 1
    # Flush des ecritures metier AVANT le verrou de rang 8 (4_100_841), puis lecture tete, ajout, flush
    assert journal[0] == ("flush",)
    assert journal[1] == ("advisory", audit_chaine.VERROU_CHAINE)
    assert journal[2] == ("select_tete",)
    assert ("add", "AuditLog", 1) in journal
    assert journal[-1] == ("flush",)


def test_siem_non_emis_sur_rollback_et_emis_sur_commit(monkeypatch):
    from app.audit import audit_en_file

    recus = []
    monkeypatch.setattr(siem, "enfiler", lambda e: (recus.append(e), True)[1])
    moteur = _moteur_memoire()
    with moteur.connect() as connexion:   # BEGIN explicite : l'annulation emporte aussi les points de sauvegarde liberes
        connexion.connection.dbapi_connection.isolation_level = None
    event.listen(moteur, "begin", lambda connexion: connexion.exec_driver_sql("BEGIN"))
    with Session(moteur) as s:
        audit_chaine.ecrire_entree(s, "admin", "annulee")
        s.rollback()
        assert recus == []

        # Savepoint valide puis transaction racine annulee : aucune emission SIEM ni entree en file
        sp = s.begin_nested()
        audit_chaine.ecrire_entree(s, "admin", "savepoint_annule")
        audit_en_file(s, "systeme", "delegation_terminee", target="delegations/1")
        sp.commit()
        assert recus == []
        s.rollback()
        assert recus == []
        assert s.exec(select(AuditAttente.target)).all() == []

        # Savepoint valide puis transaction racine validee : emis une seule fois apres le commit racine
        sp2 = s.begin_nested()
        audit_chaine.ecrire_entree(s, "admin", "validee")
        audit_en_file(s, "systeme", "delegation_terminee", target="delegations/2")
        sp2.commit()
        assert recus == []
        s.commit()
        assert [e.action for e in recus] == ["validee"]
        assert s.exec(select(AuditAttente.target)).all() == ["delegations/2"]


def _journal_et_siem(monkeypatch, scenario):
    """Joue `scenario(session)` puis compare les actions validees en base et celles deposees au SIEM."""
    recus = []
    monkeypatch.setattr(siem, "enfiler", lambda e: (recus.append(e.action), True)[1])
    with Session(_moteur_memoire()) as s:
        scenario(s)
        en_base = list(s.exec(select(AuditLog.action).order_by(AuditLog.id)).all())
    return en_base, recus


def test_siem_savepoint_annule_ne_perd_que_ses_entrees(monkeypatch):
    def scenario(s):
        audit_chaine.ecrire_entree(s, "demo", "avant")
        garde = s.begin_nested()
        audit_chaine.ecrire_entree(s, "demo", "point_valide")
        garde.commit()
        annule = s.begin_nested()
        englobe = s.begin_nested()
        audit_chaine.ecrire_entree(s, "demo", "point_annule")
        englobe.commit()
        annule.rollback()
        audit_chaine.ecrire_entree(s, "demo", "apres")
        s.begin_nested()
        audit_chaine.ecrire_entree(s, "demo", "point_encore_ouvert")
        s.commit()

    en_base, recus = _journal_et_siem(monkeypatch, scenario)
    assert en_base == ["avant", "point_valide", "apres", "point_encore_ouvert"]
    assert recus == en_base


def test_siem_erreur_de_flush_dans_un_savepoint_ne_retire_que_ses_entrees(monkeypatch):
    def scenario(s):
        s.exec(insert(Setting).values(key="DEMO-CLE", value="1"))
        audit_chaine.ecrire_entree(s, "demo", "avant")
        with pytest.raises(IntegrityError):
            with s.begin_nested():
                with s.begin_nested():
                    audit_chaine.ecrire_entree(s, "demo", "sous_point_libere")
                audit_chaine.ecrire_entree(s, "demo", "dans_le_point")
                s.add(Setting(key="DEMO-CLE", value="2"))
                s.flush()
        s.commit()

    en_base, recus = _journal_et_siem(monkeypatch, scenario)
    assert en_base == ["avant"]
    assert recus == en_base


def test_un_lot_ecrit_les_memes_entrees_que_des_ecritures_successives(monkeypatch):
    fige = datetime(2026, 12, 1, 8, 30)
    monkeypatch.setattr(audit_chaine, "utcnow", lambda: fige)
    details = [f"detail {n}" for n in range(1500)]   # plus d'un envoi : l'ordre des identifiants doit tenir entre deux

    def une_a_une(s):
        for detail in details:
            audit_chaine.ecrire_entree(s, "demo", "masse", target="lot/1", detail=detail, confirme_par="valideur")

    def en_lot(s):
        audit_chaine.ecrire_lot(s, "demo", "masse", details, target="lot/1", confirme_par="valideur")

    def journal(ecrire):
        recus = []
        monkeypatch.setattr(siem, "enfiler", lambda e: (recus.append(e), True)[1])
        with Session(_moteur_memoire()) as s:
            audit_chaine.ecrire_entree(s, "demo", "avant")
            ecrire(s)
            audit_chaine.ecrire_entree(s, "demo", "apres")
            s.commit()
            assert audit_chaine.verifier_chaine(s)["statut"] == "ok"
            return [ligne.model_dump() for ligne in s.exec(select(AuditLog).order_by(AuditLog.id)).all()], recus

    lignes, recus = journal(en_lot)
    assert len(lignes) == len(recus) == len(details) + 2
    assert (lignes, recus) == journal(une_a_une)


def test_un_lot_vide_n_ecrit_rien_et_un_journal_sans_origine_reste_signale():
    with Session(_moteur_memoire()) as s:
        audit_chaine.ecrire_lot(s, "demo", "masse", [])
        assert s.exec(select(AuditLog)).all() == []
        audit_chaine.ecrire_lot(s, "demo", "masse", ["a", "b"])
        premiere, seconde = s.exec(select(AuditLog).order_by(AuditLog.id)).all()
        assert premiere.chaine_precedent == audit_chaine.ORIGINE_ABSENTE
        assert seconde.chaine_precedent == premiere.chaine_empreinte


def test_siem_savepoint_ferme_sans_commit(monkeypatch):
    def scenario(s):
        audit_chaine.ecrire_entree(s, "demo", "avant")
        point = s.begin_nested()
        audit_chaine.ecrire_entree(s, "demo", "dans_le_point")
        point.close()
        s.commit()

    en_base, recus = _journal_et_siem(monkeypatch, scenario)
    assert en_base == ["avant"]
    assert recus == en_base


def test_siem_session_fermee_sans_commit_puis_reutilisee(monkeypatch):
    def scenario(s):
        audit_chaine.ecrire_entree(s, "demo", "abandonnee")
        s.close()
        audit_chaine.ecrire_entree(s, "demo", "validee")
        s.commit()

    en_base, recus = _journal_et_siem(monkeypatch, scenario)
    assert en_base == ["validee"]
    assert recus == en_base


# --- 4. Export SIEM RFC 5424 : format, RGPD, UDP/TCP/TLS, resilience et anti-SSRF ---

def test_format_rfc5424_minimisation_rgpd_et_anti_injection():
    cfg = siem.ConfigSiem(actif=True, hote="127.0.0.1", port=514, protocole="udp", app_name="kikan", hostname="kikan-srv")
    entree = siem.EntreeSiem(
        id=42,
        ts=datetime(2026, 12, 2, 10, 30, 0, 123456),
        actor='admin"test\\]\r\nFAKE',
        action="login_fail",
        target="auth/login",
        status=401,
        ip="192.0.2.10",
        confirme_par=None,
        chaine_seq=7,
        chaine_empreinte="ab" * 32,
    )
    brut = siem.formater_rfc5424(entree, cfg).decode("utf-8")
    # Une seule ligne : aucun saut de ligne injecte
    assert "\n" not in brut and "\r" not in brut
    # PRI = 10*8 + 4 = 84 (authpriv warning pour login_fail / 401)
    assert brut.startswith("<84>1 2026-12-02T10:30:00.123456Z kikan-srv kikan ")
    assert "[kikan@32473 " in brut
    assert 'id="42"' in brut
    assert 'seq="7"' in brut
    assert f'hash="{"ab" * 32}"' in brut
    assert 'status="401"' in brut
    assert 'ip="192.0.2.10"' in brut
    # Echappement RFC 5424 des caracteres speciaux dans SD-PARAM
    assert 'actor="admin\\"test\\\\\\]  FAKE"' in brut
    # Jamais de champ `detail`
    assert "detail=" not in brut

    # Evenement normal -> severite info (<86>)
    normal = siem.EntreeSiem(id=43, ts=datetime(2026, 12, 2, 10, 31, 0), actor="admin", action="login_ok", status=200)
    assert siem.formater_rfc5424(normal, cfg).decode("utf-8").startswith("<86>1 ")


def test_siem_desactive_par_defaut():
    cfg = siem.charger_config()
    assert cfg.actif is False
    exp = siem.ExpediteurSiem(cfg)
    assert exp.enfiler(siem.EntreeSiem(id=1, ts=datetime(2026, 12, 2, 10, 0, 0), actor="a", action="b")) is False
    assert exp.etat()["actif"] is False
    assert exp.etat()["protocole"] is None


def test_siem_udp_reel(tmp_path, monkeypatch):
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv.bind(("127.0.0.1", 0))
    srv.settimeout(3.0)
    port = srv.getsockname()[1]
    recus = []

    def _ecouter():
        try:
            data, _ = srv.recvfrom(4096)
            recus.append(data.decode("utf-8"))
        finally:
            srv.close()

    t = threading.Thread(target=_ecouter, daemon=True)
    t.start()

    cfg = siem.ConfigSiem(actif=True, hote="127.0.0.1", port=port, protocole="udp", timeout_sec=2.0)
    exp = siem.ExpediteurSiem(cfg)
    try:
        _demarrer_siem_active(exp, moteur)
        _ajouter_audit_siem(moteur, 1, "udp_test")
        exp.enfiler(siem.EntreeSiem(id=99, ts=datetime(2026, 12, 2, 10, 0, 0), actor="admin", action="udp_test", status=200, chaine_seq=1))
        assert exp.vider(3.0)
        t.join(timeout=3.0)
        exp.arreter()  # les compteurs suivent l'ecriture du curseur : fin du fil avant de les lire
        assert len(recus) == 1
        assert "<86>1 " in recus[0]
        assert 'action="udp_test"' in recus[0]
        assert 'seq="1"' in recus[0]
        assert exp.etat()["envoyes"] == 1
        assert exp.etat()["echecs"] == 0
    finally:
        exp.arreter()


def test_siem_tcp_reel(tmp_path, monkeypatch):
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(2)
    srv.settimeout(3.0)
    port = srv.getsockname()[1]
    recus = []

    def _ecouter():
        try:
            conn, _ = srv.accept()
            with conn:
                conn.settimeout(3.0)
                recus.append(conn.recv(4096).decode("utf-8"))
        finally:
            srv.close()

    t = threading.Thread(target=_ecouter, daemon=True)
    t.start()

    cfg = siem.ConfigSiem(actif=True, hote="127.0.0.1", port=port, protocole="tcp", timeout_sec=2.0)
    exp = siem.ExpediteurSiem(cfg)
    try:
        _demarrer_siem_active(exp, moteur)
        _ajouter_audit_siem(moteur, 1, "tcp_test", status=201)
        exp.enfiler(siem.EntreeSiem(id=100, ts=datetime(2026, 12, 2, 10, 0, 0), actor="admin", action="tcp_test", status=201, chaine_seq=1))
        assert exp.vider(3.0)
        t.join(timeout=3.0)
        exp.arreter()  # les compteurs suivent l'ecriture du curseur : fin du fil avant de les lire
        assert len(recus) == 1
        # RFC 6587 octet counting : "<longueur> <trame>"
        longueur_str, trame = recus[0].split(" ", 1)
        assert int(longueur_str) == len(trame.encode("utf-8"))
        assert 'action="tcp_test"' in trame
        assert 'seq="1"' in trame
        assert exp.etat()["envoyes"] == 1
    finally:
        exp.arreter()


def test_siem_tls_reel(tmp_path, monkeypatch):
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    # Genere un certificat serveur auto-signe pour 127.0.0.1 (CA ephemere de test)
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sujet = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ZZ-TEST-serveur")])
    maintenant = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(sujet)
        .issuer_name(sujet)
        .public_key(cle.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(maintenant - timedelta(minutes=5))
        .not_valid_after(maintenant + timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .sign(cle, hashes.SHA256())
    )
    cert_path = tmp_path / "siem_ca.pem"
    key_path = tmp_path / "siem_key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )

    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(2)
    srv.settimeout(3.0)
    port = srv.getsockname()[1]
    recus = []

    def _ecouter():
        try:
            conn, _ = srv.accept()
            with srv_ctx.wrap_socket(conn, server_side=True) as tls_conn:
                tls_conn.settimeout(3.0)
                recus.append(tls_conn.recv(4096).decode("utf-8"))
                # Laisser la connexion ouverte pendant la fenetre d'alerte cote client.
                try:
                    tls_conn.recv(1)
                except (TimeoutError, OSError, ssl.SSLError):
                    pass
        finally:
            srv.close()

    t = threading.Thread(target=_ecouter, daemon=True)
    t.start()

    cfg = siem.ConfigSiem(
        actif=True, hote="127.0.0.1", port=port, protocole="tls", ca_bundle=str(cert_path), timeout_sec=2.0
    )
    exp = siem.ExpediteurSiem(cfg)
    try:
        _demarrer_siem_active(exp, moteur)
        _ajouter_audit_siem(moteur, 1, "tls_test")
        exp.enfiler(siem.EntreeSiem(id=101, ts=datetime(2026, 12, 2, 10, 0, 0), actor="admin", action="tls_test", status=200, chaine_seq=1))
        assert exp.vider(3.0)
        t.join(timeout=3.0)
        exp.arreter()  # les compteurs suivent l'ecriture du curseur : fin du fil avant de les lire
        assert len(recus) == 1
        longueur_str, trame = recus[0].split(" ", 1)
        assert int(longueur_str) == len(trame.encode("utf-8"))
        assert 'action="tls_test"' in trame
        assert 'seq="1"' in trame
        assert exp.etat()["envoyes"] == 1
        assert exp.etat()["echecs"] == 0
    finally:
        exp.arreter()


def test_siem_echec_non_bloquant_et_file_bornee(tmp_path, monkeypatch):
    moteur = _moteur_siem(tmp_path, "echec")
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    # 1. Recepteur TCP ferme : enfiler est instantane, echec comptabilise sans exception
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    port_ferme = srv.getsockname()[1]
    srv.close()

    cfg = siem.ConfigSiem(actif=True, hote="127.0.0.1", port=port_ferme, protocole="tcp", timeout_sec=1.0)
    exp = siem.ExpediteurSiem(cfg)
    try:
        _demarrer_siem_active(exp, moteur)
        _ajouter_audit_siem(moteur, 1, "echec")
        t0 = time.monotonic()
        assert exp.enfiler(siem.EntreeSiem(id=1, ts=datetime(2026, 12, 2, 10, 0, 0), actor="a", action="echec")) is True
        assert (time.monotonic() - t0) < 0.2
        limite = time.monotonic() + 3.0
        while exp.etat()["echecs"] < 1 and time.monotonic() < limite:
            time.sleep(0.02)
        assert exp.etat()["echecs"] >= 1
        assert exp.etat()["envoyes"] == 0
        with Session(moteur) as s:
            assert s.get(Setting, siem.CLE_CURSEUR).value == "0"
    finally:
        exp.arreter()

    # 2. Rafale au-dela de queue_max : tout reste en base et part, aucun abandon
    moteur2 = _moteur_siem(tmp_path, "rafale")
    _poser_curseur_siem(moteur2, "0")
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur2)
    for i in range(1, 31):
        _ajouter_audit_siem(moteur2, i, f"rafale_{i}")
    bloque = threading.Event()
    libere = threading.Event()
    recus = []

    def _envoi_lent(trame, _cfg):
        if not bloque.is_set():
            bloque.set()
            assert libere.wait(3.0)
        recus.append(int(trame.decode("utf-8").split('seq="')[1].split('"')[0]))

    monkeypatch.setattr(siem, "envoyer_trame", _envoi_lent)
    cfg_petit = siem.ConfigSiem(actif=True, hote="127.0.0.1", port=514, protocole="udp", queue_max=1000)
    exp2 = siem.ExpediteurSiem(cfg_petit)
    try:
        exp2.demarrer()
        assert bloque.wait(3.0)
        t0 = time.monotonic()
        assert exp2.enfiler(siem.EntreeSiem(id=30, ts=datetime(2026, 12, 2, 10, 0, 0), actor="a", action="rafale")) is True
        assert (time.monotonic() - t0) < 0.2
        assert exp2.etat()["abandonnes"] == 0
        libere.set()
        limite = time.monotonic() + 5.0
        while time.monotonic() < limite:
            with Session(moteur2) as s:
                heureux = s.get(Setting, siem.CLE_CURSEUR).value == "30"
            if heureux:
                break
            time.sleep(0.02)
        exp2.arreter()  # les compteurs suivent l'ecriture du curseur : fin du fil avant de les lire
        assert recus == list(range(1, 31))
        assert exp2.etat()["envoyes"] == 30
        assert exp2.etat()["abandonnes"] == 0
    finally:
        libere.set()
        exp2.arreter(delai_sec=2.0)


def test_siem_anti_ssrf_netguard(monkeypatch):
    entree = siem.EntreeSiem(id=1, ts=datetime(2026, 12, 2, 10, 0, 0), actor="a", action="ssrf")

    # Metadonnees cloud link-local : TOUJOURS bloque, meme avec reseau prive autorise
    for proto in ("udp", "tcp", "tls"):
        cfg_meta = siem.ConfigSiem(actif=True, hote="169.254.169.254", port=514, protocole=proto)
        trame = siem.formater_rfc5424(entree, cfg_meta)
        with pytest.raises(netguard.AdresseInterditeError):
            siem.envoyer_trame(trame, cfg_meta)

    # Bouclage bloque lorsque KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "refuser")
    for proto in ("udp", "tcp", "tls"):
        cfg_loop = siem.ConfigSiem(actif=True, hote="127.0.0.1", port=514, protocole=proto)
        trame = siem.formater_rfc5424(entree, cfg_loop)
        with pytest.raises(netguard.AdresseInterditeError):
            siem.envoyer_trame(trame, cfg_loop)
