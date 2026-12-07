# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (MiniMax).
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

"""Tests des routes d'etat et d'envoi de test des evenements sortants (webhooks, lot P16a, issue #161).

Recepteur d'essai local sur 127.0.0.1 uniquement (aucun acces Internet). Les droits (401 sans session, 404 hors
role informatique) sont verifies sur une pile reelle dans tests/security_check.py.

- l'etat ne contient ni l'URL, ni son chemin, ni le secret, ni sa longueur (liste fermee de cles) ;
- etats desactive, configuration refusee (avec motif), en echec apres trois echecs definitifs, retour a normal ;
- envoi de test : succes, echec 503, delai depasse, refus netguard, non filtre par KIKAN_WEBHOOK_EVENEMENTS ;
- un seul test par minute (429), 409 si l'envoi est desactive ou refuse ;
- entree d'audit webhook_test avec le compte de l'auteur, sans URL ni charge ;
- la lecture de l'etat n'envoie jamais rien.
"""
import json
import os
import socket
import threading
import time

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from fastapi import HTTPException

from app import connecteurs_actions, connecteurs_actions_regles, webhooks
from app.arrivees import Refus
from app.exploitation_actions import ActionEchouee
from app.routers import webhooks_api

# Cle d'essai publiee dans le cadrage (jamais utilisee en vrai) : elle ne doit JAMAIS apparaitre dans une reponse.
SECRET_ESSAI = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
CHEMIN_ESSAI = "/webhook/chemin-secret-essai-951"
CLE_ETAT = {
    "actif", "etat", "motif_desactivation", "hote", "evenements", "envoyes", "echecs_definitifs",
    "abandonnes", "file", "file_max", "dernier_succes", "dernier_echec", "derniere_erreur",
    "tentatives_max", "delai_sec", "secret_defini", "depuis",
}
CLE_TEST = {"resultat", "code_http", "motif", "duree_ms"}


class _Compte:
    """Compte minimal : les routes sont appelees directement, la garde est verifiee dans tests/security_check.py."""

    def __init__(self, username="info.essai", role="informatique"):
        self.username = username
        self.role = role


class RecepteurEssai:
    """Recepteur HTTP d'essai sur 127.0.0.1 : enregistre chaque requete puis repond statut apres delai."""

    def __init__(self, statut=200, delai=0.0):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.statut = statut
        self.delai = delai
        self.requetes = []
        self._stop = threading.Event()
        threading.Thread(target=self._boucle, daemon=True).start()

    def _boucle(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._servir, args=(conn,), daemon=True).start()

    def _servir(self, conn):
        try:
            conn.settimeout(5.0)
            donnees = b""
            while b"\r\n\r\n" not in donnees:
                morceau = conn.recv(4096)
                if not morceau:
                    return
                donnees += morceau
            tete, reste = donnees.split(b"\r\n\r\n", 1)
            lignes = tete.decode("iso-8859-1").split("\r\n")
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
            self.requetes.append({"chemin": lignes[0].split(" ")[1], "entetes": entetes, "corps": corps})
            if self.delai:
                time.sleep(self.delai)
            conn.sendall(("HTTP/1.1 %d X\r\nContent-Length: 2\r\n\r\nok" % self.statut).encode("ascii"))
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def arreter(self):
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass


@pytest.fixture
def creer_recepteur():
    crees = []

    def _creer(**kw):
        recepteur = RecepteurEssai(**kw)
        crees.append(recepteur)
        return recepteur

    yield _creer
    for recepteur in crees:
        recepteur.arreter()


@pytest.fixture
def audits(monkeypatch):
    """Remplace les ecritures d'audit (base indisponible dans les tests unitaires) et renvoie les entrees."""
    entrees = []

    def _faux(actor, action, *, target=None, status=None, ip=None, detail=None, confirme_par=None):
        entrees.append({"actor": actor, "action": action, "target": target, "detail": detail,
                       "confirme_par": confirme_par})

    monkeypatch.setattr(webhooks, "audit", _faux)
    monkeypatch.setattr(webhooks_api, "audit", _faux)
    return entrees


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
    webhooks.recharger(webhooks.ConfigWebhook())
    webhooks_api._dernier_test = 0.0
    yield
    webhooks.recharger(webhooks.ConfigWebhook())


def _config(**surcharge):
    champs = dict(
        actif=True, refus="", hote="127.0.0.1", port=1, chemin=CHEMIN_ESSAI, https=False,
        secret=SECRET_ESSAI, evenements=frozenset(webhooks.TYPES_EVENEMENTS), ca_bundle="",
        timeout_sec=5.0, queue_max=500, tentatives=1,
    )
    champs.update(surcharge)
    return webhooks.ConfigWebhook(**champs)


def test_etat_ne_contient_ni_url_ni_secret(creer_recepteur):
    recepteur = creer_recepteur()
    webhooks.recharger(_config(port=recepteur.port))
    reponse = webhooks_api.etat_webhooks(_Compte())
    assert set(reponse) == CLE_ETAT
    assert reponse["actif"] is True and reponse["etat"] == "normal"
    assert reponse["hote"] == "127.0.0.1" and reponse["secret_defini"] is True
    assert reponse["evenements"] == sorted(webhooks.TYPES_EVENEMENTS)
    assert reponse["tentatives_max"] == 1 and reponse["delai_sec"] == 5.0
    assert reponse["file"] == 0 and reponse["file_max"] == 500
    assert reponse["dernier_succes"] is None and reponse["dernier_echec"] is None
    assert reponse["derniere_erreur"] is None and reponse["motif_desactivation"] is None
    assert reponse["depuis"].endswith("Z") and len(reponse["depuis"]) == 20
    serialisee = json.dumps(reponse)
    for interdit in (SECRET_ESSAI, CHEMIN_ESSAI, "http://127.0.0.1", str(len(SECRET_ESSAI))):
        assert interdit not in serialisee


def test_etat_desactive_sans_motif():
    webhooks.recharger(webhooks.ConfigWebhook())
    reponse = webhooks_api.etat_webhooks(_Compte())
    assert reponse["actif"] is False and reponse["etat"] == "desactive"
    assert reponse["motif_desactivation"] is None and reponse["hote"] is None
    assert reponse["secret_defini"] is False and reponse["envoyes"] == 0


def test_etat_configuration_refusee_avec_motif(monkeypatch):
    # configuration active mais sans secret : le module d'envoi la refuse au chargement, sans rien exposer
    monkeypatch.setenv("KIKAN_WEBHOOK_ACTIF", "true")
    monkeypatch.setenv("KIKAN_WEBHOOK_URL", "https://n8n.exemple.test/webhook/essai")
    monkeypatch.setenv("KIKAN_WEBHOOK_HOTES_AUTORISES", "n8n.exemple.test")
    webhooks.recharger(webhooks.charger_config())
    reponse = webhooks_api.etat_webhooks(_Compte())
    assert reponse["actif"] is False and reponse["etat"] == "configuration_refusee"
    assert reponse["motif_desactivation"] == "Secret absent"
    assert reponse["hote"] is None and reponse["secret_defini"] is False
    assert SECRET_ESSAI not in json.dumps(reponse)


def test_etat_en_echec_puis_retour_normal(creer_recepteur, audits):
    recepteur = creer_recepteur(statut=503)
    expediteur = webhooks.recharger(_config(port=recepteur.port))
    evenement = webhooks.EvenementWebhook(type="remise.signee", reference="1234")
    for _ in range(3):
        assert expediteur.enfiler(evenement)
        assert expediteur.vider(5.0)
    reponse = webhooks_api.etat_webhooks(_Compte())
    assert reponse["etat"] == "en_echec"
    assert reponse["echecs_definitifs"] == 3 and reponse["envoyes"] == 0
    assert reponse["derniere_erreur"] == "http_503" and reponse["dernier_echec"].endswith("Z")
    assert reponse["dernier_succes"] is None
    recepteur.statut = 200
    assert expediteur.enfiler(evenement)
    assert expediteur.vider(5.0)
    reponse = webhooks_api.etat_webhooks(_Compte())
    assert reponse["etat"] == "normal"
    assert reponse["envoyes"] == 1 and reponse["dernier_succes"].endswith("Z")


def test_etat_sans_effet_de_bord(creer_recepteur, audits):
    recepteur = creer_recepteur()
    expediteur = webhooks.recharger(_config(port=recepteur.port))
    webhooks_api.etat_webhooks(_Compte())
    webhooks_api.etat_webhooks(_Compte())
    time.sleep(0.3)
    assert recepteur.requetes == []
    assert expediteur.etat()["envoyes"] == 0 and expediteur.etat()["file"] == 0
    assert audits == []


def test_test_succes(creer_recepteur, audits):
    recepteur = creer_recepteur()
    webhooks.recharger(_config(port=recepteur.port))
    reponse = webhooks_api.tester_webhooks(_Compte())
    assert set(reponse) == CLE_TEST
    assert reponse["resultat"] == "ok" and reponse["code_http"] == 200
    assert reponse["motif"] is None and isinstance(reponse["duree_ms"], int) and reponse["duree_ms"] >= 0
    assert len(recepteur.requetes) == 1
    requete = recepteur.requetes[0]
    assert requete["chemin"] == CHEMIN_ESSAI
    assert requete["entetes"]["x-kikan-event"] == "test.ping"
    charge = json.loads(requete["corps"].decode("utf-8"))
    assert set(charge) == {"version", "id", "type", "reference", "survenu_le"}
    assert charge["type"] == "test.ping" and charge["reference"] == "test"
    horodatage = int(requete["entetes"]["x-kikan-timestamp"])
    assert requete["entetes"]["x-kikan-signature"] == webhooks.signer(SECRET_ESSAI, horodatage, requete["corps"])
    entrees = [e for e in audits if e["action"] == "webhook_test"]
    assert len(entrees) == 1 and entrees[0]["actor"] == "info.essai"
    assert entrees[0]["detail"] == "resultat=ok" and entrees[0]["confirme_par"] is None
    assert SECRET_ESSAI not in json.dumps(entrees) and CHEMIN_ESSAI not in json.dumps(entrees)


def test_test_echec_http_503(creer_recepteur, audits, monkeypatch):
    monkeypatch.setattr(webhooks, "_dormir", lambda secondes: None)  # pas d'attente entre les reprises
    recepteur = creer_recepteur(statut=503)
    expediteur = webhooks.recharger(_config(port=recepteur.port, tentatives=4))
    reponse = webhooks_api.tester_webhooks(_Compte())
    assert reponse["resultat"] == "echec" and reponse["code_http"] == 503
    assert reponse["motif"] == "http_503"
    entrees = [e for e in audits if e["action"] == "webhook_test"]
    assert len(entrees) == 1 and entrees[0]["detail"] == "resultat=echec motif=http_503"
    # les nouvelles tentatives continuent en arriere-plan : le test n'attend que la premiere
    # (marge large : quatre tentatives bornees chacune par delai_sec, sans attente entre elles)
    assert expediteur.vider(30.0)
    assert expediteur.etat()["echecs_definitifs"] == 1


def test_test_delai_depasse(creer_recepteur, audits):
    recepteur = creer_recepteur(delai=3.0)
    webhooks.recharger(_config(port=recepteur.port, timeout_sec=1.0))
    reponse = webhooks_api.tester_webhooks(_Compte())
    assert reponse["resultat"] == "echec" and reponse["code_http"] is None
    assert reponse["motif"] == "timeout"


def test_test_refus_reseau(audits):
    # link-local : toujours refuse par netguard, quelle que soit la politique reseau prive
    webhooks.recharger(_config(hote="169.254.169.254", port=80, chemin="/"))
    reponse = webhooks_api.tester_webhooks(_Compte())
    assert reponse["resultat"] == "echec" and reponse["code_http"] is None
    assert reponse["motif"] == "refus_reseau"


def test_test_non_filtre_par_les_evenements(creer_recepteur):
    recepteur = creer_recepteur()
    webhooks.recharger(_config(port=recepteur.port, evenements=frozenset()))
    reponse = webhooks_api.tester_webhooks(_Compte())
    assert reponse["resultat"] == "ok" and len(recepteur.requetes) == 1
    assert recepteur.requetes[0]["entetes"]["x-kikan-event"] == "test.ping"


def test_test_deuxieme_appel_dans_la_minute(creer_recepteur):
    recepteur = creer_recepteur()
    webhooks.recharger(_config(port=recepteur.port))
    assert webhooks_api.tester_webhooks(_Compte())["resultat"] == "ok"
    with pytest.raises(HTTPException) as exc:
        webhooks_api.tester_webhooks(_Compte())
    assert exc.value.status_code == 429
    assert 0 < int(exc.value.headers["Retry-After"]) <= 60
    assert len(recepteur.requetes) == 1


def test_file_pleine_ne_consomme_pas_le_creneau(creer_recepteur, audits, monkeypatch):
    """Une file pleine (503) ne bloque pas le test suivant pendant une minute : le creneau n'est pris qu'apres l'enfilement."""
    recepteur = creer_recepteur()
    expediteur = webhooks.recharger(_config(port=recepteur.port))
    enfiler = expediteur.enfiler
    monkeypatch.setattr(expediteur, "enfiler", lambda evenement: False)
    with pytest.raises(HTTPException) as exc:
        webhooks_api.tester_webhooks(_Compte())
    assert exc.value.status_code == 503 and recepteur.requetes == []
    assert webhooks_api.creneau_test_restant() == 0.0
    monkeypatch.setattr(expediteur, "enfiler", enfiler)
    assert webhooks_api.tester_webhooks(_Compte())["resultat"] == "ok"
    assert len(recepteur.requetes) == 1


def test_test_desactive_409():
    webhooks.recharger(webhooks.ConfigWebhook())
    with pytest.raises(HTTPException) as exc:
        webhooks_api.tester_webhooks(_Compte())
    assert exc.value.status_code == 409
    assert SECRET_ESSAI not in str(exc.value.detail)


def test_test_configuration_refusee_409():
    webhooks.recharger(_config(refus="hote_hors_liste_blanche"))
    with pytest.raises(HTTPException) as exc:
        webhooks_api.tester_webhooks(_Compte())
    assert exc.value.status_code == 409


# --- API /v1 (droit connecteurs_action, jeton assistant sous confirmation prouvee) ---

def test_v1_simulation_sans_url_ni_secret(creer_recepteur):
    """Simulation /v1 : aucune envoi, situation sans URL, sans chemin ni secret."""
    recepteur = creer_recepteur()
    webhooks.recharger(_config(port=recepteur.port))
    situation = connecteurs_actions._situation_essai(None, connecteurs_actions_regles.WEBHOOKS_TEST)
    assert set(situation) == {"actif", "etat", "hote", "evenements"}
    assert situation["etat"] == "normal" and situation["hote"] == "127.0.0.1"
    time.sleep(0.3)
    assert recepteur.requetes == []


def test_v1_simulation_refusee_si_desactive():
    webhooks.recharger(webhooks.ConfigWebhook())
    with pytest.raises(Refus) as exc:
        connecteurs_actions._situation_essai(None, connecteurs_actions_regles.WEBHOOKS_TEST)
    assert exc.value.code == 409


def test_v1_simulation_refusee_dans_la_minute(creer_recepteur):
    """Meme limite que l'ecran : apres un test accepte, la simulation /v1 est refusee (429) jusqu'a la minute suivante."""
    recepteur = creer_recepteur()
    webhooks.recharger(_config(port=recepteur.port))
    assert webhooks_api.tester_webhooks(_Compte())["resultat"] == "ok"
    with pytest.raises(Refus) as exc:
        connecteurs_actions._situation_essai(None, connecteurs_actions_regles.WEBHOOKS_TEST)
    assert exc.value.code == 429
    assert 0 < int(exc.value.headers["Retry-After"]) <= 60   # meme en-tete que l'envoi a l'ecran, borne a l'intervalle
    assert len(recepteur.requetes) == 1


def test_v1_essai_au_clic(creer_recepteur, audits):
    """Au clic : un evenement test.ping part ; un echec du destinataire est un echec d'action neutre (502 au clic)."""
    recepteur = creer_recepteur()
    webhooks.recharger(_config(port=recepteur.port))
    connecteurs_actions._essayer(None, connecteurs_actions_regles.WEBHOOKS_TEST, _Compte(), "api:jeton-essai")
    assert len(recepteur.requetes) == 1
    entrees = [e for e in audits if e["action"] == "webhook_test"]
    assert len(entrees) == 1 and entrees[0]["detail"] == "resultat=ok"
    assert entrees[0]["actor"] == "api:jeton-essai" and entrees[0]["confirme_par"] == "info.essai"
    recepteur.statut = 500
    webhooks_api._dernier_test = 0.0   # le creneau d'une minute est verifie a part
    with pytest.raises(ActionEchouee):
        connecteurs_actions._essayer(None, connecteurs_actions_regles.WEBHOOKS_TEST, _Compte(), "api:jeton-essai")
    assert len(recepteur.requetes) == 2
    assert [e["detail"] for e in audits if e["action"] == "webhook_test"][-1] == "resultat=echec motif=http_500"
