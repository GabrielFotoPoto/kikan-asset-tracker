# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (DeepSeek).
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

"""Tests T2 du signal de vie SIEM parametrable (C14) et de la minimisation RGPD (C15)."""
from datetime import datetime, timezone
import json
import logging
import os
import time

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from sqlalchemy import event
from sqlmodel import Session, create_engine

from app import audit_chaine, siem
from app.models import AuditAncre, AuditLog, Setting

pytestmark = pytest.mark.usefixtures("origine_implicite")


def _moteur_siem(tmp_path):
    moteur = create_engine(
        f"sqlite:///{tmp_path.as_posix()}/siem-signal.db",
        connect_args={"check_same_thread": False, "timeout": 10},
    )

    @event.listens_for(moteur, "connect")
    def _sqlite_rapide(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=MEMORY")
        cur.execute("PRAGMA synchronous=OFF")
        cur.close()

    AuditLog.__table__.create(moteur)
    AuditAncre.__table__.create(moteur)
    Setting.__table__.create(moteur)
    return moteur


@pytest.fixture(autouse=True)
def _env_siem(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "autoriser")
    for nom in (
        "KIKAN_SIEM_ACTIF", "KIKAN_SIEM_HOTE", "KIKAN_SIEM_PORT", "KIKAN_SIEM_PROTOCOLE",
        "KIKAN_SIEM_CA_BUNDLE", "KIKAN_SIEM_CERT_CLIENT", "KIKAN_SIEM_CLE_CLIENT",
        "KIKAN_SIEM_MTLS_OBLIGATOIRE", "KIKAN_SIEM_NOM_SERVEUR", "KIKAN_SIEM_FENETRE_ALERTE_MS",
        "KIKAN_SIEM_TIMEOUT_SEC", "KIKAN_SIEM_ALERTE_RETARD_SEC",
    ):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setattr(siem, "_INTERVALLE_LOG_SEC", 0.0)
    siem.recharger(siem.ConfigSiem(actif=False))
    yield
    siem.recharger(siem.ConfigSiem(actif=False))


def _attendre(predicat, timeout=4.0):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if predicat():
            return True
        time.sleep(0.01)
    return False


def _ajouter_entrees_chainees(moteur, detail=None, ip=None):
    with Session(moteur) as session:
        audit_chaine.ecrire_entree(
            session, "admin", "signal_vie_1", target="audit/1", status=200, detail=detail, ip=ip,
        )
        audit_chaine.ecrire_entree(
            session, "admin", "signal_vie_2", target="audit/2", status=200, detail=detail, ip=ip,
        )
        session.add(Setting(key=siem.CLE_CURSEUR, value="0"))
        session.commit()


def test_c14_seuil_alerte_retard_defaut_et_surcharge(monkeypatch, caplog):
    assert siem.charger_config().seuil_alerte_retard_sec == 900
    monkeypatch.setenv("KIKAN_SIEM_ALERTE_RETARD_SEC", "1")
    assert siem.charger_config().seuil_alerte_retard_sec == 1
    monkeypatch.setenv("KIKAN_SIEM_ALERTE_RETARD_SEC", "0")
    assert siem.charger_config().seuil_alerte_retard_sec == 0
    monkeypatch.setenv("KIKAN_SIEM_ALERTE_RETARD_SEC", "-1")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        assert siem.charger_config().seuil_alerte_retard_sec == 0
    assert [(r.name, r.levelno) for r in caplog.records] == [("kikan.siem", logging.WARNING)]
    assert "KIKAN_SIEM_ALERTE_RETARD_SEC" in caplog.records[0].getMessage()
    assert "-1" not in caplog.records[0].getMessage()
    monkeypatch.setenv("KIKAN_SIEM_ALERTE_RETARD_SEC", "86401")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        assert siem.charger_config().seuil_alerte_retard_sec == 86400
    assert [(r.name, r.levelno) for r in caplog.records] == [("kikan.siem", logging.WARNING)]
    assert "KIKAN_SIEM_ALERTE_RETARD_SEC" in caplog.records[0].getMessage()
    assert "86401" not in caplog.records[0].getMessage()
    monkeypatch.setenv("KIKAN_SIEM_ALERTE_RETARD_SEC", "900")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        assert siem.charger_config().seuil_alerte_retard_sec == 900
    assert caplog.records == []
    secret = "ZZ-TEST-secret-colle-par-erreur-dans-la-variable"
    monkeypatch.setenv("KIKAN_SIEM_ALERTE_RETARD_SEC", secret)
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        assert siem.charger_config().seuil_alerte_retard_sec == 900
    assert "KIKAN_SIEM_ALERTE_RETARD_SEC" in caplog.text
    assert secret not in caplog.text


def test_c14_signal_de_vie_expose_et_alerte_sans_fuite(tmp_path, monkeypatch, caplog):
    moteur = _moteur_siem(tmp_path)
    _ajouter_entrees_chainees(moteur)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    monkeypatch.setattr(siem, "BACKOFF_MIN_SEC", 0.05)
    monkeypatch.setattr(siem, "BACKOFF_MAX_SEC", 0.1)
    monkeypatch.setattr(siem, "ATTENTE_SEC", 0.02)
    host = "siem.zz-test.invalid"
    cert = "/run/secrets/ZZ-TEST-client.pem"
    cle = "/run/secrets/ZZ-TEST-client.key"

    def _echec(_trame, _cfg):
        raise ConnectionError("ZZ-TEST-panne-reseau")

    monkeypatch.setattr(siem, "envoyer_trame", _echec)
    cfg = siem.ConfigSiem(
        actif=True, hote=host, port=6543, protocole="tcp", timeout_sec=0.2,
        cert_client=cert, cle_client=cle, seuil_alerte_retard_sec=1,
    )
    exp = siem.recharger(cfg)
    exp._dernier_envoi_reussi = time.time() - 5
    exp.demarrer()
    try:
        assert _attendre(lambda: exp.etat()["echecs"] >= 1 and exp.etat().get("categorie_erreur") == "reseau")
        with caplog.at_level(logging.WARNING, logger="kikan.siem"):
            with Session(moteur) as session:
                rapport = audit_chaine.verifier_chaine(session)
        assert rapport["statut"] == "ok"
        etat = rapport["siem"]
        assert etat["actif"] is True
        assert etat["dernier_envoi_reussi"] is not None and etat["dernier_envoi_reussi"].endswith("Z")
        horodatage = datetime.fromisoformat(etat["dernier_envoi_reussi"].replace("Z", "+00:00"))
        assert horodatage.tzinfo is not None
        assert (datetime.now(timezone.utc) - horodatage).total_seconds() >= 4
        assert etat["curseur"] == 0
        assert etat["retard"] == 2
        assert etat["categorie_erreur"] == "reseau"
        assert etat["seuil_retard_sec"] == 1
        assert etat["alerte_retard"] is True
        texte = json.dumps(rapport)
        for interdit in (host, "6543", cert, cle, "ZZ-TEST-panne-reseau"):
            assert interdit not in texte
        assert "retard" in caplog.text.lower()
        for interdit in (host, "6543", cert, cle, "ZZ-TEST-panne-reseau"):
            assert interdit not in caplog.text
        # En dessous du seuil : pas d'alerte.
        exp._dernier_envoi_reussi = time.time()
        assert exp.etat()["alerte_retard"] is False
        # Aucun envoi reussi depuis l'origine : alerte apres le seuil.
        exp._dernier_envoi_reussi = None
        exp._depuis = time.time() - 5
        assert exp.etat()["alerte_retard"] is True
        # Curseur a jour : plus de retard, donc pas d'alerte.
        with Session(moteur) as session:
            row = session.get(Setting, siem.CLE_CURSEUR)
            row.value = "2"
            session.add(row)
            session.commit()
        assert siem.etat()["curseur"] == 2
        assert siem.etat()["retard"] == 0
        assert siem.etat()["alerte_retard"] is False
    finally:
        exp.arreter()


def test_c15_detail_jamais_exporte_et_ip_presente_dans_la_trame(tmp_path, monkeypatch):
    moteur = _moteur_siem(tmp_path)
    secret_detail = "ZZ-TEST-DETAIL-SENSIBLE-A-NE-PAS-EXPORTER"
    with Session(moteur) as session:
        audit_chaine.ecrire_entree(
            session, "admin", "zz_test_c15", target="audit/1", status=200,
            ip="192.0.2.77", detail=secret_detail,
        )
        session.add(Setting(key=siem.CLE_CURSEUR, value="0"))
        session.commit()
    frames = []
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    monkeypatch.setattr(siem, "envoyer_trame", lambda trame, _cfg: frames.append(trame.decode("utf-8")))
    cfg = siem.ConfigSiem(actif=True, hote="127.0.0.1", port=514, protocole="udp", timeout_sec=1.0)
    exp = siem.ExpediteurSiem(cfg)
    try:
        exp.demarrer()
        assert exp.vider(3.0)
    finally:
        exp.arreter()
    trame = next(t for t in frames if 'action="zz_test_c15"' in t)
    assert 'ip="192.0.2.77"' in trame
    assert 'seq="1"' in trame
    assert secret_detail not in trame
    assert "detail=" not in trame
