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

"""Export SIEM rejouable : curseur persistant, rejeu par lots, erreurs, demarrage et un seul exportateur."""
import os
import re
import shutil
import tempfile
import threading
import time
from datetime import datetime
import logging
from pathlib import Path

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from sqlalchemy import delete, event, text
from sqlmodel import Session, create_engine, select

from app import audit_chaine, siem
from app.models import AuditAncre, AuditLog, Setting
from tests.lignes_signees import TS, ligne_signee, poser_position_zero


_DOSSIERS = []


def _moteur():
    dossier = tempfile.mkdtemp(prefix="ZZ-TEST-siem-")
    _DOSSIERS.append(dossier)
    url = f"sqlite:///{Path(dossier).as_posix()}/siem.db"
    moteur = create_engine(url, connect_args={"check_same_thread": False, "timeout": 10})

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


def _cfg(**champs):
    base = {"actif": True, "hote": "127.0.0.1", "port": 514, "protocole": "udp", "timeout_sec": 1.0, "queue_max": 10000}
    base.update(champs)
    return siem.ConfigSiem(**base)


def _ajouter(moteur, rangs, sans_rang=False):
    rangs = list(rangs)
    with Session(moteur) as s:
        if sans_rang:
            s.add_all(AuditLog(ts=TS, actor="acteur", action=f"evt_{rang}", status=200) for rang in rangs)
        else:
            s.add_all(ligne for ligne in _lignes(max(rangs)) if ligne.chaine_seq in rangs)
        s.commit()


def _lignes(nombre):
    """Rangs 1 a `nombre` d'une meme chaine signee : une ligne ajoutee plus tard retrouve sa place."""
    lignes, precedent = [], audit_chaine.GENESIS_HASH
    for rang in range(1, nombre + 1):
        lignes.append(ligne_signee(rang, precedent, actor="acteur", action=f"evt_{rang}"))
        precedent = lignes[-1].chaine_empreinte
    return lignes


def _curseur(moteur):
    with Session(moteur) as s:
        row = s.get(Setting, siem.CLE_CURSEUR)
        return None if row is None else row.value


def _point(moteur):
    with Session(moteur) as s:
        return audit_chaine.lire_point_export(s)


def _poser_curseur(moteur, valeur):
    _ecrire_setting(moteur, siem.CLE_CURSEUR, valeur)
    with Session(moteur) as s:
        s.execute(delete(Setting).where(Setting.key == siem.CLE_POINT))
        s.commit()
        if valeur == "0":
            poser_position_zero(s)


def _ecrire_setting(moteur, cle, valeur):
    with Session(moteur) as s:
        row = s.get(Setting, cle)
        if row is None:
            s.add(Setting(key=cle, value=valeur))
        else:
            row.value = valeur
            s.add(row)
        s.commit()


def _ajouter_ancre(moteur, dernier_seq_purge):
    with Session(moteur) as s:
        audit_chaine.enregistrer_ancre_purge(
            s, date_limite="2025-01-01", nb_supprimees=dernier_seq_purge, dernier_seq_purge=dernier_seq_purge,
            dernier_empreinte_purgee=_lignes(dernier_seq_purge)[-1].chaine_empreinte)
        s.commit()


def _attendre(predicat, timeout=8.0):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if predicat():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture(autouse=True)
def _reglages_rapides(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "autoriser")
    monkeypatch.setattr(siem, "ATTENTE_SEC", 0.02)
    monkeypatch.setattr(siem, "TROU_ATTENTE_SEC", 0.01)
    monkeypatch.setattr(siem, "BACKOFF_MIN_SEC", 0.01)
    monkeypatch.setattr(siem, "BACKOFF_MAX_SEC", 0.02)
    siem.recharger(siem.ConfigSiem(actif=False))
    yield
    siem.recharger(siem.ConfigSiem(actif=False))
    for dossier in _DOSSIERS[:]:
        shutil.rmtree(dossier, ignore_errors=True)
    _DOSSIERS.clear()


def _capture(monkeypatch, recus, trames=None):
    def faux_envoyer(trame, _cfg):
        texte = trame.decode("utf-8")
        if trames is not None:
            trames.append(texte)
        m = re.search(r'seq="(\d+)"', texte)
        recus.append(int(m.group(1)) if m else None)

    monkeypatch.setattr(siem, "envoyer_trame", faux_envoyer)


def test_debordement_puis_rejeu_sans_trou(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, range(1, 1501))
    recus = []
    _capture(monkeypatch, recus)
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "1500")
        exp.arreter()
        assert recus == list(range(1, 1501))
        etat = exp.etat()
        assert etat["envoyes"] == 1500
        assert etat["abandonnes"] == 0
    finally:
        exp.arreter()


def test_redemarrage_reprend_apres_le_curseur(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "2")
    _ajouter(moteur, range(1, 6))
    recus = []
    _capture(monkeypatch, recus)
    exp1 = siem.ExpediteurSiem(_cfg())
    try:
        exp1.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "5")
        exp1.arreter()
        assert recus == [3, 4, 5]
        _ajouter(moteur, range(6, 9))
        exp2 = siem.ExpediteurSiem(_cfg())
        try:
            exp2.demarrer()
            assert _attendre(lambda: _curseur(moteur) == "8")
            exp2.arreter()
        finally:
            exp2.arreter()
        assert recus == [3, 4, 5, 6, 7, 8]
    finally:
        exp1.arreter()


def test_collecteur_injoignable_sans_perte_ni_blocage(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, range(1, 4))
    panne = [True]
    recus = []

    def faux_envoyer(trame, _cfg):
        if panne[0]:
            raise OSError("collecteur injoignable")
        m = re.search(r'seq="(\d+)"', trame.decode("utf-8"))
        recus.append(int(m.group(1)))

    monkeypatch.setattr(siem, "envoyer_trame", faux_envoyer)
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _attendre(lambda: exp.etat()["echecs"] >= 1)
        assert _curseur(moteur) == "0"
        with Session(moteur) as s:
            assert len(s.exec(select(AuditLog)).all()) == 3
        t0 = time.monotonic()
        assert exp.enfiler(siem.EntreeSiem(id=0, ts=datetime(2026, 12, 2, 10, 0, 0), actor="a", action="wake")) is True
        assert (time.monotonic() - t0) < 0.2
        panne[0] = False
        assert _attendre(lambda: _curseur(moteur) == "3")
        assert recus == [1, 2, 3]
        assert exp.etat()["echecs"] >= 1
    finally:
        exp.arreter()


def test_doublons_bornes_au_lot_apres_echec_avant_commit(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, range(1, 151))
    recus = []
    echec_fait = [False]

    def faux_envoyer(trame, _cfg):
        seq = int(re.search(r'seq="(\d+)"', trame.decode("utf-8")).group(1))
        recus.append(seq)
        if seq == 150 and not echec_fait[0]:
            echec_fait[0] = True
            raise OSError("coupure apres envoi")

    monkeypatch.setattr(siem, "envoyer_trame", faux_envoyer)
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "150")
        exp.arreter()
        assert set(recus) == set(range(1, 151))
        doublons = sorted(s for s in set(recus) if recus.count(s) > 1)
        assert doublons == list(range(141, 151))
        assert len(doublons) <= siem.PERSISTANCE_TRAMES
    finally:
        exp.arreter()


def test_rang_present_dans_chaque_trame_et_lignes_sans_rang_exclues(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [1, 2])
    _ajouter(moteur, [0], sans_rang=True)
    recus, trames = [], []
    _capture(monkeypatch, recus, trames)
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "2")
        exp.arreter()
        assert recus == [1, 2]
        assert len(trames) == 2
        for rang, trame in enumerate(trames, 1):
            assert f'seq="{rang}"' in trame
            assert re.search(rf"\bseq={rang}\b", trame)
            assert "historique" not in trame
    finally:
        exp.arreter()


def test_curseur_invalide_suspend_sans_remise_a_zero(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "pas-un-entier")
    _ajouter(moteur, [1, 2])
    recus = []
    _capture(monkeypatch, recus)
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _attendre(lambda: exp.etat()["echecs"] >= 1)
        assert _curseur(moteur) == "pas-un-entier"
        assert recus == []
        assert exp._worker is not None and exp._worker.is_alive()
    finally:
        exp.arreter()


def test_echec_ecriture_curseur_rejoue_le_lot_sans_trou(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [1, 2])
    with moteur.begin() as conn:
        conn.execute(text(
            "CREATE TRIGGER refus_curseur BEFORE UPDATE ON settings "
            "BEGIN SELECT RAISE(ABORT, 'refus test'); END"
        ))
    recus = []
    _capture(monkeypatch, recus)
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _attendre(lambda: exp.etat()["echecs"] >= 1)
        assert _curseur(moteur) == "0"
        assert set(recus) == {1, 2}
        with moteur.begin() as conn:
            conn.execute(text("DROP TRIGGER refus_curseur"))
        assert _attendre(lambda: _curseur(moteur) == "2")
        exp.arreter()
        assert len(recus) <= 2 + siem.LOT_MAX
        assert set(recus) == {1, 2}
    finally:
        exp.arreter()


def test_premier_demarrage_curseur_a_la_tete_sans_rejeu_historique(monkeypatch, caplog):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _ajouter(moteur, [1, 2, 3])
    recus = []
    _capture(monkeypatch, recus)
    caplog.set_level(logging.WARNING, logger="kikan.siem")
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _curseur(moteur) == "3"
        assert "absent alors que l'export" not in caplog.text
        _ajouter(moteur, [4])
        assert exp.enfiler(siem.EntreeSiem(id=0, ts=datetime(2026, 12, 2, 10, 0, 0), actor="a", action="wake")) is True
        assert _attendre(lambda: _curseur(moteur) == "4")
        exp.arreter()
        assert recus == [4]
    finally:
        exp.arreter()


def test_curseur_supprime_apres_initialisation_alerte(monkeypatch, caplog):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _ajouter(moteur, [1, 2, 3])
    exp1 = siem.ExpediteurSiem(_cfg())
    try:
        exp1.demarrer()
        assert _attendre(lambda: _point(moteur) is not None)
        exp1.arreter()
    finally:
        exp1.arreter()
    with Session(moteur) as s:
        row = s.get(Setting, siem.CLE_CURSEUR)
        s.delete(row)
        s.commit()
    caplog.set_level(logging.WARNING, logger="kikan.siem")
    recus = []
    _capture(monkeypatch, recus)
    exp2 = siem.ExpediteurSiem(_cfg())
    try:
        exp2.demarrer()
        assert _curseur(moteur) == "3"
        assert "absent alors que l'export avait deja ete initialise" in caplog.text
        assert recus == []
        exp2.arreter()
    finally:
        exp2.arreter()


def test_debit_limite_a_queue_max_trames_par_seconde(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, range(1, 11))
    recus = []
    _capture(monkeypatch, recus)
    assert siem._trames_par_fenetre(_cfg(queue_max=20)) == 2
    exp = siem.ExpediteurSiem(_cfg(queue_max=20))
    try:
        t0 = time.monotonic()
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "10", timeout=5.0)
        ecoule = time.monotonic() - t0
        exp.arreter()
        assert recus == list(range(1, 11))
        assert ecoule >= 0.30, ecoule
    finally:
        exp.arreter()


def test_trou_temporaire_attend_le_rang_manquant(monkeypatch, caplog):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [2, 3])
    recus = []
    _capture(monkeypatch, recus)
    caplog.set_level(logging.WARNING, logger="kikan.siem")
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        time.sleep(0.1)
        assert recus == []
        assert _curseur(moteur) == "0"
        _ajouter(moteur, [1])
        assert exp.enfiler(siem.EntreeSiem(id=0, ts=datetime(2026, 12, 2, 10, 0, 0), actor="a", action="wake")) is True
        assert _attendre(lambda: _curseur(moteur) == "3")
        exp.arreter()
        assert recus == [1, 2, 3]
        assert "franchi" not in caplog.text
    finally:
        exp.arreter()


def test_trou_permanent_franchi_avec_alerte(monkeypatch, caplog):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    monkeypatch.setattr(siem, "TROU_DELAI_SEC", 0.05)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [2, 3])
    recus = []
    _capture(monkeypatch, recus)
    caplog.set_level(logging.WARNING, logger="kikan.siem")
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "3", timeout=3.0)
        exp.arreter()
        assert recus == [None, 2, 3]  # None : annonce du trou, sans rang
        assert "trou de sequence 1..1" in caplog.text
        assert "franchi avec alerte" in caplog.text
    finally:
        exp.arreter()


def test_trou_connu_par_purge_franchi_sans_attendre(monkeypatch, caplog):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [3])
    _ajouter_ancre(moteur, 2)
    recus = []
    _capture(monkeypatch, recus)
    caplog.set_level(logging.WARNING, logger="kikan.siem")
    exp = siem.ExpediteurSiem(_cfg())
    try:
        t0 = time.monotonic()
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "3", timeout=1.5)
        exp.arreter()
        assert recus == [None, 3]  # None : annonce du trou, sans rang
        assert (time.monotonic() - t0) < 1.0
        assert "connu par purge/ancrage" in caplog.text
    finally:
        exp.arreter()


def test_trou_au_milieu_du_lot_arrete_le_lot_avant_le_trou(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [1, 2, 4])
    recus = []
    _capture(monkeypatch, recus)
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "2")
        time.sleep(0.05)
        assert recus == [1, 2]
        assert _curseur(moteur) == "2"
        _ajouter(moteur, [3])
        assert exp.enfiler(siem.EntreeSiem(id=0, ts=datetime(2026, 12, 2, 10, 0, 0), actor="a", action="wake")) is True
        assert _attendre(lambda: _curseur(moteur) == "4")
        exp.arreter()
        assert recus == [1, 2, 3, 4]
    finally:
        exp.arreter()


def test_bail_expire_repris_par_un_autre(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    assert siem.VERROU_DUREE_SEC > siem.BACKOFF_MAX_SEC
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [1, 2])
    _ecrire_setting(moteur, siem.CLE_VERROU, f"{time.time() - 5:.6f}|autre-processus")
    recus = []
    _capture(monkeypatch, recus)
    exp = siem.ExpediteurSiem(_cfg())
    try:
        exp.demarrer()
        assert exp._dernier_etat_verrou == "libre"
        assert _attendre(lambda: _curseur(moteur) == "2")
        exp.arreter()
        assert recus == [1, 2]
    finally:
        exp.arreter()


def test_echec_cas_curseur_concurrent_sans_perte(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [1, 2, 3])
    exp = siem.ExpediteurSiem(_cfg())
    obtenu, _etat = exp._tenter_verrou()
    assert obtenu
    exp._possede_verrou = True
    exp._dernier_renouvellement = time.time()
    exp._curseur_pret = True
    # Un autre ecrivain a deja avance le curseur a 1 : le CAS 0 -> 2 doit echouer sans ecraser.
    _poser_curseur(moteur, "1")
    with pytest.raises(siem._ErreurCurseur):
        exp._avancer_curseur(0, 2, 2)
    assert _curseur(moteur) == "1"
    exp.arreter()
    recus = []
    _capture(monkeypatch, recus)
    exp2 = siem.ExpediteurSiem(_cfg())
    try:
        exp2.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "3")
        exp2.arreter()
        assert recus == [2, 3]
    finally:
        exp2.arreter()


def test_echec_cas_bail_concurrent_sans_perte(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, [1, 2])
    exp = siem.ExpediteurSiem(_cfg())
    obtenu, _etat = exp._tenter_verrou()
    assert obtenu
    exp._possede_verrou = True
    exp._dernier_renouvellement = time.time()
    exp._curseur_pret = True
    # Le bail change de proprietaire concurremment : le CAS du bail doit echouer et annuler le curseur.
    _ecrire_setting(moteur, siem.CLE_VERROU, f"{time.time() + 30:.6f}|autre-processus")
    with pytest.raises(siem._VerrouPerdu):
        exp._avancer_curseur(0, 1, 1)
    assert _curseur(moteur) == "0"
    _ecrire_setting(moteur, siem.CLE_VERROU, f"{time.time() - 1:.6f}|autre-processus")
    exp._possede_verrou = False
    recus = []
    _capture(monkeypatch, recus)
    exp2 = siem.ExpediteurSiem(_cfg())
    try:
        exp2.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "2")
        exp2.arreter()
        assert recus == [1, 2]
    finally:
        exp2.arreter()


def test_deux_exportateurs_un_seul_envoie_chaque_rang(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, "0")
    _ajouter(moteur, range(1, 301))
    recus = []
    verrou = threading.Lock()

    def faux_envoyer(trame, _cfg):
        seq = int(re.search(r'seq="(\d+)"', trame.decode("utf-8")).group(1))
        time.sleep(0.001)
        with verrou:
            recus.append(seq)

    monkeypatch.setattr(siem, "envoyer_trame", faux_envoyer)
    exp1 = siem.ExpediteurSiem(_cfg())
    exp2 = siem.ExpediteurSiem(_cfg())
    try:
        exp1.demarrer()
        assert exp1._dernier_etat_verrou == "absent"
        t0 = time.monotonic()
        exp2.demarrer()
        assert (time.monotonic() - t0) < 0.5
        assert exp2._dernier_etat_verrou == "deja_pris"
        assert exp2._possede_verrou is False
        assert _attendre(lambda: _curseur(moteur) == "300")
        exp1.arreter()
        exp2.arreter()
        assert sorted(recus) == list(range(1, 301))
        assert len(recus) == 300
    finally:
        exp1.arreter()
        exp2.arreter()
