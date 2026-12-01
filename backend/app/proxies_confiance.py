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

"""Proxys de confiance : de quels pairs l'API accepte l'en-tete X-Real-IP (KIKAN_TRUSTED_PROXIES).

Seul auth.client_ip lit l'adresse du client ; ce module dit seulement si le pair TCP est un proxy de confiance.

- vide (defaut) : le seul conteneur `web` de la pile (le nginx de Kikan), dont l'adresse est demandee au DNS de Docker.
  La passerelle Docker (la machine hote par le port publie de l'API) et les autres conteneurs ne sont plus crus ;
- `none` : X-Real-IP toujours ignore ;
- `reseaux-prives` : l'ancien defaut (RFC 1918 et ULA), a ne garder que le temps d'une migration ;
- une liste, separee par des virgules, d'adresses, de reseaux CIDR ou de noms d'hote (ex. `web,192.168.1.10`).

Un nom est resolu en arriere-plan, une seule resolution a la fois : une adresse connue est redemandee au plus toutes les
RESOLUTION_SEC secondes, un pair inconnu (conteneur web recree avec une autre adresse, nom encore introuvable) au plus
toutes les NOUVEL_ESSAI_SEC secondes. Une requete n'attend jamais la reponse du DNS plus de ATTENTE_MAX_SEC secondes ; un nom
introuvable, ou une resolution trop lente, ne fait confiance a personne (echec sur).
"""
import ipaddress
import logging
import re
import socket
import threading
import time

log = logging.getLogger("kikan.security")

PROXY_PAR_DEFAUT = "web"
RESOLUTION_SEC = 30
NOUVEL_ESSAI_SEC = 2
ATTENTE_MAX_SEC = 0.5
RESEAUX_PRIVES = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))
# Au-dela, un reseau de confiance couvre bien plus qu'un proxy : l'avertissement de demarrage le signale.
PREFIXE_MAX_LARGE = {4: 24, 6: 64}
_NOM_HOTE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,62})(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}))*$")


def resoudre(nom: str) -> frozenset:
    """Adresses IPv4 et IPv6 d'un nom (DNS de Docker pour un service de la pile) ; vide si le nom est inconnu."""
    try:
        infos = socket.getaddrinfo(nom, None, proto=socket.IPPROTO_TCP)
    except OSError:
        return frozenset()
    adresses = set()
    for info in infos:
        try:
            adresses.add(ipaddress.ip_address(info[4][0].split("%")[0]))
        except ValueError:
            continue
    return frozenset(adresses)


class ProxiesDeConfiance:
    def __init__(self, reseaux=(), noms=(), resolveur=None):
        self.reseaux = tuple(reseaux)
        self.noms = tuple(noms)
        self._resolveur = resolveur or resoudre
        self._resolution = (frozenset(), float("-inf"))   # (adresses, instant) remplace d'un bloc : lecture sans verrou
        self._verrou = threading.Lock()
        self._en_cours: threading.Event | None = None

    def _rafraichir(self) -> threading.Event | None:
        """Lance la resolution des noms dans un fil a part, sauf si une est deja en cours ; rend l'evenement de sa fin,
        ou None si aucun fil ne peut etre lance (rien ne reste bloque : la requete suivante retente)."""
        with self._verrou:
            if self._en_cours is not None:
                return self._en_cours
            fin = self._en_cours = threading.Event()
        # Fil lance hors du verrou : la resolution le reprend a sa fin, meme si elle s'execute tout de suite.
        try:
            threading.Thread(target=self._resoudre_noms, args=(fin,), daemon=True).start()
        except RuntimeError:
            with self._verrou:
                self._en_cours = None
            return None
        return fin

    def _resoudre_noms(self, fin: threading.Event) -> None:
        try:
            adresses = frozenset().union(*(self._resolveur(n) for n in self.noms))
        except Exception:   # echec sur : un resolveur defaillant ne fait confiance a personne
            adresses = frozenset()
        self._resolution = (adresses, time.monotonic())
        with self._verrou:
            self._en_cours = None
        fin.set()

    def _est_un_nom_de_confiance(self, ip) -> bool:
        if not self.noms:
            return False
        adresses, instant = self._resolution
        if time.monotonic() - instant < (RESOLUTION_SEC if ip in adresses else NOUVEL_ESSAI_SEC):
            return ip in adresses
        fin = self._rafraichir()
        if fin is None or not fin.wait(ATTENTE_MAX_SEC):
            return False   # DNS trop lent (ou aucun fil disponible) : la requete n'attend pas davantage, personne n'est cru
        return ip in self._resolution[0]

    def contient(self, pair: str) -> bool:
        try:
            ip = ipaddress.ip_address(pair)
        except ValueError:
            return False
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return any(ip in net for net in self.reseaux) or self._est_un_nom_de_confiance(ip)

    def avertissements(self, passerelles=()) -> list[str]:
        """Configurations trop larges, a signaler dans les journaux au demarrage (jamais bloquant)."""
        messages = []
        for net in self.reseaux:
            if net.prefixlen < PREFIXE_MAX_LARGE[net.version]:
                messages.append(f"le reseau {net} couvre bien plus qu'un proxy (au plus /{PREFIXE_MAX_LARGE[net.version]} "
                                "conseille)")
            for gw in passerelles:
                if gw.version == net.version and gw in net:
                    messages.append(f"le reseau {net} contient la passerelle Docker {gw} : la machine hote, par le port "
                                    "publie de l'API, peut choisir l'adresse vue par Kikan")
        return messages


def analyser(brut: str | None, resolveur=None) -> ProxiesDeConfiance:
    """Lit KIKAN_TRUSTED_PROXIES ; les entrees invalides sont ignorees et signalees (sans recopier leur valeur)."""
    texte = (brut or "").strip()
    if not texte:
        return ProxiesDeConfiance(noms=(PROXY_PAR_DEFAUT,), resolveur=resolveur)
    if texte.lower() == "none":
        return ProxiesDeConfiance()
    reseaux, noms, ignorees = [], [], 0
    for entree in (e.strip() for e in texte.split(",")):
        if not entree:
            continue
        if entree.lower() == "reseaux-prives":
            reseaux.extend(RESEAUX_PRIVES)
            continue
        try:
            reseaux.append(ipaddress.ip_network(entree, strict=False))
        except ValueError:
            if _NOM_HOTE.match(entree) and not entree.replace(".", "").isdigit():
                noms.append(entree.lower())
            else:
                ignorees += 1
    if ignorees:
        log.warning("KIKAN_TRUSTED_PROXIES : %d entree(s) invalide(s) ignoree(s)", ignorees)
    return ProxiesDeConfiance(reseaux, noms, resolveur)


def passerelles_par_defaut(chemin: str = "/proc/net/route") -> tuple:
    """Passerelles IPv4 par defaut du conteneur (la machine hote, vue par le port publie de l'API). Vide hors Linux."""
    try:
        with open(chemin, encoding="ascii") as f:
            lignes = f.read().splitlines()[1:]
    except OSError:
        return ()
    passerelles = []
    for ligne in lignes:
        champs = ligne.split()
        if len(champs) > 2 and champs[1] == "00000000":
            try:
                passerelles.append(ipaddress.IPv4Address(bytes.fromhex(champs[2])[::-1]))
            except ValueError:
                continue
    return tuple(passerelles)


def signaler_au_demarrage(proxies: ProxiesDeConfiance) -> list[str]:
    messages = proxies.avertissements(passerelles_par_defaut())
    for m in messages:
        log.warning("KIKAN_TRUSTED_PROXIES trop large : %s. X-Real-IP n'est sur que depuis le nginx de Kikan : laissez la "
                    "variable vide (conteneur web seul) ou indiquez l'adresse exacte de votre proxy (docs/API.md, "
                    "\"Adresse du client\").", m)
    return messages
