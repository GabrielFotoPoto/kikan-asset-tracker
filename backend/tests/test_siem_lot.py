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

"""Tests T2 de l'export SIEM : une connexion TLS par lot et signal de vie cote SIEM."""
from dataclasses import replace
from datetime import datetime
import logging
import os
import re
import socket
import ssl
import struct
import threading
import time

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from sqlmodel import Session

from app import audit_chaine, siem
from app.models import AuditLog
from tests.lignes_signees import ligne_signee
from tests.test_siem_mtls import _curseur, _generer_pki, _moteur_siem, _poser_curseur, _poser_env

_ACTEUR = "demo.agent@exemple.test"
_IP = "192.0.2.7"
_CIBLE = "DEMO-ACTIF-1"


@pytest.fixture(autouse=True)
def _env_propre(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "autoriser")
    for nom in [n for n in os.environ if n.startswith("KIKAN_SIEM_")]:
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setattr(siem, "ATTENTE_SEC", 0.02)
    monkeypatch.setattr(siem, "BACKOFF_MIN_SEC", 0.5)
    monkeypatch.setattr(siem, "BACKOFF_MAX_SEC", 0.5)
    monkeypatch.setattr(siem, "_INTERVALLE_LOG_SEC", 0.0)
    siem.recharger(siem.ConfigSiem(actif=False))
    yield
    siem.recharger(siem.ConfigSiem(actif=False))


def _attendre(predicat, timeout=6.0):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if predicat():
            return True
        time.sleep(0.01)
    return False


def _trames(tampon):
    """Decoupe le flux RFC 5425 (comptage d'octets) en trames completes."""
    reste, trames = bytes(tampon), []
    while b" " in reste:
        longueur, suite = reste.split(b" ", 1)
        if len(suite) < int(longueur):
            break
        trames.append(suite[: int(longueur)].decode("utf-8"))
        reste = suite[int(longueur):]
    return trames


def _rangs(trames):
    return [int(re.search(r' seq="(\d+)"', t).group(1)) for t in trames]


class _ServeurJournal:
    """Collecteur TLS qui garde tout le flux de chaque connexion.

    couper_apres : RST sur la premiere connexion des N trames recues ; quota : RST sur toute connexion
    qui depasse N trames ; arret_lecture : ne lit rien, puis garde ouvert ("muet") ou coupe ("tardif").
    """

    def __init__(self, certfile, keyfile, *, client_ca=None, tls13=False, couper_apres=None, quota=None,
                 arret_lecture=None, fermeture="unwrap", attendre_trames=None):
        self.flux = []
        self.couper_apres = couper_apres
        self.quota = quota
        self.arret_lecture = arret_lecture
        self.fermeture = fermeture
        self.attendre_trames = attendre_trames
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        if tls13:
            self.ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        self.ctx.load_cert_chain(certfile=certfile, keyfile=keyfile)
        if client_ca:
            self.ctx.verify_mode = ssl.CERT_REQUIRED
            self.ctx.load_verify_locations(cafile=client_ca)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(32)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.acceptees = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._boucle, daemon=True)
        self._thread.start()

    def _boucle(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self.acceptees += 1
            threading.Thread(target=self._traiter, args=(conn, self.acceptees), daemon=True).start()

    def _traiter(self, conn, rang_connexion):
        try:
            conn.settimeout(5.0)
            with self.ctx.wrap_socket(conn, server_side=True) as tls:
                tampon = bytearray()
                self.flux.append(tampon)
                if self.arret_lecture:
                    self._stop.wait(5.0 if self.arret_lecture == "muet" else 0.5)
                    self._couper(tls)
                    return
                while True:
                    donnees = tls.recv(4096)
                    if not donnees:
                        if self.fermeture == "garder":
                            self._stop.wait(5.0)
                        elif self.fermeture == "unwrap" or (
                            self.fermeture == "eof_premiere" and rang_connexion > 1
                        ):
                            tls.settimeout(2.0)
                            tls.unwrap()
                        return
                    tampon += donnees
                    recues = len(_trames(tampon))
                    premiere_coupee = self.couper_apres and rang_connexion == 1 and recues >= self.couper_apres
                    if premiere_coupee or (self.quota and recues > self.quota):
                        self._couper(tls)
                        return
                    if self.attendre_trames and recues >= self.attendre_trames:
                        if self.fermeture == "spontanee_fenetre":
                            tls.settimeout(2.0)
                            tls.unwrap()
                            return
                        if self.fermeture == "spontanee_unwrap":
                            self._stop.wait(0.15)
                            tls.settimeout(2.0)
                            tls.unwrap()
                            return
        except (OSError, ssl.SSLError):
            pass
        finally:
            conn.close()

    @staticmethod
    def _couper(tls):
        tls.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))

    def trames(self):
        return [t for tampon in list(self.flux) for t in _trames(tampon)]

    def arreter(self):
        self._stop.set()
        self.sock.close()
        self._thread.join(timeout=2.0)


@pytest.fixture
def pki(tmp_path):
    return _generer_pki(tmp_path)


@pytest.fixture
def moteur(tmp_path, monkeypatch):
    moteur = _moteur_siem(tmp_path, "lot")
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_curseur(moteur, 0)
    return moteur


def _ajouter_lot(moteur, nombre):
    with Session(moteur) as s:
        precedent = audit_chaine.GENESIS_HASH
        for seq in range(1, nombre + 1):
            ligne = ligne_signee(seq, precedent, ts=datetime(2026, 12, 22, 10, 0, 0), actor=_ACTEUR, action=f"demo_{seq}",
                                 target=_CIBLE, ip=_IP)
            precedent = ligne.chaine_empreinte
            s.add(ligne)
        s.commit()


@pytest.fixture
def lancer(monkeypatch):
    """Demarre un expediteur TLS vers un collecteur ; tout est arrete a la fin du test."""
    ouverts = []

    def _lancer(pki, serveur, *, fenetre=300, surcharges=None, par_lot=True, **env):
        srv = _ServeurJournal(pki[serveur][0], pki[serveur][1], **env)
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
                   fenetre=fenetre)
        monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", "true" if par_lot else "false")
        cfg = replace(siem.charger_config(), **(surcharges or {}))
        exp = siem.ExpediteurSiem(cfg)
        ouverts.append((exp, srv))
        exp.demarrer()
        return exp, srv

    yield _lancer
    for exp, srv in ouverts:
        exp.arreter()
        srv.arreter()


# Critere 1
def test_lot_une_seule_connexion_tls_et_ordre_garde(pki, moteur, lancer):
    _ajouter_lot(moteur, 25)
    exp, srv = lancer(pki, "serveur")
    assert _attendre(lambda: _curseur(moteur) == "25")
    assert _attendre(lambda: len(srv.trames()) == 25)
    assert srv.acceptees == 1
    assert _rangs(srv.trames()) == list(range(1, 26))
    assert _attendre(lambda: exp.etat()["envoyes"] == 25)  # compteur note apres le curseur
    assert exp.etat()["envoyes"] == 25 and exp.etat()["echecs"] == 0


def test_une_connexion_par_lot_lu_en_base(pki, moteur, lancer):
    _ajouter_lot(moteur, siem.LOT_MAX + 50)
    _exp, srv = lancer(pki, "serveur")
    assert _attendre(lambda: _curseur(moteur) == str(siem.LOT_MAX + 50))
    assert _attendre(lambda: len(srv.trames()) == siem.LOT_MAX + 50)
    assert srv.acceptees == 2
    assert _rangs(srv.trames()) == list(range(1, siem.LOT_MAX + 51))


# Critere 2
@pytest.mark.parametrize("coupure", [1, 5, 15])
def test_coupure_en_cours_de_lot_rien_marque_envoye_puis_reprise_sans_perte(pki, moteur, lancer, coupure):
    _ajouter_lot(moteur, 30)
    exp, srv = lancer(pki, "serveur", couper_apres=coupure)
    assert _attendre(lambda: exp.etat()["echecs"] >= 1)
    etat = exp.etat()
    assert _curseur(moteur) == "0"
    assert etat["envoyes"] == 0 and etat["dernier_envoi_reussi"] is None
    assert _attendre(lambda: _curseur(moteur) == "30")
    # Tout repart du debut : aucune perte, doublons des trames deja recues avant la coupure.
    reprise = lambda: _rangs([trame for flux in list(srv.flux)[1:] for trame in _trames(flux)])
    assert _attendre(lambda: len(reprise()) == 30)
    assert reprise() == list(range(1, 31))


def test_collecteur_qui_coupe_toujours_avant_la_fin_ne_bloque_pas_l_export(pki, moteur, lancer):
    _ajouter_lot(moteur, 30)
    exp, srv = lancer(pki, "serveur", quota=8)
    assert _attendre(lambda: _curseur(moteur) == "30", 10.0)
    assert _attendre(lambda: exp.etat()["envoyes"] == 30)  # compteur note apres le curseur
    assert exp.etat()["envoyes"] == 30
    assert _attendre(lambda: set(_rangs(srv.trames())) == set(range(1, 31)))


@pytest.mark.parametrize("arret_lecture", ["muet", "tardif"])
def test_lot_non_lu_par_le_collecteur_jamais_marque_envoye(pki, moteur, lancer, arret_lecture):
    """Le silence pendant la fenetre d'alerte ne suffit pas : le collecteur doit avoir lu jusqu'au bout."""
    _ajouter_lot(moteur, 10)
    exp, _srv = lancer(pki, "serveur", fenetre=50, arret_lecture=arret_lecture)
    assert _attendre(lambda: exp.etat()["echecs"] >= 1)
    assert _curseur(moteur) == "0"
    assert _attendre(lambda: exp.etat()["envoyes"] == 0)  # compteur note apres le curseur
    assert exp.etat()["envoyes"] == 0
    attendue = "fermeture_non_confirmee" if arret_lecture == "muet" else "fermeture_prematuree"
    assert _attendre(lambda: exp.etat()["categorie_erreur"] == attendue)


def test_lot_reduit_regrandit_apres_des_succes_sans_attendre_une_file_vide(moteur, monkeypatch):
    monkeypatch.setattr(siem, "BACKOFF_MIN_SEC", 0.01)
    monkeypatch.setattr(siem, "BACKOFF_MAX_SEC", 0.01)
    _ajouter_lot(moteur, 600)
    reussis = []

    def _envoyer(trames, _cfg):
        lot = list(trames)
        if len(reussis) == 0 and len(lot) > 1:
            raise OSError("coupure repetee")
        reussis.append(len(lot))

    monkeypatch.setattr(siem, "envoyer_lot_tls", _envoyer)
    exp = siem.ExpediteurSiem(siem.ConfigSiem(
        actif=True, hote="127.0.0.1", port=6514, protocole="tls", tls_par_lot=True,
        contexte_tls=ssl.create_default_context(),
    ))
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "600", 20.0)
        assert reussis[0] == 1
        assert max(reussis) >= 32
        assert len(reussis) < 120
    finally:
        exp.arreter()


def test_quota_permanent_espace_les_essais_d_agrandissement(moteur, monkeypatch):
    monkeypatch.setattr(siem, "BACKOFF_MIN_SEC", 0.01)
    monkeypatch.setattr(siem, "BACKOFF_MAX_SEC", 0.01)
    _ajouter_lot(moteur, 1200)
    echecs = []

    def _envoyer(trames, _cfg):
        lot = list(trames)
        if len(lot) > 8:
            echecs.append(len(lot))
            raise OSError("quota de messages par connexion")

    monkeypatch.setattr(siem, "envoyer_lot_tls", _envoyer)
    exp = siem.ExpediteurSiem(siem.ConfigSiem(
        actif=True, hote="127.0.0.1", port=6514, protocole="tls", tls_par_lot=True,
        contexte_tls=ssl.create_default_context(),
    ))
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "1200", 40.0)
        assert len(echecs) <= 12, echecs
    finally:
        exp.arreter()


def test_espacement_des_essais_borne_et_oublie_a_pleine_taille(monkeypatch):
    coupe = [False]

    def _envoyer(trames, _cfg):
        list(trames)
        if coupe[0]:
            raise OSError("coupure")

    monkeypatch.setattr(siem, "envoyer_lot_tls", _envoyer)
    monkeypatch.setattr(siem.ExpediteurSiem, "_preparer_envoi", lambda _self: None)
    exp = siem.ExpediteurSiem(siem.ConfigSiem(
        actif=True, hote="127.0.0.1", protocole="tls", tls_par_lot=True,
        contexte_tls=ssl.create_default_context(),
    ))
    entrees = [siem.EntreeSiem(id=1, ts=datetime(2026, 12, 22), actor="demo", action="demo", chaine_seq=1)] * 2

    def _lot(echec):
        coupe[0] = echec
        if echec:
            with pytest.raises(OSError):
                exp._envoyer_lot_en_une_connexion(entrees)
        else:
            exp._envoyer_lot_en_une_connexion(entrees)

    # Retour a pleine taille, puis une coupure sans rapport : le seuil ne doit pas avoir double.
    exp._taille_lot = siem.LOT_MAX // 2
    for _ in range(siem.SUCCES_AVANT_AGRANDIR + 1):
        _lot(False)
    assert exp._taille_lot == siem.LOT_MAX
    _lot(True)
    assert exp._succes_requis == siem.SUCCES_AVANT_AGRANDIR
    # Quota durable : chaque essai rate espace le suivant, jusqu'a un plafond.
    for _ in range(12):
        for _ in range(exp._succes_requis):
            _lot(False)
        _lot(True)
    assert exp._succes_requis == siem.SUCCES_REQUIS_MAX


def test_signal_de_vie_en_echec_ne_retarde_pas_les_evenements(moteur, monkeypatch):
    monkeypatch.setattr(siem, "BACKOFF_MIN_SEC", 30.0)
    monkeypatch.setattr(siem, "BACKOFF_MAX_SEC", 60.0)
    recus = []

    def _envoyer(trame, _cfg):
        if b" signal-vie " in trame:
            raise OSError("collecteur en redemarrage")
        recus.append(trame.decode("utf-8"))

    monkeypatch.setattr(siem, "envoyer_trame", _envoyer)
    exp = siem.ExpediteurSiem(siem.ConfigSiem(
        actif=True, hote="127.0.0.1", port=514, protocole="udp", signal_vie_sec=1,
    ))
    try:
        exp.demarrer()
        assert _attendre(lambda: exp.etat()["echecs"] >= 1)
        _ajouter_lot(moteur, 1)
        assert _attendre(lambda: _curseur(moteur) == "1", 3.0)
        assert _rangs(recus) == [1]
    finally:
        exp.arreter()


def test_arret_en_cours_de_lot_ne_marque_rien(pki, moteur, lancer):
    _ajouter_lot(moteur, 30)
    exp, srv = lancer(pki, "serveur", surcharges={"queue_max": 10})
    assert _attendre(lambda: len(srv.trames()) >= 3)
    exp.arreter()
    assert _curseur(moteur) == "0"
    assert _attendre(lambda: exp.etat()["envoyes"] == 0)  # compteur note apres le curseur
    assert exp.etat()["envoyes"] == 0


# Critere 3
_TRAME_SIGNAL = re.compile(
    r'<86>1 \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z \S+ kikan \d+ signal-vie '
    r'\[kikan@32473 intervalle="(\d+)" curseur="(\d+)"\] signal de vie'
)


def test_signal_de_vie_a_l_intervalle_sans_donnee_personnelle(pki, moteur, lancer):
    _ajouter_lot(moteur, 3)
    exp, srv = lancer(pki, "serveur", fenetre=20, surcharges={"signal_vie_sec": 1})
    assert _attendre(lambda: _curseur(moteur) == "3")
    assert _attendre(lambda: exp.etat()["dernier_envoi_reussi"] is not None)  # note apres l'ecriture du curseur
    dernier_envoi = exp.etat()["dernier_envoi_reussi"]
    t0 = time.monotonic()
    assert _attendre(lambda: len(srv.trames()) >= 5)
    assert time.monotonic() - t0 >= 1.5
    signaux = srv.trames()[3:]
    for trame in signaux:
        trouve = _TRAME_SIGNAL.fullmatch(trame)
        assert trouve, trame
        assert trouve.groups() == ("1", "3")
        for interdit in (_ACTEUR, _IP, _CIBLE, "demo_", "actor", "ip=", "target"):
            assert interdit not in trame
    etat = exp.etat()
    # Un signal de vie n'est pas un evenement : il ne doit pas masquer un retard d'export.
    assert etat["envoyes"] == 3 and etat["dernier_envoi_reussi"] == dernier_envoi
    assert _curseur(moteur) == "3"


@pytest.mark.parametrize("intervalle", [0, 60])
def test_signal_de_vie_absent_avant_l_intervalle_ou_desactive(pki, moteur, lancer, intervalle):
    _exp, srv = lancer(pki, "serveur", surcharges={"signal_vie_sec": intervalle})
    time.sleep(1.2)
    assert srv.acceptees == 0


@pytest.mark.parametrize("protocole", ["udp", "tcp"])
def test_signal_de_vie_udp_et_tcp(moteur, monkeypatch, protocole):
    recus = []
    monkeypatch.setattr(siem, "envoyer_trame", lambda trame, _cfg: recus.append(trame.decode("utf-8")))
    exp = siem.ExpediteurSiem(siem.ConfigSiem(
        actif=True, hote="127.0.0.1", port=514, protocole=protocole, signal_vie_sec=1,
    ))
    try:
        exp.demarrer()
        assert _attendre(lambda: len(recus) >= 1)
        assert _TRAME_SIGNAL.fullmatch(recus[0]).groups() == ("1", "0")
    finally:
        exp.arreter()


@pytest.mark.parametrize(
    ("brut", "attendu"), [("", 300), ("0", 0), ("60", 60), ("-1", 0), ("999999", 86400), ("abc", 300)],
)
def test_signal_de_vie_intervalle_configurable(monkeypatch, brut, attendu):
    monkeypatch.setenv("KIKAN_SIEM_SIGNAL_VIE_SEC", brut)
    assert siem.charger_config().signal_vie_sec == attendu


# Critere 4
@pytest.mark.parametrize(
    ("serveur", "categorie"),
    [
        ("serveur_autre_ca", "ac_inconnue"),
        ("serveur_mauvais_san", "nom_serveur_invalide"),
        ("serveur_expire", "certificat_serveur_expire"),
    ],
)
@pytest.mark.parametrize("evenements", [3, 0], ids=["lot", "signal_de_vie"])
def test_certificat_serveur_invalide_refuse_sans_rien_envoyer(
    pki, moteur, lancer, caplog, serveur, categorie, evenements,
):
    _ajouter_lot(moteur, evenements)
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        exp, srv = lancer(pki, serveur, surcharges={"signal_vie_sec": 1})
        assert _attendre(lambda: exp.etat()["echecs"] >= 1)
    assert exp.etat()["categorie_erreur"] == categorie
    assert _attendre(lambda: exp.etat()["envoyes"] == 0)  # compteur note apres le curseur
    assert exp.etat()["envoyes"] == 0
    assert _curseur(moteur) == "0"
    assert srv.trames() == []
    assert _ACTEUR not in caplog.text and _IP not in caplog.text


def test_certificat_client_refuse_tls13_classe_meme_sur_un_lot(pki, moteur, monkeypatch, lancer):
    _ajouter_lot(moteur, 50)
    pki_refus = dict(pki, client=pki["client_autre_ca"])
    exp, srv = lancer(pki_refus, "serveur", client_ca=pki["ca"], tls13=True)
    assert _attendre(lambda: exp.etat()["echecs"] >= 1)
    assert exp.etat()["categorie_erreur"] == "certificat_refuse"
    assert _curseur(moteur) == "0"
    assert srv.trames() == []


# Reprise T2 : correction des 5 points

def test_reglage_tls_par_lot_eteint_par_defaut_et_parse_env(monkeypatch):
    assert siem.ConfigSiem().tls_par_lot is False
    assert siem.charger_config().tls_par_lot is False
    for brut, attendu in (("true", True), ("1", True), ("oui", True), ("yes", True),
                          ("false", False), ("0", False), ("non", False), ("", False)):
        monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", brut)
        assert siem.charger_config().tls_par_lot is attendu


def test_eof_tls_brutal_pendant_fermeture_echoue_et_renvoie_le_lot(pki, moteur, monkeypatch):
    _ajouter_lot(moteur, 10)
    srv = _ServeurJournal(pki["serveur"][0], pki["serveur"][1], fermeture="eof_premiere")
    _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], fenetre=50)
    monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", "true")
    exp = siem.ExpediteurSiem(siem.charger_config())
    try:
        exp.demarrer()
        assert _attendre(lambda: exp.etat()["echecs"] >= 1)
        assert exp.etat()["categorie_erreur"] == "fermeture_prematuree"
        assert _curseur(moteur) == "0"
        assert _attendre(lambda: exp.etat()["envoyes"] == 0)  # compteur note apres le curseur
        assert exp.etat()["envoyes"] == 0
        assert _attendre(lambda: _curseur(moteur) == "10")
        reprise = _rangs([trame for flux in list(srv.flux)[1:] for trame in _trames(flux)])
        assert reprise == list(range(1, 11))
    finally:
        exp.arreter()
        srv.arreter()


def test_defaut_tls_historique_avec_collecteur_qui_ne_ferme_jamais(pki, moteur, monkeypatch):
    _ajouter_lot(moteur, 5)
    srv = _ServeurJournal(pki["serveur"][0], pki["serveur"][1], fermeture="garder")
    _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
               fenetre=50, timeout=1)
    cfg = siem.charger_config()
    assert cfg.tls_par_lot is False
    exp = siem.ExpediteurSiem(cfg)
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "5")
        assert _attendre(lambda: exp.etat()["envoyes"] == 5)  # compteur note apres le curseur
        assert exp.etat()["envoyes"] == 5 and exp.etat()["echecs"] == 0
        assert _rangs(srv.trames()) == [1, 2, 3, 4, 5]
    finally:
        exp.arreter()
        srv.arreter()


def test_tls_par_lot_avec_collecteur_qui_ne_ferme_jamais_echoue_sans_boucle_serree(pki, moteur, monkeypatch):
    _ajouter_lot(moteur, 3)
    srv = _ServeurJournal(pki["serveur"][0], pki["serveur"][1], fermeture="garder")
    _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
               fenetre=30, timeout=1)
    monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", "true")
    cfg = siem.charger_config()
    assert cfg.tls_par_lot is True
    exp = siem.ExpediteurSiem(cfg)
    try:
        exp.demarrer()
        assert _attendre(lambda: exp.etat()["echecs"] >= 1, 5.0)
        etat1 = exp.etat()
        assert etat1["categorie_erreur"] == "fermeture_non_confirmee"
        assert etat1["envoyes"] == 0 and _curseur(moteur) == "0"
        echecs_apres_premier = etat1["echecs"]
        time.sleep(0.3)
        # Pas de boucle serree : attente BACKOFF_MIN_SEC (0.5 s en fixture, 30 s en prod) avant l'essai suivant.
        assert exp.etat()["echecs"] - echecs_apres_premier <= 1
    finally:
        exp.arreter()
        srv.arreter()


def test_arret_demande_pendant_fermeture_tls_n_enregistre_pas_le_curseur(moteur, monkeypatch):
    _ajouter_lot(moteur, 5)
    exp = siem.ExpediteurSiem(siem.ConfigSiem(
        actif=True, hote="127.0.0.1", port=6514, protocole="tls", tls_par_lot=True,
        contexte_tls=ssl.create_default_context(),
    ))
    appels_curseur = []
    monkeypatch.setattr(exp, "_avancer_curseur", lambda *a: appels_curseur.append(a))
    monkeypatch.setattr(exp, "_renouveler_verrou", lambda: True)

    def _envoyer_avec_arret(trames, _cfg):
        list(trames)
        exp._arret.set()

    monkeypatch.setattr(siem, "envoyer_lot_tls", _envoyer_avec_arret)
    entrees = [
        siem.EntreeSiem(id=i, ts=datetime(2026, 12, 22), actor=_ACTEUR, action=f"demo_{i}", chaine_seq=i)
        for i in range(1, 6)
    ]
    with pytest.raises(siem._Interrompu):
        exp._envoyer_lot(0, entrees)
    assert appels_curseur == []
    assert _curseur(moteur) == "0"
    assert exp.etat()["dernier_envoi_reussi"] is None


def test_succes_non_note_si_validation_curseur_echoue(moteur, monkeypatch):
    _ajouter_lot(moteur, 3)
    exp = siem.ExpediteurSiem(siem.ConfigSiem(
        actif=True, hote="127.0.0.1", port=6514, protocole="tls", tls_par_lot=True,
        contexte_tls=ssl.create_default_context(),
    ))
    monkeypatch.setattr(exp, "_renouveler_verrou", lambda: True)
    monkeypatch.setattr(siem, "envoyer_lot_tls", lambda trames, _cfg: list(trames))

    def _verrou_perdu(*_args):
        raise siem._VerrouPerdu()

    monkeypatch.setattr(exp, "_avancer_curseur", _verrou_perdu)
    entrees = [
        siem.EntreeSiem(id=i, ts=datetime(2026, 12, 22), actor=_ACTEUR, action=f"demo_{i}", chaine_seq=i)
        for i in range(1, 4)
    ]
    with pytest.raises(siem._VerrouPerdu):
        exp._envoyer_lot(0, entrees)
    assert exp.etat()["dernier_envoi_reussi"] is None


def test_echec_connexion_apres_lot_entame_ne_reduit_pas_taille_lot(monkeypatch):
    exp = siem.ExpediteurSiem(siem.ConfigSiem(
        actif=True, hote="127.0.0.1", port=6514, protocole="tls", tls_par_lot=True,
        contexte_tls=ssl.create_default_context(),
    ))
    monkeypatch.setattr(exp, "_preparer_envoi", lambda: None)
    entrees = [
        siem.EntreeSiem(id=i, ts=datetime(2026, 12, 22), actor=_ACTEUR, action=f"demo_{i}", chaine_seq=i)
        for i in range(1, 51)
    ]
    # Lot 1 entame puis coupe -> taille passe de 100 a 25.
    monkeypatch.setattr(siem, "envoyer_lot_tls", lambda trames, _cfg: (list(trames), (_ for _ in ()).throw(OSError("coupure"))))
    with pytest.raises(OSError):
        exp._envoyer_lot_en_une_connexion(entrees)
    assert exp._lot_entame is True
    assert exp._taille_lot == 25

    # Lot 2 : echec DNS/TLS AVANT toute iteration du generateur -> la taille ne doit pas etre reduite.
    monkeypatch.setattr(siem, "envoyer_lot_tls", lambda _trames, _cfg: (_ for _ in ()).throw(OSError("dns ou tls refuse")))
    with pytest.raises(OSError):
        exp._envoyer_lot_en_une_connexion(entrees[:25])
    assert exp._lot_entame is False
    assert exp._taille_lot == 25


def test_fermeture_spontanee_collecteur_pendant_unwrap_et_fenetre(pki, moteur, monkeypatch):
    # Cas 1 : close_notify spontane recu dans la fenetre d'alerte avant unwrap() -> echec, curseur inchange.
    _ajouter_lot(moteur, 4)
    srv1 = _ServeurJournal(pki["serveur"][0], pki["serveur"][1], fermeture="spontanee_fenetre", attendre_trames=4)
    _poser_env(monkeypatch, srv1.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], fenetre=300)
    monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", "true")
    exp1 = siem.ExpediteurSiem(siem.charger_config())
    try:
        exp1.demarrer()
        assert _attendre(lambda: exp1.etat()["echecs"] >= 1)
        assert exp1.etat()["categorie_erreur"] == "fermeture_prematuree"
        assert _curseur(moteur) == "0"
    finally:
        exp1.arreter()
        srv1.arreter()

    # Cas 2 : close_notify spontane arrive pendant unwrap() (apres la fenetre) -> unwrap() reussit
    # (limite TLS documentee : ne distingue pas un close_notify spontane d'une reponse).
    srv2 = _ServeurJournal(pki["serveur"][0], pki["serveur"][1], fermeture="spontanee_unwrap", attendre_trames=4)
    _poser_env(monkeypatch, srv2.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
               fenetre=20, timeout=2)
    monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", "true")
    exp2 = siem.ExpediteurSiem(siem.charger_config())
    try:
        exp2.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "4")
        assert _attendre(lambda: exp2.etat()["envoyes"] == 4)  # compteur note apres le curseur
        assert exp2.etat()["envoyes"] == 4 and exp2.etat()["echecs"] == 0
    finally:
        exp2.arreter()
        srv2.arreter()


def test_compose_expose_tls_par_lot_eteint_par_defaut():
    from pathlib import Path
    racine = Path(__file__).resolve().parents[2]
    compose_path = racine / "docker-compose.yml"
    if not compose_path.is_file():
        pytest.skip("docker-compose.yml hors du conteneur backend")
    compose = compose_path.read_text(encoding="utf-8")
    assert "KIKAN_SIEM_TLS_PAR_LOT: ${KIKAN_SIEM_TLS_PAR_LOT:-false}" in compose
    env_exemple = (racine / ".env.example").read_text(encoding="utf-8")
    assert "KIKAN_SIEM_TLS_PAR_LOT=false" in env_exemple


def test_mtls_nominal_avec_tls_par_lot_active(pki, moteur, monkeypatch):
    _ajouter_lot(moteur, 8)
    srv = _ServeurJournal(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"], tls13=True)
    _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
               mtls=True, fenetre=50)
    monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", "true")
    cfg = siem.charger_config()
    assert cfg.mtls_obligatoire is True and cfg.tls_par_lot is True
    exp = siem.ExpediteurSiem(cfg)
    try:
        exp.demarrer()
        assert _attendre(lambda: _curseur(moteur) == "8")
        assert _attendre(lambda: exp.etat()["envoyes"] == 8)  # compteur note apres le curseur
        assert exp.etat()["envoyes"] == 8 and exp.etat()["echecs"] == 0
        assert srv.acceptees == 1 and _rangs(srv.trames()) == list(range(1, 9))
    finally:
        exp.arreter()
        srv.arreter()


def test_signal_vie_tls_historique_avec_collecteur_qui_ne_ferme_jamais(pki, moteur, monkeypatch):
    srv = _ServeurJournal(pki["serveur"][0], pki["serveur"][1], fermeture="garder")
    _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
               fenetre=20, timeout=1)
    monkeypatch.setenv("KIKAN_SIEM_SIGNAL_VIE_SEC", "1")
    cfg = siem.charger_config()
    assert cfg.tls_par_lot is False
    exp = siem.ExpediteurSiem(cfg)
    try:
        exp.demarrer()
        assert _attendre(lambda: len(srv.trames()) >= 1)
        assert _TRAME_SIGNAL.fullmatch(srv.trames()[0])
        assert exp.etat()["echecs"] == 0
    finally:
        exp.arreter()
        srv.arreter()
