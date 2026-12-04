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
"""Controle de derive de l'horloge (app/horloge.py) : SNTP en bibliotheque standard, jamais de reseau reel.

Les serveurs sont de fausses sources UDP sur 127.0.0.1 (port ephemere) ; aucune resolution DNS ni requete vers l'exterieur.
Noms fictifs en .test.
"""
import socket
import struct
import threading
import time

import pytest

from app import horloge, netguard
from app.horloge import ReponseInvalideError

DECALAGE_S = 2.5  # derive simulee du serveur de test


@pytest.fixture(autouse=True)
def reseau_prive_autorise(monkeypatch):
    monkeypatch.delenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", raising=False)
    for nom in ("KIKAN_HORLOGE_ACTIVER", "KIKAN_HORLOGE_SERVEURS", "KIKAN_HORLOGE_SEUIL_MS", "KIKAN_HORLOGE_INTERVALLE_SEC",
                "KIKAN_HORLOGE_TIMEOUT_SEC"):
        monkeypatch.delenv(nom, raising=False)


def faire_reponse(requete, decalage=0.0, *, strate=2, indicateur=0, mode=4, version=4, originate=None, refid=b"GPS\x00",
                  recu=None, emis=None, traitement=0.0):
    """Paquet serveur (48 octets) pour une requete donnee, avec un decalage d'horloge et des defauts rejouables un par un."""
    envoi = struct.unpack("!Q", requete[40:48])[0]
    maintenant = time.time() + decalage
    recu_ntp = horloge._vers_ntp(maintenant) if recu is None else recu
    emis_ntp = horloge._vers_ntp(maintenant + traitement) if emis is None else emis
    return struct.pack("!BBbbII4sQQQQ", (indicateur << 6) | (version << 3) | mode, strate, 0, -20, 0, 0, refid, 0,
                       envoi if originate is None else originate, recu_ntp, emis_ntp)


class FauxServeurNtp:
    """Serveur UDP qui repond une fois (ou jamais) a chaque datagramme, et garde ce qu'il a recu."""

    def __init__(self, fabrique=None, silencieux=False, autre_socket=False):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.settimeout(5)
        self.port = self.socket.getsockname()[1]
        self.recus = []
        self._fabrique = fabrique or (lambda requete: faire_reponse(requete))
        self._silencieux, self._autre = silencieux, autre_socket
        self._fil = threading.Thread(target=self._servir, daemon=True)
        self._fil.start()

    def _servir(self):
        try:
            requete, client = self.socket.recvfrom(1024)
        except OSError:
            return
        self.recus.append(requete)
        if self._silencieux:
            return
        emetteur = socket.socket(socket.AF_INET, socket.SOCK_DGRAM) if self._autre else self.socket
        try:
            emetteur.sendto(self._fabrique(requete), client)
        finally:
            if self._autre:
                emetteur.close()

    def fermer(self):
        self.socket.close()


@pytest.fixture
def serveur():
    ouverts = []

    def creer(**kwargs):
        s = FauxServeurNtp(**kwargs)
        ouverts.append(s)
        return s
    yield creer
    for s in ouverts:
        s.fermer()


# --- configuration ---

def test_sans_variable_le_controle_est_desactive_et_sans_serveur_par_defaut():
    cfg = horloge.charger_config()
    assert cfg.actif is False and cfg.serveurs == ()
    assert horloge.SurveillanceHorloge(cfg).etat()["statut"] == "desactive"


@pytest.mark.parametrize("brut,attendu", [
    ("ntp.exemple.test", (("ntp.exemple.test", 123),)),
    ("ntp.exemple.test:1234", (("ntp.exemple.test", 1234),)),
    (" a.test , b.test:124 ", (("a.test", 123), ("b.test", 124))),
    ("[2001:db8::1]:123", (("2001:db8::1", 123),)),
    ("[2001:db8::1]", (("2001:db8::1", 123),)),
    ("2001:db8::1", (("2001:db8::1", 123),)),
    ("a.test,a.test", (("a.test", 123),)),
])
def test_serveurs_lus(monkeypatch, brut, attendu):
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", brut)
    assert horloge.charger_config().serveurs == attendu


@pytest.mark.parametrize("brut", [
    "ntp.test:0", "ntp.test:65536", "ntp.test:abc", "ntp.test;rm -rf /", "ntp test", "http://ntp.test", "ntp.test/x", ",,", " ",
    "a" * 300,
])
def test_serveurs_invalides_ignores(monkeypatch, brut):
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", brut)
    assert horloge.charger_config().actif is False


def test_au_plus_cinq_serveurs(monkeypatch):
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", ",".join(f"s{i}.test" for i in range(9)))
    assert len(horloge.charger_config().serveurs) == horloge.SERVEURS_MAX


def test_parametres_bornes(monkeypatch):
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", "a.test")
    monkeypatch.setenv("KIKAN_HORLOGE_SEUIL_MS", "1")
    monkeypatch.setenv("KIKAN_HORLOGE_INTERVALLE_SEC", "5")
    monkeypatch.setenv("KIKAN_HORLOGE_TIMEOUT_SEC", "999")
    cfg = horloge.charger_config()
    assert (cfg.seuil_ms, cfg.intervalle_sec, cfg.timeout_sec) == (10, 60, 10.0)
    monkeypatch.setenv("KIKAN_HORLOGE_SEUIL_MS", "abc")
    assert horloge.charger_config().seuil_ms == 1000


# --- arithmetique et validation de la reponse ---

def test_ecart_ntp_exact_a_cheval_sur_deux_eres():
    avant_2036 = (1 << 64) - (5 << 32)   # 5 s avant le debordement des secondes
    apres_2036 = 3 << 32                  # 3 s apres
    assert horloge._ecart_ntp(apres_2036, avant_2036) == pytest.approx(8.0)
    assert horloge._ecart_ntp(avant_2036, apres_2036) == pytest.approx(-8.0)


def analyser(reponse_fabriquee):
    maintenant = time.time()
    requete, emission = horloge.construire_requete(maintenant)
    return horloge.analyser_reponse(reponse_fabriquee(requete), emission, time.time())


def test_ecart_mesure_proche_du_decalage_simule():
    ecart = analyser(lambda r: faire_reponse(r, DECALAGE_S))
    assert ecart == pytest.approx(DECALAGE_S, abs=0.05)
    assert analyser(lambda r: faire_reponse(r, -DECALAGE_S)) == pytest.approx(-DECALAGE_S, abs=0.05)


@pytest.mark.parametrize("nom,fabrique", [
    ("alarme (indicateur 3)", lambda r: faire_reponse(r, indicateur=3)),
    ("strate 16 (non synchronise)", lambda r: faire_reponse(r, strate=16)),
    ("refus RATE", lambda r: faire_reponse(r, strate=0, refid=b"RATE")),
    ("refus DENY", lambda r: faire_reponse(r, strate=0, refid=b"DENY")),
    ("strate 0 sans code", lambda r: faire_reponse(r, strate=0, refid=b"XXXX")),
    ("mode client renvoye (3)", lambda r: faire_reponse(r, mode=3)),
    ("mode diffusion (5)", lambda r: faire_reponse(r, mode=5)),
    ("version 2", lambda r: faire_reponse(r, version=2)),
    ("champ d'emission recopie faux", lambda r: faire_reponse(r, originate=struct.unpack("!Q", r[40:48])[0] ^ 1)),
    ("champ d'emission a zero", lambda r: faire_reponse(r, originate=0)),
    ("horodatage de reception nul", lambda r: faire_reponse(r, recu=0)),
    ("horodatage d'emission nul", lambda r: faire_reponse(r, emis=0)),
    ("traitement serveur aberrant (delai negatif)", lambda r: faire_reponse(r, traitement=-30.0)),
    ("delai aller-retour trop long", lambda r: faire_reponse(r, traitement=30.0)),
    ("paquet tronque", lambda r: faire_reponse(r)[:47]),
    ("paquet vide", lambda r: b""),
])
def test_reponses_refusees(nom, fabrique):
    with pytest.raises(ReponseInvalideError):
        analyser(fabrique)


def test_requete_de_48_octets_sans_donnee_de_kikan():
    requete, emission = horloge.construire_requete(time.time())
    assert len(requete) == 48
    assert requete[0] == 0x23                       # version 4, mode client, pas d'alarme
    assert requete[1:40] == b"\x00" * 39            # aucun autre champ renseigne
    assert struct.unpack("!Q", requete[40:])[0] == emission
    assert horloge.construire_requete(time.time())[1] != emission  # fraction basse aleatoire


# --- echange reel sur une fausse source locale, via netguard ---

def test_mesure_via_netguard_et_requete_unique(serveur):
    s = serveur(fabrique=lambda r: faire_reponse(r, DECALAGE_S))
    ecart = horloge.mesurer_serveur("127.0.0.1", s.port, 2.0)
    assert ecart == pytest.approx(DECALAGE_S, abs=0.1)
    assert len(s.recus) == 1 and len(s.recus[0]) == 48


def test_reponse_d_une_autre_source_ignoree(serveur):
    s = serveur(autre_socket=True)
    with pytest.raises(TimeoutError):
        horloge.mesurer_serveur("127.0.0.1", s.port, 1.0)


def test_serveur_muet_delai_borne(serveur):
    s = serveur(silencieux=True)
    debut = time.monotonic()
    with pytest.raises(TimeoutError):
        horloge.mesurer_serveur("127.0.0.1", s.port, 1.0)
    assert time.monotonic() - debut < 4.0


def test_reponse_usurpee_refusee(serveur):
    s = serveur(fabrique=lambda r: faire_reponse(r, originate=12345))
    with pytest.raises(ReponseInvalideError):
        horloge.mesurer_serveur("127.0.0.1", s.port, 2.0)


def test_adresse_privee_refusee_puis_autorisee(serveur, monkeypatch):
    s = serveur()
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "refuser")
    with pytest.raises(netguard.AdresseInterditeError):
        horloge.mesurer_serveur("127.0.0.1", s.port, 1.0)
    assert s.recus == []                            # rien n'a ete envoye
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "autoriser")
    assert abs(horloge.mesurer_serveur("127.0.0.1", s.port, 2.0)) < 0.1


@pytest.mark.parametrize("adresse", ["169.254.169.254", "224.0.0.1", "0.0.0.0"])  # nosec B104 - donnee de test
def test_adresses_toujours_interdites(adresse):
    with pytest.raises(netguard.AdresseInterditeError):
        horloge.mesurer_serveur(adresse, 123, 1.0)


# --- etat agrege ---

def config(*ports, seuil=1000):
    return horloge.ConfigHorloge(serveurs=tuple(("127.0.0.1", p) for p in ports), seuil_ms=seuil, timeout_sec=1.0)


def test_etat_ok_sous_le_seuil(serveur):
    etat = horloge.mesurer(config(serveur().port))
    assert etat["statut"] == "ok" and abs(etat["ecart_ms"]) < 200 and etat["seuil_ms"] == 1000
    assert etat["mesure_le"].endswith("+00:00")


def test_etat_derive_au_dessus_du_seuil(serveur):
    s = serveur(fabrique=lambda r: faire_reponse(r, DECALAGE_S))
    etat = horloge.mesurer(config(s.port))
    assert etat["statut"] == "derive" and etat["ecart_ms"] == pytest.approx(2500, abs=100)


def test_etat_injoignable_sans_detail_reseau(serveur):
    s = serveur(silencieux=True)
    etat = horloge.mesurer(config(s.port))
    assert etat["statut"] == "injoignable" and etat["ecart_ms"] is None
    assert etat["serveurs"][0]["erreur"] == "pas de reponse"


def test_mediane_resiste_a_un_serveur_faux(serveur):
    bons = [serveur(), serveur()]
    faux = serveur(fabrique=lambda r: faire_reponse(r, 3600.0))
    etat = horloge.mesurer(config(bons[0].port, faux.port, bons[1].port))
    assert etat["statut"] == "ok"
    assert [x["ecart_ms"] is not None for x in etat["serveurs"]] == [True, True, True]


def test_serveur_en_refus_ignore_dans_la_mediane(serveur):
    refus = serveur(fabrique=lambda r: faire_reponse(r, strate=0, refid=b"RATE"))
    bon = serveur()
    etat = horloge.mesurer(config(refus.port, bon.port))
    assert etat["statut"] == "ok" and etat["serveurs"][0]["erreur"] == "refus du serveur"


# --- surveillance ---

def test_surveillance_desactivee_n_ouvre_aucun_socket(monkeypatch):
    def interdit(*args, **kwargs):
        raise AssertionError("trafic reseau alors que le controle est desactive")
    monkeypatch.setattr(horloge.netguard, "resoudre_cible", interdit)
    surveillance = horloge.SurveillanceHorloge(horloge.ConfigHorloge())
    surveillance.demarrer()
    assert surveillance._fil is None and surveillance.etat()["statut"] == "desactive"
    surveillance.arreter()


def test_surveillance_en_attente_puis_mesure_gardee_en_memoire(serveur):
    surveillance = horloge.SurveillanceHorloge(config(serveur().port))
    assert surveillance.etat()["statut"] == "en_attente"
    surveillance.mesurer_maintenant()
    assert surveillance.etat()["statut"] == "ok"


def test_fil_dedie_mesure_au_demarrage_et_s_arrete(serveur):
    surveillance = horloge.SurveillanceHorloge(config(serveur().port))
    surveillance.demarrer()
    try:
        for _ in range(50):
            if surveillance.etat()["statut"] != "en_attente":
                break
            time.sleep(0.1)
        assert surveillance.etat()["statut"] == "ok"
    finally:
        surveillance.arreter()
    assert not surveillance._fil.is_alive()


# --- plusieurs adresses par serveur ---

def test_premiere_adresse_muette_seconde_valide_avec_requete_neuve(serveur, monkeypatch):
    muet, vivant = serveur(silencieux=True), serveur(fabrique=lambda r: faire_reponse(r, DECALAGE_S))
    cibles = [(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP, ("127.0.0.1", s.port)) for s in (muet, vivant)]
    monkeypatch.setattr(horloge.netguard, "resoudre_cible", lambda *a, **k: list(cibles))
    # Le delai d'attente de la 1re adresse (2,5 s) depasse DELAI_ALLER_RETOUR_MAX_SEC : avec un t0 perime, la reponse de la
    # 2e adresse serait rejetee a tort.
    ecart = horloge.mesurer_serveur("ntp.exemple.test", 123, 2.5)
    assert ecart == pytest.approx(DECALAGE_S, abs=0.1)
    assert len(muet.recus) == 1 and len(vivant.recus) == 1
    assert muet.recus[0] != vivant.recus[0]       # origine t0 recalculee pour la 2e adresse


def test_au_plus_trois_adresses_essayees_par_serveur(monkeypatch):
    cibles = [(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP, ("127.0.0.1", 40000 + i)) for i in range(5)]
    monkeypatch.setattr(horloge.netguard, "resoudre_cible", lambda *a, **k: list(cibles))
    essais = []

    def refuse(cibles_passees, donnees, timeout, taille_max=512):
        essais.append((cibles_passees, donnees))
        raise ConnectionRefusedError("test")
    monkeypatch.setattr(horloge.netguard, "echanger_udp_epingle", refuse)
    with pytest.raises(OSError):
        horloge.mesurer_serveur("ntp.exemple.test", 123, 1.0)
    assert len(essais) == horloge._ADRESSES_MAX_PAR_SERVEUR == 3
    assert all(len(c) == 1 for c, _ in essais)    # une seule adresse par echange
    assert len({d for _, d in essais}) == 3       # une requete neuve a chaque fois


def test_reponse_invalide_de_la_premiere_adresse_n_est_pas_rejouee(serveur, monkeypatch):
    faux = serveur(fabrique=lambda r: faire_reponse(r, originate=1))
    autre = serveur()
    cibles = [(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP, ("127.0.0.1", s.port)) for s in (faux, autre)]
    monkeypatch.setattr(horloge.netguard, "resoudre_cible", lambda *a, **k: list(cibles))
    with pytest.raises(ReponseInvalideError):
        horloge.mesurer_serveur("ntp.exemple.test", 123, 1.0)
    assert autre.recus == []


# --- suffixe apres le crochet IPv6 ---

@pytest.mark.parametrize("brut", [
    "[2001:db8::1]x", "[2001:db8::1]x:123", "[2001:db8::1]:123x", "[2001:db8::1]junk:123", "[2001:db8::1", "[2001:db8::1]:",
    "[2001:db8::1]:0", "ntp.test:", "ntp.test:" + chr(0xB2), "[2001:db8::1]:" + chr(0x663),  # chiffres Unicode : isdigit() vrai, int() leve
])
def test_suffixe_ou_port_invalide_apres_crochet_ou_hote_refuse(monkeypatch, brut):
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", brut)
    assert horloge.charger_config().actif is False


# --- activation explicite et pool public par defaut (P22b) ---

POOL = ("0.fr.pool.ntp.org", "1.fr.pool.ntp.org")


@pytest.fixture
def faux_pool(serveur, monkeypatch):
    """Les noms du pool public sont resolus vers une fausse source locale : aucun contact reel, noms demandes enregistres."""
    source = serveur()
    demandes = []

    def resoudre(hote, port, **kwargs):
        demandes.append(hote)
        assert hote in POOL, f"serveur inattendu : {hote}"
        return [(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP, ("127.0.0.1", source.port))]
    monkeypatch.setattr(horloge.netguard, "resoudre_cible", resoudre)
    return source, demandes


def test_pool_par_defaut_est_le_pool_de_france():
    assert tuple(h for h, _ in horloge.POOL_PAR_DEFAUT) == POOL and {p for _, p in horloge.POOL_PAR_DEFAUT} == {123}


def test_defaut_aucun_paquet_ni_pool(monkeypatch):
    def interdit(*args, **kwargs):
        raise AssertionError("trafic reseau alors que le controle n'est pas active")
    monkeypatch.setattr(horloge.netguard, "resoudre_cible", interdit)
    cfg = horloge.charger_config()
    assert cfg.actif is False and cfg.serveurs == () and cfg.pool_par_defaut is False
    surveillance = horloge.SurveillanceHorloge(cfg)
    surveillance.demarrer()
    assert surveillance._fil is None
    assert surveillance.etat()["statut"] == "desactive" and surveillance.etat()["pool_public"] is False


@pytest.mark.parametrize("valeur", ["true", "TRUE", "1", "oui", "yes", "vrai", " on "])
def test_active_sans_serveur_utilise_le_pool_par_defaut(monkeypatch, valeur):
    monkeypatch.setenv("KIKAN_HORLOGE_ACTIVER", valeur)
    cfg = horloge.charger_config()
    assert cfg.actif and cfg.pool_par_defaut is True
    assert tuple(h for h, _ in cfg.serveurs) == POOL


def test_active_avec_serveurs_vides_ou_espaces_utilise_le_pool(monkeypatch):
    monkeypatch.setenv("KIKAN_HORLOGE_ACTIVER", "true")
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", " , ,")
    assert horloge.charger_config().pool_par_defaut is True


def test_active_mesure_le_pool_via_netguard_avec_fausse_source(faux_pool):
    source, demandes = faux_pool
    surveillance = horloge.SurveillanceHorloge(horloge.ConfigHorloge(
        serveurs=horloge.POOL_PAR_DEFAUT, pool_par_defaut=True, timeout_sec=1.0))
    assert surveillance.etat()["statut"] == "en_attente" and surveillance.etat()["pool_public"] is True
    surveillance.mesurer_maintenant()
    etat = surveillance.etat()
    assert etat["statut"] == "ok" and etat["pool_public"] is True
    assert demandes == list(POOL) and [s["hote"] for s in etat["serveurs"]] == list(POOL)


def test_serveurs_renseignes_sans_activer_restent_actifs_comme_avant(monkeypatch):
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", "ntp.exemple.test:1234")
    cfg = horloge.charger_config()
    assert cfg.actif and cfg.serveurs == (("ntp.exemple.test", 1234),) and cfg.pool_par_defaut is False


def test_serveurs_renseignes_et_active_gardent_leurs_serveurs_sans_pool(monkeypatch):
    monkeypatch.setenv("KIKAN_HORLOGE_ACTIVER", "true")
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", "ntp.exemple.test")
    cfg = horloge.charger_config()
    assert cfg.serveurs == (("ntp.exemple.test", 123),) and cfg.pool_par_defaut is False


@pytest.mark.parametrize("serveurs", ["", "ntp.exemple.test"])
@pytest.mark.parametrize("valeur", ["false", "0", "non", "FAUX", "off"])
def test_activer_faux_desactive_meme_avec_des_serveurs(monkeypatch, serveurs, valeur):
    monkeypatch.setenv("KIKAN_HORLOGE_ACTIVER", valeur)
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", serveurs)
    cfg = horloge.charger_config()
    assert cfg.actif is False and cfg.pool_par_defaut is False


@pytest.mark.parametrize("valeur", ["peut-etre", "2", "truee"])
def test_activer_invalide_desactive_par_precaution(monkeypatch, valeur):
    monkeypatch.setenv("KIKAN_HORLOGE_ACTIVER", valeur)
    assert horloge.charger_config().actif is False


def test_serveurs_tous_invalides_pas_de_repli_vers_le_pool_public(monkeypatch):
    monkeypatch.setenv("KIKAN_HORLOGE_ACTIVER", "true")
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", "ntp.test:abc;rm")
    cfg = horloge.charger_config()
    assert cfg.actif is False and cfg.pool_par_defaut is False


def test_serveurs_renseignes_mesures_sans_toucher_au_pool(serveur, monkeypatch):
    source = serveur()
    demandes = []

    def resoudre(hote, port, **kwargs):
        demandes.append(hote)
        return [(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP, ("127.0.0.1", source.port))]
    monkeypatch.setattr(horloge.netguard, "resoudre_cible", resoudre)
    monkeypatch.setenv("KIKAN_HORLOGE_SERVEURS", "ntp.exemple.test")
    surveillance = horloge.SurveillanceHorloge()
    surveillance.mesurer_maintenant()
    assert demandes == ["ntp.exemple.test"] and surveillance.etat()["pool_public"] is False
