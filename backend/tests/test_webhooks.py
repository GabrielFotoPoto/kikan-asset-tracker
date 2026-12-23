# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Mistral AI).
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

"""Tests du socle d'envoi des evenements sortants (webhooks, lot P15a, issue #161).

Recepteur d'essai local sur 127.0.0.1 uniquement (aucun acces Internet) :
- vecteur de signature du cadrage (section 4.4), octet pour octet ;
- charge utile exactement egale aux cinq champs, moins de 1 Kio, reference controlee ;
- configuration refusee (secret, liste blanche, http en production, identifiants) sans fuite ;
- anti-SSRF netguard : link-local, nom vers adresse reservee, redirection non suivie,
  epinglage DNS (une seule resolution) ;
- delai global par tentative (reponse lente distilee, en-tetes distilles coupes, DNS plus lent
  que timeout_sec, delai restant reparti entre les adresses d'un nom muet), lecture bornee
  (reponse enorme, en-tetes enormes coupes au plafond de 16 Kio) ;
- tentatives de reprise plafonnees (meme id, autre horodatage et signature), 429 Retry-After,
  plafond de tentatives, plafond de 5 minutes a horloge simulee ;
- file pleine : abandon sans blocage ni exception, un message par minute ;
- aucune trace du secret, de l'URL ni du chemin dans les journaux, etat() et audit ;
- entrees d'audit plafonnees a une par minute et par action.
"""
import itertools
import json
import logging
import os
import socket
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
import ipaddress

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app import netguard, webhooks


SECRET_ESSAI = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
# Cle d'essai publiee dans le cadrage (jamais utilisee en vrai) : elle ne doit JAMAIS fuiter.
SECRET_BIDON = "bidon-jamais-utilise-en-vrai-cle-de-test-0123456789"
CORPS_VECTEUR = (
    b'{"version":1,"id":"3f2b8c1e-5a47-4d0e-9b1a-7c6d2e8f4a10",'
    b'"type":"remise.signee","reference":"1234","survenu_le":"2026-12-04T09:15:30Z"}'
)
SIGNATURE_VECTEUR = "v1=997418a21dc28f93837a1b2ef23d283dc962242f9d34e67a0cdaea83e04f4725"


class RecepteurEssai:
    """Recepteur HTTP d'essai sur 127.0.0.1 : enregistre chaque requete puis repond.

    `reponses` est consommee une a une, la derniere se repete. Cles acceptees par spec :
    statut, corps, entetes [(nom, valeur)], mode ("goutte", "attente", "fermer"), delai.
    """

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.requetes = []
        self.reponses = [{"statut": 200, "corps": b"ok"}]
        self.srv_ctx = None  # contexte TLS serveur facultatif (tests HTTPS)
        self._stop = threading.Event()
        self._fil = threading.Thread(target=self._boucle, daemon=True)
        self._fil.start()

    def _boucle(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            if self.srv_ctx is not None:
                try:
                    conn = self.srv_ctx.wrap_socket(conn, server_side=True)
                except (OSError, ssl.SSLError):
                    try:
                        conn.close()
                    except OSError:
                        pass
                    continue
            threading.Thread(target=self._servir, args=(conn,), daemon=True).start()

    def _servir(self, conn):
        try:
            requete = self._lire_requete(conn)
            if requete is None:
                return
            self.requetes.append(requete)
            spec = self.reponses.pop(0) if len(self.reponses) > 1 else self.reponses[0]
            mode = spec.get("mode")
            if mode == "fermer":
                return
            if mode == "attente":
                time.sleep(spec.get("delai", 3.0))
            if mode == "goutte":
                tete = f"HTTP/1.1 {spec.get('statut', 200)} OK\r\nContent-Length: 1000000\r\n\r\n"
                conn.sendall(tete.encode("ascii"))
                while not self._stop.is_set():
                    conn.sendall(b"x")  # la fermeture du client arrete la boucle via OSError
                    time.sleep(0.05)
                return
            if mode == "goutte_tete":
                # distille la ligne de statut et les en-tetes octet par octet : sans reevaluation
                # de l'echeance a chaque lecture, getresponse() depasserait le delai global
                tete = f"HTTP/1.1 {spec.get('statut', 200)} OK\r\nContent-Length: 2\r\n\r\n"
                for octet in tete.encode("ascii"):
                    if self._stop.is_set():
                        return
                    try:
                        conn.sendall(bytes([octet]))  # la fermeture du client arrete la boucle
                    except OSError:
                        return
                    time.sleep(spec.get("delai", 0.2))
                conn.sendall(b"ok")
                return
            if mode == "grosse_tete":
                # en-tetes totalant bien plus que le plafond de lecture de la reponse entiere
                tete = "HTTP/1.1 200 OK\r\nX-Piege: " + "a" * 20000 + "\r\n\r\n"
                conn.sendall(tete.encode("ascii"))
                return
            if mode == "grosse_tete_200":
                # statut 200 deja recu, en-tetes sous le plafond de 16 Kio, puis un corps dont la
                # lecture le fait franchir : la livraison a reussi, elle ne doit pas devenir un echec
                tete = "HTTP/1.1 200 OK\r\nX-Piege: " + "a" * 15500 + "\r\nContent-Length: 8192\r\n\r\n"
                conn.sendall(tete.encode("ascii"))
                conn.sendall(b"b" * 8192)
                return
            entetes = [(k, v) for k, v in spec.get("entetes", [])]
            corps = spec.get("corps", b"")
            if corps and not any(k.lower() == "content-length" for k, _ in entetes):
                entetes.append(("Content-Length", str(len(corps))))
            lignes = [f"HTTP/1.1 {spec.get('statut', 200)} X"]
            lignes += [f"{k}: {v}" for k, v in entetes]
            brute = ("\r\n".join(lignes) + "\r\n\r\n").encode("ascii") + corps
            conn.sendall(brute)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    @staticmethod
    def _lire_requete(conn):
        conn.settimeout(5.0)
        donnees = b""
        while b"\r\n\r\n" not in donnees:
            morceau = conn.recv(4096)
            if not morceau:
                return None
            donnees += morceau
        tete, reste = donnees.split(b"\r\n\r\n", 1)
        lignes = tete.decode("iso-8859-1").split("\r\n")
        method, chemin, _ = lignes[0].split(" ", 2)
        entetes = {}
        for ligne in lignes[1:]:
            if ":" in ligne:
                nom, valeur = ligne.split(":", 1)
                entetes[nom.strip().lower()] = valeur.strip()
        longueur = int(entetes.get("content-length", "0"))
        corps = reste
        while len(corps) < longueur:
            morceau = conn.recv(4096)
            if not morceau:
                break
            corps += morceau
        return {"method": method, "chemin": chemin, "entetes": entetes, "corps": corps}

    def arreter(self):
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass


class HorlogeFausse:
    """Horloge monotone simulee : dormir() avance le temps au lieu d'attendre."""

    def __init__(self):
        self.t = 1000.0
        self.dormis = []

    def maintenant(self):
        return self.t

    def dormir(self, secondes):
        self.dormis.append(secondes)
        self.t += secondes


@pytest.fixture(autouse=True)
def _env_propre(monkeypatch):
    for cle in (
        "KIKAN_WEBHOOK_ACTIF", "KIKAN_WEBHOOK_URL", "KIKAN_WEBHOOK_SECRET",
        "KIKAN_WEBHOOK_HOTES_AUTORISES", "KIKAN_WEBHOOK_EVENEMENTS", "KIKAN_WEBHOOK_CA_BUNDLE",
        "KIKAN_WEBHOOK_TIMEOUT_SEC", "KIKAN_WEBHOOK_QUEUE_MAX", "KIKAN_WEBHOOK_TENTATIVES",
        "KIKAN_WEBHOOK_ALLOW_HTTP", "KIKAN_ENV",
    ):
        monkeypatch.delenv(cle, raising=False)
    monkeypatch.setenv("KIKAN_ENV", "development")
    # sans base : une vraie ecriture d'audit attendrait la resolution de l'hote "db" (jusqu'a 5 s)
    # et cette attente entrerait dans les durees mesurees et les delais de vider()
    _enregistrer_audit(monkeypatch)
    webhooks.recharger(webhooks.ConfigWebhook())


def _evenement(**surcharge):
    champs = dict(
        id="3f2b8c1e-5a47-4d0e-9b1a-7c6d2e8f4a10",
        type="remise.signee",
        reference="1234",
        survenu_le=datetime(2026, 12, 4, 9, 15, 30, tzinfo=timezone.utc),
    )
    champs.update(surcharge)
    return webhooks.EvenementWebhook(**champs)


def _config(**surcharge):
    champs = dict(
        actif=True, refus="", hote="127.0.0.1", port=1, chemin="/webhook/essai-951",
        https=False, secret=SECRET_ESSAI, evenements=frozenset(webhooks.TYPES_EVENEMENTS),
        ca_bundle="", timeout_sec=5.0, queue_max=500, tentatives=4,
    )
    champs.update(surcharge)
    return webhooks.ConfigWebhook(**champs)


def _sans_attente(monkeypatch, horloge=None):
    """Retire les delais de reprise (et fixe la variation a +/-0 %) pour des tests rapides."""
    h = horloge or HorlogeFausse()
    monkeypatch.setattr(webhooks, "_maintenant", h.maintenant)
    monkeypatch.setattr(webhooks, "_dormir", h.dormir)
    monkeypatch.setattr(webhooks, "_variation", lambda: 1.0)
    return h


def _sans_dormir(monkeypatch):
    """Retire les delais de reprise mais garde l'horloge reelle (delai global par tentative)."""
    dormis = []
    monkeypatch.setattr(webhooks, "_dormir", lambda s: dormis.append(s))
    monkeypatch.setattr(webhooks, "_variation", lambda: 1.0)
    return dormis


def _enregistrer_audit(monkeypatch):
    entrees = []

    def _factice(actor, action, target=None, status=None, ip=None, detail=None, confirme_par=None):
        entrees.append({"actor": actor, "action": action, "target": target, "detail": detail})

    monkeypatch.setattr(webhooks, "audit", _factice)
    return entrees


def _activer_env(monkeypatch, url, secret=SECRET_ESSAI, hotes="127.0.0.1", **autres):
    monkeypatch.setenv("KIKAN_WEBHOOK_ACTIF", "true")
    monkeypatch.setenv("KIKAN_WEBHOOK_URL", url)
    monkeypatch.setenv("KIKAN_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("KIKAN_WEBHOOK_HOTES_AUTORISES", hotes)
    for cle, valeur in autres.items():
        monkeypatch.setenv(cle, valeur)


# --------------------------------------------------------------------------- signature et charge


def test_vecteur_signature_cadrage():
    assert len(CORPS_VECTEUR) == 135
    assert webhooks.signer(SECRET_ESSAI, 1796375735, CORPS_VECTEUR) == SIGNATURE_VECTEUR
    # un octet change : la signature change
    assert webhooks.signer(SECRET_ESSAI, 1796375735, CORPS_VECTEUR + b" ") != SIGNATURE_VECTEUR
    assert webhooks.signer("0" * 64, 1796375735, CORPS_VECTEUR) != SIGNATURE_VECTEUR


def test_serialiser_cinq_champs_exacts():
    corps = webhooks.serialiser(_evenement())
    assert corps == CORPS_VECTEUR
    assert len(corps) < 1024
    # un fuseau horaire autre qu'UTC est converti (meme instant, meme corps)
    assert webhooks.serialiser(_evenement(
        survenu_le=datetime(2026, 12, 4, 11, 15, 30, tzinfo=timezone(timedelta(hours=2)))
    )) == CORPS_VECTEUR
    charge = json.loads(corps)
    assert charge == {
        "version": 1,
        "id": "3f2b8c1e-5a47-4d0e-9b1a-7c6d2e8f4a10",
        "type": "remise.signee",
        "reference": "1234",
        "survenu_le": "2026-12-04T09:15:30Z",
    }


def test_survenu_le_sans_fuseau_rejete(monkeypatch):
    # un horodatage naive (sans fuseau) serait signe en pretendant "Z" : refuse a la serialization...
    with pytest.raises(ValueError):
        webhooks.serialiser(_evenement(survenu_le=datetime(2026, 12, 4, 9, 15, 30)))
    rec = RecepteurEssai()
    try:
        dormis = _sans_dormir(monkeypatch)
        audits = _enregistrer_audit(monkeypatch)
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
        exp.demarrer()
        try:
            # ... et depuis le complement P15b refuse AU DEPOT dans enfiler : jamais mis en file,
            # jamais envoye, jamais compte en echec (ce n'est pas une panne du destinataire).
            assert exp.enfiler(_evenement(survenu_le=datetime(2026, 12, 4, 9, 15, 30))) is False
            assert exp.vider(5.0)
            assert rec.requetes == []  # jamais envoye, jamais signe en faux UTC
            assert dormis == []  # aucun evenement en file : aucune nouvelle tentative
            etat = exp.etat()
            assert etat["refuses"] == 1
            assert etat["echecs_definitifs"] == 0
            assert etat["derniere_erreur"] == ""
            echecs = [e for e in audits if e["action"] == "webhook_echec_definitif"]
            assert echecs == []
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_reference_hors_expression_refusee():
    rec = RecepteurEssai()
    exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
    exp.demarrer()
    try:
        for mauvaise in ("", "a b", "1234;rm", "x" * 65, "a@b", "a/b"):
            assert exp.enfiler(_evenement(reference=mauvaise)) is False
        assert exp.vider(2.0)
        assert rec.requetes == []
        assert exp.etat()["refuses"] == 6
        assert exp.etat()["envoyes"] == 0
    finally:
        exp.arreter()
        rec.arreter()


# --------------------------------------------------------------------------- configuration


def test_desactive_par_defaut():
    assert webhooks.charger_config().actif is False
    exp = webhooks.ExpediteurWebhook(webhooks.charger_config())
    exp.demarrer()
    try:
        assert exp.enfiler(_evenement()) is False
        etat = exp.etat()
        assert etat["actif"] is False
        assert etat["etat"] == "desactive"
    finally:
        exp.arreter()


def test_secret_absent_ou_trop_court(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        _activer_env(monkeypatch, "https://n8n.exemple.test/webhook/abc")
        monkeypatch.setenv("KIKAN_WEBHOOK_SECRET", "")
        cfg = webhooks.charger_config()
        assert cfg.actif is False
        assert cfg.refus == "secret_absent"
        monkeypatch.setenv("KIKAN_WEBHOOK_SECRET", "bidon!" + "x" * 25)  # 31 caracteres : trop court
        cfg = webhooks.charger_config()
        assert cfg.actif is False
        assert cfg.refus == "secret_trop_court"
    texte = caplog.text
    assert SECRET_ESSAI not in texte
    assert "bidon!" not in texte
    assert "n8n.exemple.test" not in texte


def test_config_refusee_sans_fuite(monkeypatch, caplog):
    secret31 = "bidon!" + "x" * 25  # 31 caracteres : trop court
    cas = [
        ({"secret": ""}, "secret_absent"),
        ({"secret": secret31}, "secret_trop_court"),
        ({"hotes": "autre.test"}, "hote_hors_liste_blanche"),
        ({"hotes": ""}, "liste_blanche_vide"),
    ]
    for surcharge, refus_attendu in cas:
        with caplog.at_level(logging.WARNING):
            params = {"secret": SECRET_ESSAI, "hotes": "n8n.exemple.test"}
            params.update(surcharge)
            _activer_env(monkeypatch, "https://n8n.exemple.test/webhook/abc", **params)
            cfg = webhooks.charger_config()
        assert cfg.actif is False, refus_attendu
        assert cfg.refus == refus_attendu, refus_attendu
        texte = caplog.text
        assert SECRET_ESSAI not in texte
        assert secret31 not in texte
        assert "n8n.exemple.test" not in texte
        assert "/webhook/abc" not in texte


def test_repr_config_sans_secret_ni_chemin(monkeypatch):
    # le chemin (secret possible) et le secret ne doivent jamais apparaitre dans un repr,
    # celui de la config directe comme celui expose par ExpediteurWebhook.config
    cfg = _config(chemin="/piege-951/abc", secret=SECRET_BIDON)
    texte = repr(cfg)
    assert SECRET_BIDON not in texte
    assert "piege-951" not in texte
    assert "/piege-951/abc" not in texte
    exp = webhooks.ExpediteurWebhook(cfg)
    assert repr(exp.config) == texte
    assert SECRET_BIDON not in repr(exp)
    # la config chargee depuis l'environnement est protegee de la meme facon
    _activer_env(monkeypatch, "https://n8n.exemple.test/webhook/951-abc", secret=SECRET_BIDON,
                 hotes="n8n.exemple.test")
    texte = repr(webhooks.charger_config())
    assert SECRET_BIDON not in texte
    assert "951-abc" not in texte
    assert "n8n.exemple.test" in texte  # le nom d'hote seul reste visible (prevu)


def test_url_http_refusee_partout_sans_reglage(monkeypatch):
    # http n'est accepte nulle part (meme hors production) sans KIKAN_WEBHOOK_ALLOW_HTTP=1 :
    # un reglage explicite reste necessaire pour descendre la garde TLS
    _activer_env(monkeypatch, "http://127.0.0.1:1234/essai")
    cfg = webhooks.charger_config()
    assert cfg.actif is False
    assert cfg.refus == "http_refuse"
    monkeypatch.setenv("KIKAN_WEBHOOK_ALLOW_HTTP", "1")
    cfg = webhooks.charger_config()
    assert cfg.actif is True
    assert cfg.https is False
    assert cfg.port == 1234
    # une autre valeur que "1" ne descend pas la garde
    monkeypatch.setenv("KIKAN_WEBHOOK_ALLOW_HTTP", "oui")
    cfg = webhooks.charger_config()
    assert cfg.actif is False
    assert cfg.refus == "http_refuse"


def test_url_identifiants_ou_parametres_refusee(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        for url in (
            "https://utilisateur:motdepasse@n8n.exemple.test/hook",
            "https://n8n.exemple.test/hook?a=1",
            "https://n8n.exemple.test/hook#fragment",
            "ftp://n8n.exemple.test/hook",
            "https://n8n.exemple.test:pas-un-port/hook",
            "https://n8n.exemple.test:0/hook",
            "https://n8n.exemple.test/hook avec espace",
            "https://n8n.exemple.test/hook-caf\u00e9",  # e accentue : non ASCII, refuse
        ):
            _activer_env(monkeypatch, url)
            cfg = webhooks.charger_config()
            assert cfg.actif is False, url
            assert cfg.refus == "url_invalide", url
    texte = caplog.text
    assert "utilisateur:motdepasse" not in texte
    assert SECRET_ESSAI not in texte
    # un chemin encode en pourcent reste de l'ASCII sur : accepte
    _activer_env(monkeypatch, "https://n8n.exemple.test/hook-%c3%a9", hotes="n8n.exemple.test")
    assert webhooks.charger_config().actif is True


def test_liste_blanche_avec_port(monkeypatch):
    _activer_env(monkeypatch, "https://n8n.exemple.test:8443/hook", hotes="n8n.exemple.test:8443")
    cfg = webhooks.charger_config()
    assert cfg.actif is True
    assert cfg.port == 8443
    _activer_env(monkeypatch, "https://n8n.exemple.test:8443/hook", hotes="n8n.exemple.test")
    assert webhooks.charger_config().actif is True  # le nom d'hote seul reste accepte
    _activer_env(monkeypatch, "https://n8n.exemple.test/hook", hotes="n8n.exemple.test:8443")
    assert webhooks.charger_config().actif is False  # qualification de port trop stricte


def test_entiers_bornes(monkeypatch):
    _activer_env(
        monkeypatch, "https://n8n.exemple.test/hook",
        KIKAN_WEBHOOK_TIMEOUT_SEC="99", KIKAN_WEBHOOK_QUEUE_MAX="1", KIKAN_WEBHOOK_TENTATIVES="9",
    )
    cfg = webhooks.charger_config()
    assert cfg.timeout_sec == 15.0
    assert cfg.queue_max == 10
    assert cfg.tentatives == 6


def test_filtrage_evenements(monkeypatch, caplog):
    rec = RecepteurEssai()
    try:
        with caplog.at_level(logging.WARNING):
            _activer_env(monkeypatch, f"http://127.0.0.1:{rec.port}/hook", hotes="127.0.0.1",
                         KIKAN_WEBHOOK_EVENEMENTS="remise.signee,factice.inconnu",
                         KIKAN_WEBHOOK_ALLOW_HTTP="1")
            cfg = webhooks.charger_config()
        assert cfg.actif is True
        assert cfg.evenements == frozenset({"remise.signee"})
        assert "factice.inconnu" in caplog.text
        exp = webhooks.ExpediteurWebhook(cfg)
        exp.demarrer()
        try:
            # test.ping passe meme si le filtre ne le liste pas (reserve a l'action manuelle de P16a)
            assert exp.enfiler(_evenement(type="test.ping", reference="test")) is True
            assert exp.vider(3.0)
            # remise.signee est dans le filtre
            assert exp.enfiler(_evenement(type="remise.signee")) is True
            assert exp.vider(3.0)
            # un type valide mais filtre est refuse avec un compteur
            assert exp.enfiler(_evenement(type="depart.cloture")) is False
            assert exp.etat()["refuses"] == 1
            assert len(rec.requetes) == 2
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_module_recharger_etat():
    exp = webhooks.recharger(webhooks.ConfigWebhook())
    assert webhooks.etat()["actif"] is False
    assert webhooks.enfiler(_evenement()) is False


# --------------------------------------------------------------------------- envoi


def test_succes_200():
    rec = RecepteurEssai()
    try:
        cfg = _config(port=rec.port)
        exp = webhooks.ExpediteurWebhook(cfg)
        exp.demarrer()
        try:
            evt = _evenement()
            assert exp.enfiler(evt) is True
            assert exp.vider(5.0)
            assert len(rec.requetes) == 1
            req = rec.requetes[0]
            assert req["method"] == "POST"
            assert req["chemin"] == "/webhook/essai-951"
            ent = req["entetes"]
            assert ent["content-type"] == "application/json"
            assert ent["user-agent"] == "Kikan-Webhook/1"
            assert ent["x-kikan-event"] == "remise.signee"
            assert ent["x-kikan-delivery"] == evt.id
            ts = int(ent["x-kikan-timestamp"])
            assert abs(ts - int(time.time())) <= 300
            assert ent["x-kikan-signature"] == webhooks.signer(SECRET_ESSAI, ts, req["corps"])
            assert json.loads(req["corps"]) == {
                "version": 1, "id": evt.id, "type": "remise.signee",
                "reference": "1234", "survenu_le": "2026-12-04T09:15:30Z",
            }
            etat = exp.etat()
            assert etat["envoyes"] == 1
            assert etat["etat"] == "normal"
            assert etat["file"] == 0
            assert etat["file_max"] == cfg.queue_max
            assert etat["hote"] == "127.0.0.1"
            assert etat["dernier_succes"] is not None
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_https_ca_bundle_succes(tmp_path):
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sujet = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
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
    cert_path = tmp_path / "webhook_ca.pem"
    key_path = tmp_path / "webhook_key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    rec = RecepteurEssai()
    rec.srv_ctx = srv_ctx
    try:
        cfg = _config(port=rec.port, https=True, ca_bundle=str(cert_path))
        exp = webhooks.ExpediteurWebhook(cfg)
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(8.0)
            assert len(rec.requetes) == 1
            assert exp.etat()["envoyes"] == 1
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_https_certificat_non_verifie_echec(tmp_path):
    # sans ca_bundle, le certificat auto-signe est refuse : echec definitif immediat, motif dedie,
    # aucune reprise (une verification TLS qui echoue ne se repare pas en reessayant quatre fois)
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sujet = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    maintenant = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(sujet)
        .issuer_name(sujet)
        .public_key(cle.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(maintenant - timedelta(minutes=5))
        .not_valid_after(maintenant + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .sign(cle, hashes.SHA256())
    )
    cert_path = tmp_path / "webhook_ca2.pem"
    key_path = tmp_path / "webhook_key2.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    rec = RecepteurEssai()
    rec.srv_ctx = srv_ctx
    try:
        cfg = _config(port=rec.port, https=True, ca_bundle="", tentatives=4)
        exp = webhooks.ExpediteurWebhook(cfg)
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(8.0)
            etat = exp.etat()
            assert etat["envoyes"] == 0
            assert etat["echecs_definitifs"] == 1
            # l'echange TLS echoue avant meme la requete : jamais retentee, une seule tentative
            assert etat["derniere_erreur"] == "certificat_refuse"
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_503_puis_200_meme_id_autre_signature(monkeypatch):
    rec = RecepteurEssai()
    rec.reponses = [{"statut": 503}, {"statut": 200}]
    try:
        horloge = _sans_attente(monkeypatch)
        compteur = itertools.count(1796375735)
        monkeypatch.setattr(webhooks, "_horodatage_unix", lambda: next(compteur))
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(5.0)
            assert len(rec.requetes) == 2
            premiere, seconde = rec.requetes
            assert premiere["entetes"]["x-kikan-delivery"] == seconde["entetes"]["x-kikan-delivery"]
            ts1 = premiere["entetes"]["x-kikan-timestamp"]
            ts2 = seconde["entetes"]["x-kikan-timestamp"]
            assert ts1 != ts2  # horodatage recalcule a chaque tentative
            assert premiere["entetes"]["x-kikan-signature"] != seconde["entetes"]["x-kikan-signature"]
            assert premiere["corps"] == seconde["corps"]  # le corps, lui, ne change pas (id constant)
            assert horloge.dormis == [5.0]  # delai de reprise 5 s, variation fixee a +/-0 %
            etat = exp.etat()
            assert etat["envoyes"] == 1
            assert etat["echecs_definitifs"] == 0
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_400_et_404_definitifs_sans_reprise(monkeypatch):
    for statut in (400, 404):
        rec = RecepteurEssai()
        rec.reponses = [{"statut": statut}]
        try:
            dormis = _sans_dormir(monkeypatch)
            exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
            exp.demarrer()
            try:
                assert exp.enfiler(_evenement()) is True
                assert exp.vider(5.0)
                assert len(rec.requetes) == 1
                assert dormis == []  # aucune nouvelle tentative
                etat = exp.etat()
                assert etat["echecs_definitifs"] == 1
                assert etat["derniere_erreur"] == "http_4xx"
            finally:
                exp.arreter()
        finally:
            rec.arreter()


def test_429_retry_after_pris_en_compte_plafonne(monkeypatch):
    rec = RecepteurEssai()
    rec.reponses = [
        {"statut": 429, "entetes": [("Retry-After", "120")]},
        {"statut": 200},
    ]
    try:
        dormis = _sans_dormir(monkeypatch)
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(5.0)
            assert len(rec.requetes) == 2
            assert dormis == [60.0]  # Retry-After 120 s plafonne a 60 s
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_plafond_de_tentatives(monkeypatch):
    rec = RecepteurEssai()
    rec.reponses = [{"statut": 503}]
    try:
        horloge = _sans_attente(monkeypatch)
        audits = _enregistrer_audit(monkeypatch)
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port, tentatives=3))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(5.0)
            assert len(rec.requetes) == 3
            assert horloge.dormis == [5.0, 30.0]
            etat = exp.etat()
            assert etat["echecs_definitifs"] == 1
            assert etat["derniere_erreur"] == "http_503"
            echecs = [e for e in audits if e["action"] == "webhook_echec_definitif"]
            assert len(echecs) == 1
            assert echecs[0]["actor"] == "systeme"
            assert echecs[0]["target"].startswith("evt:")
            assert "tentatives=3" in echecs[0]["detail"]
            assert "motif=http_503" in echecs[0]["detail"]
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_plafond_de_5_minutes_horloge_simulee(monkeypatch):
    rec = RecepteurEssai()
    rec.reponses = [{"statut": 503}]
    try:
        horloge = _sans_attente(monkeypatch)
        audits = _enregistrer_audit(monkeypatch)
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port, tentatives=6))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(5.0)
            # tentatives a t=0, 5, 35, 155, 275 ; la 6e finirait a t=395 > 300 : coupee
            assert len(rec.requetes) == 5
            assert horloge.dormis == [5.0, 30.0, 120.0, 120.0]
            etat = exp.etat()
            assert etat["echecs_definitifs"] == 1
            assert etat["derniere_erreur"] == "timeout"
            echecs = [e for e in audits if e["action"] == "webhook_echec_definitif"]
            assert len(echecs) == 1
            assert "motif=timeout" in echecs[0]["detail"]
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_redirection_non_suivie():
    piege = RecepteurEssai()
    rec = RecepteurEssai()
    rec.reponses = [{"statut": 301, "entetes": [("Location", f"http://127.0.0.1:{piege.port}/piege")]}]
    try:
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port, tentatives=4))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(5.0)
            assert len(rec.requetes) == 1
            assert piege.requetes == []  # la redirection n'est jamais suivie
            etat = exp.etat()
            assert etat["echecs_definitifs"] == 1
            assert etat["derniere_erreur"] == "redirection"
        finally:
            exp.arreter()
    finally:
        rec.arreter()
        piege.arreter()


def test_link_local_toujours_refuse(monkeypatch):
    appels = []

    def _jamais(cibles, timeout=None, **kwargs):
        appels.append(1)
        raise AssertionError("aucune connexion ne doit etre ouverte vers une adresse refusee")

    monkeypatch.setattr(netguard, "connecter_epingle", _jamais)
    audits = _enregistrer_audit(monkeypatch)
    cfg = _config(hote="169.254.169.254", port=443, chemin="/latest", https=True)
    exp = webhooks.ExpediteurWebhook(cfg)
    exp.demarrer()
    try:
        assert exp.etat()["etat"] == "configuration_refusee"
        assert exp.enfiler(_evenement()) is False
        refuses = [e for e in audits if e["action"] == "webhook_config_refusee"]
        assert len(refuses) == 1
        assert "motif=" in refuses[0]["detail"]
    finally:
        exp.arreter()
    # chemin d'envoi : meme sans l'avertissement du demarrage, netguard refuse avant toute connexion
    exp2 = webhooks.ExpediteurWebhook(cfg)
    try:
        assert exp2.enfiler(_evenement()) is True
        assert exp2.vider(5.0)
        etat = exp2.etat()
        assert etat["echecs_definitifs"] == 1
        assert etat["derniere_erreur"] == "refus_reseau"
        assert appels == []
    finally:
        exp2.arreter()


def test_nom_pointant_vers_adresse_reservee(monkeypatch):
    appels = []

    def _jamais(cibles, timeout=None, **kwargs):
        appels.append(1)
        raise AssertionError("aucune connexion ne doit etre ouverte vers une adresse refusee")

    monkeypatch.setattr(netguard, "connecter_epingle", _jamais)
    vrai_getaddrinfo = socket.getaddrinfo

    def _faux_getaddrinfo(hote, *args, **kwargs):
        if hote == "rebinder.exemple.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("169.254.169.254", 443))]
        return vrai_getaddrinfo(hote, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", _faux_getaddrinfo)
    exp = webhooks.ExpediteurWebhook(_config(hote="rebinder.exemple.test", port=443, chemin="/x", https=True))
    try:
        assert exp.enfiler(_evenement()) is True
        assert exp.vider(5.0)
        etat = exp.etat()
        assert etat["echecs_definitifs"] == 1
        assert etat["derniere_erreur"] == "refus_reseau"
        assert appels == []
    finally:
        exp.arreter()


def test_rebinding_une_seule_resolution(monkeypatch):
    appels = []
    vrai_resoudre = netguard.resoudre_cible

    def _comptee(hote, port, **kwargs):
        appels.append((hote, port))
        return vrai_resoudre(hote, port, **kwargs)

    monkeypatch.setattr(netguard, "resoudre_cible", _comptee)
    rec = RecepteurEssai()
    try:
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(5.0)
            assert len(appels) == 1  # une seule resolution : l'adresse est epinglee pour la connexion
            assert len(rec.requetes) == 1
            assert exp.etat()["envoyes"] == 1
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_dns_plus_lent_que_timeout_sec(monkeypatch):
    # la resolution DNS n'est pas interrompable : au retour, l'echeance est deja depassee et
    # aucune connexion ne doit etre ouverte avec un delai negatif (ValueError non interceptee)
    connexions = []
    vrai_resoudre = netguard.resoudre_cible

    def _resolution_lente(hote, port, **kwargs):
        time.sleep(1.5)  # plus lent que timeout_sec=1 s
        return vrai_resoudre(hote, port, **kwargs)

    def _connecteur_espion(cibles, timeout=None, echeance=None):
        try:
            delai = echeance() if echeance is not None else timeout
        except socket.timeout:
            connexions.append("aucune connexion : echeance depassee pendant la resolution")
            raise
        raise AssertionError(f"aucune connexion ne doit etre ouverte apres l'echeance (delai={delai!r})")

    monkeypatch.setattr(netguard, "resoudre_cible", _resolution_lente)
    monkeypatch.setattr(netguard, "connecter_epingle", _connecteur_espion)
    audits = _enregistrer_audit(monkeypatch)
    dormis = _sans_dormir(monkeypatch)
    exp = webhooks.ExpediteurWebhook(_config(timeout_sec=1.0, tentatives=2))
    exp.demarrer()
    try:
        assert exp.enfiler(_evenement()) is True
        assert exp.vider(15.0)
        assert connexions == ["aucune connexion : echeance depassee pendant la resolution"] * 2
        assert dormis == [5.0]  # timeout : reprise normale, pas un incident du filet
        etat = exp.etat()
        assert etat["echecs_definitifs"] == 1
        assert etat["derniere_erreur"] == "timeout"
        echecs = [e for e in audits if e["action"] == "webhook_echec_definitif"]
        assert len(echecs) == 1
        assert "motif=timeout" in echecs[0]["detail"]
    finally:
        exp.arreter()


def test_connecter_epingle_echeance_repartie_par_adresse(monkeypatch):
    # un nom a N adresses muettes doit rester dans l'echeance globale : chaque adresse tentee
    # recoit le temps restant, pas le timeout initial (sinon N x timeout_sec de connexion)
    horloge = {"t": 0.0}
    delais_recus = []

    class _SockFaux:
        def __init__(self, family, socktype, proto):
            self._timeout = None

        def settimeout(self, valeur):
            self._timeout = valeur
            delais_recus.append(valeur)

        def connect(self, sockaddr):
            consomme = min(1.0, self._timeout)  # adresse muette : absorbe au plus 1 s
            horloge["t"] += consomme
            if self._timeout < 1.0:
                raise socket.timeout("adresse muette")
            raise OSError("adresse muette")

        def close(self):
            pass

    def _echeance():
        restant = 2.5 - horloge["t"]
        if restant <= 0:
            raise socket.timeout("echeance globale depassee")
        return restant

    cibles = [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, (f"10.0.0.{i}", 9999))
        for i in range(5)
    ]
    monkeypatch.setattr(socket, "socket", _SockFaux)
    with pytest.raises(socket.timeout):
        netguard.connecter_epingle(cibles, echeance=_echeance)
    # budget de 2,5 s : tentees a 2,5 s puis 1,5 s puis 0,5 s, jamais 5 x 2,5 s
    assert delais_recus == [2.5, 1.5, 0.5]
    assert horloge["t"] == 2.5
    # sans echeance (autres appelants : glpi, mailer, siem), le timeout s'applique a chaque adresse
    horloge["t"] = 0.0
    delais_recus.clear()
    with pytest.raises(OSError):
        netguard.connecter_epingle(cibles, timeout=0.5)
    assert delais_recus == [0.5, 0.5, 0.5, 0.5, 0.5]


def test_envoi_transmet_l_echeance_a_connecter_epingle(monkeypatch):
    vu = {}
    vrai_connecter = netguard.connecter_epingle

    def _espion(cibles, timeout=None, **kwargs):
        vu["echeance"] = kwargs.get("echeance")
        return vrai_connecter(cibles, timeout=timeout, **kwargs)

    monkeypatch.setattr(netguard, "connecter_epingle", _espion)
    rec = RecepteurEssai()
    try:
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(5.0)
            assert callable(vu["echeance"])  # le delai restant est fourni, pas le timeout initial
            assert exp.etat()["envoyes"] == 1
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_reponse_lente_coupee_au_delai_global(monkeypatch):
    rec = RecepteurEssai()
    rec.reponses = [{"mode": "goutte"}]
    try:
        dormis = _sans_dormir(monkeypatch)
        debut = time.monotonic()
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port, timeout_sec=1.0, tentatives=2))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(10.0)
            duree = time.monotonic() - debut
            assert len(rec.requetes) == 2
            assert dormis == [5.0]  # reprise immediate, chaque tentative est coupee par l'echeance globale
            assert duree < 6.0  # 2 tentatives x 1 s de delai global, pas 2 x 25 s de lecture distillee
            etat = exp.etat()
            assert etat["echecs_definitifs"] == 1
            assert etat["derniere_erreur"] == "timeout"
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_entetes_distilles_coupees_echeance_globale(monkeypatch):
    # un recepteur qui distille la ligne de statut et les en-tetes (un octet toutes les 0,2 s,
    # chaque octet plus rapide que le timeout) doit etre coupe par l'echeance globale, en-tetes compris
    rec = RecepteurEssai()
    rec.reponses = [{"mode": "goutte_tete", "delai": 0.2}]
    try:
        dormis = _sans_dormir(monkeypatch)
        debut = time.monotonic()
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port, timeout_sec=1.0, tentatives=2))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(15.0)
            duree = time.monotonic() - debut
            assert len(rec.requetes) == 2  # chaque tentative est coupee par l'echeance globale
            assert dormis == [5.0]
            assert duree < 6.0  # 2 x 1 s d'echeance, pas 2 x 7 s de lecture des en-tetes
            etat = exp.etat()
            assert etat["echecs_definitifs"] == 1
            assert etat["derniere_erreur"] == "timeout"
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_reponse_enorme_succes_rapide():
    rec = RecepteurEssai()
    rec.reponses = [{"statut": 200, "corps": b"x" * 2_000_000}]
    try:
        debut = time.monotonic()
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port, tentatives=1))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(10.0)
            assert len(rec.requetes) == 1
            assert exp.etat()["envoyes"] == 1
            assert time.monotonic() - debut < 5.0  # la lecture s'arrete a 4 Kio, le reste est jete
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_reponse_tetes_enormes_coupee_au_plafond(monkeypatch):
    # http.client accepterait ~100 en-tetes de 64 Kio (plus de 6 Mo) : la reponse entiere est
    # bornee a 16 Kio, en-tetes compris, par un compteur d'octets recus ; echec definitif, sans reprise
    rec = RecepteurEssai()
    rec.reponses = [{"mode": "grosse_tete"}]
    try:
        dormis = _sans_dormir(monkeypatch)
        audits = _enregistrer_audit(monkeypatch)
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port, tentatives=4))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(10.0)
            assert len(rec.requetes) == 1
            assert dormis == []  # definitive : un destinataire qui noie la lecture ne merite pas 4 essais
            etat = exp.etat()
            assert etat["envoyes"] == 0
            assert etat["echecs_definitifs"] == 1
            assert etat["derniere_erreur"] == "reponse_trop_grande"
            echecs = [e for e in audits if e["action"] == "webhook_echec_definitif"]
            assert "motif=reponse_trop_grande" in echecs[0]["detail"]
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_reponse_trop_grande_apres_2xx_succes_conserve(monkeypatch):
    # le plafond de 16 Kio est franchi pendant la lecture du corps, APRES un statut 200 recu :
    # la livraison a reussi, l'evenement ne doit pas etre compte en echec definitif (correctif du
    # complement P15b) ; seule la lecture du corps, de toute facon jetee, est interrompue
    rec = RecepteurEssai()
    rec.reponses = [{"mode": "grosse_tete_200"}]
    try:
        dormis = _sans_dormir(monkeypatch)
        audits = _enregistrer_audit(monkeypatch)
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port, tentatives=4))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(10.0)
            assert len(rec.requetes) == 1
            assert dormis == []  # aucune reprise : le statut 200 a suffit
            etat = exp.etat()
            assert etat["envoyes"] == 1
            assert etat["echecs_definitifs"] == 0
            assert etat["derniere_erreur"] == ""
            echecs = [e for e in audits if e["action"] == "webhook_echec_definitif"]
            assert echecs == []
        finally:
            exp.arreter()
    finally:
        rec.arreter()


# --------------------------------------------------------------------------- file et resilience


def test_file_pleine_abandon_sans_blocage(monkeypatch, caplog):
    audits = _enregistrer_audit(monkeypatch)
    monkeypatch.setattr(webhooks.ExpediteurWebhook, "_assurer_fil", lambda self: None)
    exp = webhooks.ExpediteurWebhook(_config(queue_max=3))
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            exp._queue.put_nowait(_evenement())  # file remplie sans fil (test deterministe)
        assert exp.enfiler(_evenement()) is False
        assert exp.enfiler(_evenement()) is False
    etat = exp.etat()
    assert etat["abandonnes"] == 2
    assert etat["file"] == 3
    assert etat["envoyes"] == 0
    avertissements = [r for r in caplog.records if "file pleine" in r.getMessage()]
    assert len(avertissements) == 1  # au plus un message par minute
    # l'entree d'audit est differree au fil d'envoi : rien n'est encore ecrit dans le fil de la requete
    assert not [e for e in audits if e["action"] == "webhook_abandon"]
    exp._vider_audit_en_attente()  # ce que le fil d'envoi fait a son prochain passage
    abandons = [e for e in audits if e["action"] == "webhook_abandon"]
    assert len(abandons) == 1
    # l'entree porte le cumul au moment de son ecriture ; la suivante (apres une minute) ajoutera +N
    assert "abandonnes=1" in abandons[0]["detail"]


def test_incident_du_file_compte_en_echec_definitif(monkeypatch, caplog):
    # une exception inattendue du fil d'envoi ne doit pas perdre l'evenement en silence :
    # compteur, etat et audit plafonne, sans jamais citer le message de l'exception
    audits = _enregistrer_audit(monkeypatch)

    def _envoi_factice(self, corps, en_tetes):
        raise ValueError("bug-interne-fictif")

    monkeypatch.setattr(webhooks.ExpediteurWebhook, "_envoyer", _envoi_factice)
    with caplog.at_level(logging.WARNING):
        exp = webhooks.ExpediteurWebhook(_config(port=1, tentatives=2))
        exp.demarrer()
        try:
            assert exp.enfiler(_evenement()) is True
            assert exp.vider(5.0)
            etat = exp.etat()
            assert etat["echecs_definitifs"] == 1
            assert etat["derniere_erreur"] == "ValueError"
            echecs = [e for e in audits if e["action"] == "webhook_echec_definitif"]
            assert len(echecs) == 1
            assert "bug-interne-fictif" not in caplog.text  # le message ne fuit jamais
            incidents = [r for r in caplog.records if "incident du fil" in r.getMessage()]
            assert len(incidents) == 1
        finally:
            exp.arreter()


def test_aucune_trace_secrete_url_chemin(monkeypatch, caplog):
    rec = RecepteurEssai()
    rec.reponses = [{"statut": 404}]
    try:
        _enregistrer_audit(monkeypatch)
        cfg = _config(port=rec.port, chemin="/piege-951/abc", secret=SECRET_BIDON)
        exp = webhooks.ExpediteurWebhook(cfg)
        exp.demarrer()
        with caplog.at_level(logging.WARNING):
            try:
                assert exp.enfiler(_evenement()) is True
                assert exp.vider(5.0)
                assert len(rec.requetes) == 1
                etat = exp.etat()
            finally:
                exp.arreter()
        texte = caplog.text
        assert SECRET_BIDON not in texte
        assert "/piege-951/abc" not in texte
        assert "piege-951" not in texte
        for e in webhooks_etat_texte(etat):
            assert SECRET_BIDON not in e
            assert "piege" not in e
    finally:
        rec.arreter()


def webhooks_etat_texte(etat):
    return [f"{k}={v}" for k, v in etat.items()]


def test_audit_plafonne_une_par_minute(monkeypatch):
    rec = RecepteurEssai()
    rec.reponses = [{"statut": 404}]
    try:
        horloge = _sans_attente(monkeypatch)
        audits = _enregistrer_audit(monkeypatch)
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
        exp.demarrer()
        try:
            for i in range(4):
                if i == 3:
                    horloge.t += 61.0  # plus d'une minute s'est ecoulee
                assert exp.enfiler(_evenement(id=f"00000000-0000-4000-8000-{i:012d}")) is True
                assert exp.vider(5.0)
            echecs = [e for e in audits if e["action"] == "webhook_echec_definitif"]
            assert len(echecs) == 2  # une entree par minute : 3 refusent, la 4e ecrit le cumul
            assert "+2" in echecs[1]["detail"]
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_etat_en_echec_puis_reprise(monkeypatch):
    rec = RecepteurEssai()
    rec.reponses = [{"statut": 404}]
    try:
        horloge = _sans_attente(monkeypatch)
        audits = _enregistrer_audit(monkeypatch)
        exp = webhooks.ExpediteurWebhook(_config(port=rec.port))
        exp.demarrer()
        try:
            for i in range(3):
                assert exp.enfiler(_evenement(id=f"00000000-0000-4000-8000-{i:012d}")) is True
                assert exp.vider(5.0)
            assert exp.etat()["etat"] == "en_echec"  # 3 echecs definitifs consecutifs
            assert exp.etat()["echecs_definitifs"] == 3
            rec.reponses = [{"statut": 200}]
            assert exp.enfiler(_evenement(id="00000000-0000-4000-8000-000000000003")) is True
            assert exp.vider(5.0)
            assert exp.etat()["etat"] == "normal"
            assert exp.etat()["envoyes"] == 1
            reprises = [e for e in audits if e["action"] == "webhook_reprise"]
            assert len(reprises) == 1
            assert "apres=3 echecs" in reprises[0]["detail"]
        finally:
            exp.arreter()
    finally:
        rec.arreter()


@pytest.mark.parametrize("valeur", ["true", "True", "yes", "oui", "on", "", "0", "false", " 1", "1 ", "11", "2"])
def test_http_refuse_pour_toute_valeur_autre_que_un(monkeypatch, valeur):
    # refus par defaut : seule la valeur exacte "1" autorise http
    _activer_env(monkeypatch, "http://127.0.0.1:1234/essai", KIKAN_WEBHOOK_ALLOW_HTTP=valeur)
    cfg = webhooks.charger_config()
    assert cfg.actif is False
    assert cfg.refus == "http_refuse"


def test_http_autorise_signale_au_demarrage_sans_url_ni_secret(monkeypatch, caplog):
    rec = RecepteurEssai()
    try:
        _activer_env(monkeypatch, f"http://127.0.0.1:{rec.port}/chemin-secret-essai", hotes="127.0.0.1",
                     KIKAN_WEBHOOK_ALLOW_HTTP="1")
        cfg = webhooks.charger_config()
        exp = webhooks.ExpediteurWebhook(cfg)
        with caplog.at_level(logging.WARNING):
            exp.demarrer()
        try:
            avertissements = [r.getMessage() for r in caplog.records
                              if r.levelno == logging.WARNING and "http" in r.getMessage().lower()]
            assert avertissements, "aucun avertissement au demarrage quand http est autorise"
            assert "KIKAN_WEBHOOK_ALLOW_HTTP" in avertissements[0]
            assert "chemin-secret-essai" not in caplog.text
            assert SECRET_ESSAI not in caplog.text
        finally:
            exp.arreter()
    finally:
        rec.arreter()


def test_https_ou_webhook_inactif_reste_silencieux_au_demarrage(monkeypatch, caplog):
    monkeypatch.setattr(netguard, "probleme_hote", lambda hote: None)
    _activer_env(monkeypatch, "https://exemple.test/hook", hotes="exemple.test", KIKAN_WEBHOOK_ALLOW_HTTP="1")
    exp = webhooks.ExpediteurWebhook(webhooks.charger_config())
    with caplog.at_level(logging.WARNING):
        exp.demarrer()
    exp.arreter()
    assert "KIKAN_WEBHOOK_ALLOW_HTTP" not in caplog.text
    # webhook desactive avec la valeur 1 : silence aussi
    monkeypatch.setenv("KIKAN_WEBHOOK_ACTIF", "false")
    inactif = webhooks.ExpediteurWebhook(webhooks.charger_config())
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        inactif.demarrer()
    assert "KIKAN_WEBHOOK_ALLOW_HTTP" not in caplog.text
