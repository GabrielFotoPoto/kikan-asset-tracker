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

"""Proxys de confiance pour X-Real-IP : par defaut le seul conteneur web, plus la passerelle Docker ni les voisins."""
import ipaddress
import threading
import time
from types import SimpleNamespace

import pytest

from app import auth, proxies_confiance as pc

WEB = ipaddress.ip_address("172.18.0.5")


def web_seul(nom):
    return frozenset({WEB}) if nom == "web" else frozenset()


def requete(pair, real_ip="10.0.0.12"):
    return SimpleNamespace(client=SimpleNamespace(host=pair), headers={"x-real-ip": real_ip})


def test_defaut_seul_le_conteneur_web():
    p = pc.analyser("", resolveur=web_seul)
    assert p.noms == ("web",) and p.reseaux == ()
    assert p.contient("172.18.0.5")
    assert not p.contient("172.18.0.1")     # passerelle Docker : la machine hote par le port publie de l'API
    assert not p.contient("172.18.0.9")     # autre conteneur de la pile
    assert not p.contient("127.0.0.1")
    assert not p.contient("?")


@pytest.mark.parametrize("brut", [None, "", "   "])
def test_vide_vaut_defaut(brut):
    assert pc.analyser(brut, resolveur=web_seul).noms == ("web",)


def test_nom_introuvable_ne_fait_confiance_a_personne():
    assert not pc.analyser("", resolveur=lambda nom: frozenset()).contient("172.18.0.5")


def test_resolution_reprise_apres_le_delai(monkeypatch):
    adresses = [frozenset({WEB})]
    appels = []

    def resolveur(nom):
        appels.append(nom)
        return adresses[0]

    horloge = [1000.0]
    monkeypatch.setattr(pc.time, "monotonic", lambda: horloge[0])
    p = pc.analyser("", resolveur=resolveur)
    assert p.contient("172.18.0.5") and p.contient("172.18.0.5")
    assert len(appels) == 1                               # pas de requete DNS a chaque appel
    adresses[0] = frozenset({ipaddress.ip_address("172.18.0.7")})   # web redemarre avec une autre adresse
    horloge[0] += pc.RESOLUTION_SEC
    assert p.contient("172.18.0.7") and not p.contient("172.18.0.5")
    assert len(appels) == 2


def test_web_recree_reconnu_sans_attendre_le_delai_complet(monkeypatch):
    adresses = [frozenset({WEB})]
    appels = []
    horloge = [1000.0]
    monkeypatch.setattr(pc.time, "monotonic", lambda: horloge[0])
    p = pc.analyser("", resolveur=lambda nom: appels.append(nom) or adresses[0])
    assert p.contient("172.18.0.5")
    adresses[0] = frozenset({ipaddress.ip_address("172.18.0.7")})   # conteneur web recree avec une autre adresse
    assert not p.contient("172.18.0.7") and len(appels) == 1        # pair inconnu juste apres une resolution : pas de DNS
    horloge[0] += pc.NOUVEL_ESSAI_SEC
    assert p.contient("172.18.0.7") and len(appels) == 2             # bien avant RESOLUTION_SEC


def test_pair_inconnu_ne_relance_pas_le_dns_a_chaque_requete(monkeypatch):
    appels = []
    horloge = [1000.0]
    monkeypatch.setattr(pc.time, "monotonic", lambda: horloge[0])
    p = pc.analyser("", resolveur=lambda nom: appels.append(nom) or frozenset({WEB}))
    for _ in range(20):                       # X-Real-IP forge en rafale depuis un autre conteneur
        assert not p.contient("172.18.0.9")
    assert len(appels) == 1


def test_resolveur_en_erreur_ne_fait_confiance_a_personne():
    def casse(nom):
        raise RuntimeError("panne")
    assert not pc.analyser("", resolveur=casse).contient("172.18.0.5")


def test_fil_impossible_a_lancer_ne_bloque_rien(monkeypatch):
    class SansFil:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

    p = pc.analyser("", resolveur=web_seul)
    monkeypatch.setattr(pc.threading, "Thread", SansFil)
    assert not p.contient("172.18.0.5")                  # echec sur, sans attendre
    monkeypatch.undo()
    assert p.contient("172.18.0.5")                      # aucune resolution restee "en cours" : reprise normale


def test_dns_lent_ne_bloque_pas_et_ne_fait_confiance_a_personne():
    libere = threading.Event()
    appels = []

    def lent(nom):
        appels.append(nom)
        libere.wait(10)
        return frozenset({WEB})

    p = pc.analyser("", resolveur=lent)
    resultats = []
    debut = time.monotonic()
    fils = [threading.Thread(target=lambda: resultats.append(p.contient("172.18.0.5"))) for _ in range(8)]
    for f in fils:
        f.start()
    for f in fils:
        f.join(5)
    duree = time.monotonic() - debut
    try:
        assert resultats == [False] * 8                 # echec sur : rien n'est cru tant que le DNS n'a pas repondu
        assert duree < pc.ATTENTE_MAX_SEC + 1.5           # attente bornee, pas le delai du DNS
        assert len(appels) == 1                          # une seule resolution a la fois
    finally:
        libere.set()
    for _ in range(50):
        if p.contient("172.18.0.5"):
            break
        time.sleep(0.05)
    assert p.contient("172.18.0.5")                      # reprise une fois le DNS revenu


def test_none_jamais():
    p = pc.analyser("none", resolveur=web_seul)
    assert not p.contient("172.18.0.5") and not p.contient("10.0.0.1")


def test_liste_adresses_reseaux_et_noms():
    p = pc.analyser("192.168.50.10, 10.20.0.0/24, web, fd00::5", resolveur=web_seul)
    assert p.contient("192.168.50.10") and p.contient("10.20.0.7") and p.contient("172.18.0.5") and p.contient("fd00::5")
    assert not p.contient("192.168.50.11") and not p.contient("172.18.0.1")


def test_ipv4_vue_en_ipv6():
    assert pc.analyser("192.168.50.10").contient("::ffff:192.168.50.10")


def test_ancien_defaut_sur_demande():
    p = pc.analyser("reseaux-prives")
    assert p.contient("172.18.0.1") and p.contient("10.1.2.3") and p.contient("fd00::1")
    assert not p.contient("203.0.113.7")


@pytest.mark.parametrize("mauvais", ["10.0.0.300", "rm -rf /", "a_b", "-web", "1.2.3"])
def test_entrees_invalides_ignorees(mauvais, caplog):
    p = pc.analyser(mauvais)
    assert p.reseaux == () and p.noms == ()
    assert "invalide" in caplog.text and mauvais not in caplog.text   # la valeur n'est pas recopiee dans le journal


def test_avertissements_configuration_trop_large():
    gw = (ipaddress.ip_address("172.18.0.1"),)
    assert pc.analyser("", resolveur=web_seul).avertissements(gw) == []
    assert pc.analyser("172.18.0.5/32").avertissements(gw) == []
    large = pc.analyser("reseaux-prives").avertissements(gw)
    assert any("passerelle Docker 172.18.0.1" in m for m in large)
    assert any("10.0.0.0/8" in m for m in large)
    assert pc.analyser("172.18.0.1").avertissements(gw)      # la passerelle seule : la machine hote choisit son adresse
    assert pc.analyser("fd00::/48").avertissements(())


def test_passerelle_lue_dans_la_table_de_routage(tmp_path):
    table = tmp_path / "route"
    table.write_text("Iface\tDestination\tGateway\tFlags\n"
                     "eth0\t00000000\t010012AC\t0003\n"            # 172.18.0.1, octets inverses
                     "eth0\t000012AC\t00000000\t0001\n", encoding="ascii")
    assert pc.passerelles_par_defaut(str(table)) == (ipaddress.ip_address("172.18.0.1"),)
    assert pc.passerelles_par_defaut(str(tmp_path / "absent")) == ()


def test_signalement_au_demarrage(monkeypatch, caplog):
    monkeypatch.setattr(pc, "passerelles_par_defaut", lambda: (ipaddress.ip_address("172.18.0.1"),))
    assert pc.signaler_au_demarrage(pc.analyser("reseaux-prives"))
    assert "trop large" in caplog.text
    caplog.clear()
    assert pc.signaler_au_demarrage(pc.analyser("", resolveur=web_seul)) == []
    assert "trop large" not in caplog.text


def test_client_ip_reste_la_seule_lecture(monkeypatch):
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", pc.analyser("", resolveur=web_seul))
    assert auth.client_ip(requete("172.18.0.5")) == "10.0.0.12"
    assert auth.client_ip(requete("172.18.0.1")) == "172.18.0.1"     # X-Real-IP forge depuis l'hote : ignore
    assert auth.client_ip(requete("172.18.0.9")) == "172.18.0.9"     # depuis un autre conteneur : ignore
    assert auth.client_ip(requete("172.18.0.5", "evil")) == "172.18.0.5"
