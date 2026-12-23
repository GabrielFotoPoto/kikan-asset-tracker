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


"""Garde des adresses de serveurs sortants (GLPI, SMTP) configurees par un administrateur.

Refuse toujours les destinations dangereuses : adresses link-local (dont les metadonnees cloud 169.254.169.254),
multicast, non specifiee, et quelques adresses de metadonnees connues hors link-local.
Par defaut (KIKAN_CONNECTEURS_RESEAU_PRIVE=autoriser), les reseaux prives et le bouclage restent permis pour
ne rien casser sur les installations internes (GLPI, relais SMTP local). Avec KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser,
les adresses de bouclage, privees (RFC 1918 / ULA), CGNAT (100.64.0.0/10) et reservees sont egalement rejetees.
Une IPv4 contenue dans une IPv6 (NAT64, 6to4, Teredo...) suit les memes regles que l'IPv4 seule.

Un NOM de serveur est resolu une seule fois et l'adresse validee est epinglee pour la connexion reelle
(resoudre_cible + connecter_epingle), ce qui supprime le risque de DNS rebinding entre le controle et la connexion.
Les appelants qui ne font que controler (probleme_hote) laissent le client relire le nom : une ecriture qu'il pourrait
transformer (%xx, @, espace, port ou URL a la place du nom...) est donc refusee d'emblee.
"""
import ipaddress
import logging
import os
import socket
import unicodedata
import urllib.parse
from collections.abc import Callable

log = logging.getLogger("kikan.netguard")

_REFUS_ECRITURE = "Écriture du nom de serveur non autorisée"

# Metadonnees hors link-local : Alibaba Cloud, Azure (service d'hote), Oracle Cloud, AWS en IPv6.
_EXPLICITES = {ipaddress.ip_address(a) for a in ("100.100.100.200", "168.63.129.16", "192.0.0.192", "fd00:ec2::254")}
_COMPATIBLE, _TRADUITE, _NAT64, _NAT64_LOCAL, _TEREDO, _6TO4 = _FORMES = tuple(ipaddress.ip_network(n) for n in (
    "::/96", "::ffff:0:0:0/96", "64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16"))
# Refusees avec le reseau prive, en plus de is_private et is_reserved dont la liste change selon la version de Python : CGNAT,
# protocoles IETF (IPv4 et IPv6), documentation 3fff::/20, ancien site-local, et toute IPv6 qui contient une IPv4 sauf la forme mappee et le NAT64 public (juges sur la seule IPv4).
_PRIVEES = (*(ipaddress.ip_network(n) for n in ("100.64.0.0/10", "192.0.0.0/24", "2001::/23", "3fff::/20", "fec0::/10")),
            *(f for f in _FORMES if f != _NAT64))


class AdresseInterditeError(ValueError):
    """Destination refusee par la politique de securite reseau."""


def reseau_prive_autorise() -> bool:
    """KIKAN_CONNECTEURS_RESEAU_PRIVE=autoriser|refuser (defaut : autoriser ; valeur inconnue : refuser)."""
    brut = (os.environ.get("KIKAN_CONNECTEURS_RESEAU_PRIVE") or "").strip().lower()
    if not brut or brut == "autoriser":
        return True
    if brut == "refuser":
        return False
    log.warning("KIKAN_CONNECTEURS_RESEAU_PRIVE invalide (%r) : reseau prive refuse par precaution", brut)
    return False


def _ipv4_contenues(ip: ipaddress.IPv6Address) -> list[ipaddress.IPv4Address]:
    """IPv4 que cette IPv6 peut designer : celle du tunnel, ou toutes les places possibles quand le prefixe reel est inconnu."""
    n = int(ip)
    if ip in _COMPATIBLE or ip in _TRADUITE:
        valeurs = [n]
    elif ip in _6TO4:
        valeurs = [n >> 80]
    elif ip in _TEREDO:
        valeurs = [n >> 64, ~n]   # serveur, puis client (bits inverses)
    elif ip in _NAT64_LOCAL:
        # RFC 6052 : place de l'IPv4 pour un prefixe /96, /64, /56 ou /48. Une place vide (0) n'est pas la bonne, sauf si toutes le sont.
        # Une seule place interdite suffit : quelques adresses internes sont donc refusees par prudence, jamais l'inverse.
        places = [n, n >> 24, (n >> 64 & 0xFF) << 24 | n >> 32 & 0xFFFFFF, (n >> 64 & 0xFFFF) << 16 | n >> 40 & 0xFFFF]
        valeurs = [v for v in places if v & 0xFFFFFFFF] or [0]
    else:
        valeurs = []
    return [ipaddress.IPv4Address(v & 0xFFFFFFFF) for v in valeurs]


def _toujours_interdite(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip in _EXPLICITES


def adresse_interdite(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    reseau_prive: bool | None = None,
) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif any(_toujours_interdite(v4) for v4 in _ipv4_contenues(ip)):
            return True
    if _toujours_interdite(ip):
        return True
    autoriser = reseau_prive_autorise() if reseau_prive is None else reseau_prive
    if not autoriser:
        if ip.is_loopback or ip.is_private or ip.is_reserved or any(ip in reseau for reseau in _PRIVEES):
            return True
    return False


def _nettoyer_hote(hote: str) -> str:
    return (hote or "").strip().strip("[]")


def _parser_ip(hote: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(hote.split("%")[0])
    except ValueError:
        return None


def _parser_ip_saisie(hote: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Comme _parser_ip, pour un hote configure ou recu : un % n'y est admis que comme zone d'une IPv6 dont le decodage
    par urllib ne change pas l'adresse."""
    ip = _parser_ip(hote)
    if ip is None or "%" not in hote:
        return ip
    if ip.version == 6 and urllib.parse.unquote(hote).partition("%")[0] == hote.partition("%")[0]:
        return ip
    return None


def _nom_ambigu(nom: str) -> bool:
    """Liste blanche : lettres, chiffres et marques (noms internationaux compris), tiret, point et soulignement."""
    if any(not (c.isalnum() or c in "-._" or unicodedata.category(c).startswith("M")) for c in nom):
        return True
    return nom.endswith(".") and _parser_ip(nom.rstrip(".")) is not None


def probleme_hote(hote: str, *, reseau_prive: bool | None = None) -> str | None:
    """Motif de refus d'un nom de serveur ou d'une adresse IP (None si acceptable ou non resolvable ici)."""
    propre = _nettoyer_hote(hote)
    if not propre:
        return None
    ip = _parser_ip_saisie(propre)
    if ip is not None:
        return "Adresse de serveur non autorisée" if adresse_interdite(ip, reseau_prive=reseau_prive) else None
    if _nom_ambigu(propre):
        return _REFUS_ECRITURE
    try:
        infos = socket.getaddrinfo(propre, None, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        return None  # injoignable : l'erreur de connexion le dira ; ce n'est pas une question de politique
    for info in infos:
        ip_res = _parser_ip(info[4][0])
        if ip_res is not None and adresse_interdite(ip_res, reseau_prive=reseau_prive):
            return "Adresse de serveur non autorisée (le nom pointe vers une adresse réservée)"
    return None


def probleme_url(url: str) -> str | None:
    """probleme_hote pour une URL recue. urlparse coupe le port au premier deux-points et http.client au dernier :
    sans crochets, fd00:ec2::254:443 serait controle comme fd00. Un port illisible est donc un refus."""
    try:
        analyse = urllib.parse.urlparse(url)
        analyse.port  # noqa: B018 (leve ValueError)
    except ValueError:
        return _REFUS_ECRITURE
    return probleme_hote(analyse.hostname or "")


def resoudre_cible(
    hote: str,
    port: int,
    *,
    reseau_prive: bool | None = None,
    socktype: int = socket.SOCK_STREAM,
) -> list[tuple[int, int, int, tuple]]:
    """Resout un nom une seule fois, controle toutes ses adresses et renvoie les cibles socket epinglees.

    Leve AdresseInterditeError si la politique refuse l'adresse, ou socket.gaierror / OSError si la resolution echoue.
    """
    propre = _nettoyer_hote(hote)
    if not propre:
        raise AdresseInterditeError("Adresse de serveur non autorisée")
    proto_defaut = socket.IPPROTO_UDP if socktype == socket.SOCK_DGRAM else socket.IPPROTO_TCP
    ip = _parser_ip_saisie(propre)
    if ip is None and _nom_ambigu(propre):
        raise AdresseInterditeError(_REFUS_ECRITURE)
    if ip is not None:
        if adresse_interdite(ip, reseau_prive=reseau_prive):
            raise AdresseInterditeError("Adresse de serveur non autorisée")
        if ip.version == 6:
            return [(socket.AF_INET6, socktype, proto_defaut, (propre, port, 0, 0))]
        return [(socket.AF_INET, socktype, proto_defaut, (str(ip), port))]

    infos = socket.getaddrinfo(propre, port, type=socktype)
    cibles: list[tuple[int, int, int, tuple]] = []
    for family, stype, proto, _, sockaddr in infos:
        ip_res = _parser_ip(sockaddr[0])
        if ip_res is None:
            continue
        if adresse_interdite(ip_res, reseau_prive=reseau_prive):
            raise AdresseInterditeError("Adresse de serveur non autorisée (le nom pointe vers une adresse réservée)")
        cible_addr = (sockaddr[0], port, *sockaddr[2:]) if len(sockaddr) > 2 else (sockaddr[0], port)
        cibles.append((family, stype, proto, cible_addr))
    if not cibles:
        raise socket.gaierror("Aucune adresse exploitable")
    return cibles


def connecter_epingle(
    cibles: list[tuple[int, int, int, tuple]],
    timeout: float | None = None,
    *,
    echeance: Callable[[], float] | None = None,
) -> socket.socket:
    """Ouvre une socket TCP directement vers l'une des adresses deja resolues et validees (sans re-resolution DNS).

    `timeout` s'applique a chaque adresse tentee. `echeance`, prioritaire, est une fonction
    renvoyant le delai restant avant une echeance globale (levant socket.timeout une fois
    depassee) : chaque adresse tentee recoit le temps restant, pas le delai initial - un nom
    a N adresses muettes dure au plus l'echeance, pas N x timeout. Sans `echeance`, le
    comportement des autres appelants (glpi, mailer, siem) est inchange.
    """
    derniere_erreur: OSError | None = None
    for family, socktype, proto, sockaddr in cibles:
        delai_adresse = echeance() if echeance is not None else timeout
        sock = socket.socket(family, socktype, proto)
        try:
            if delai_adresse is not None:
                sock.settimeout(delai_adresse)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            sock.close()
            derniere_erreur = exc
    if derniere_erreur is not None:
        raise derniere_erreur
    raise OSError("Aucune adresse cible disponible")


def envoyer_udp_epingle(
    cibles: list[tuple[int, int, int, tuple]],
    donnees: bytes,
    timeout: float | None = None,
) -> None:
    """Envoie un datagramme UDP directement vers l'une des adresses deja resolues et validees (sans re-resolution DNS)."""
    derniere_erreur: OSError | None = None
    for family, socktype, proto, sockaddr in cibles:
        sock = socket.socket(family, socktype, proto)
        try:
            if timeout is not None:
                sock.settimeout(timeout)
            sock.sendto(donnees, sockaddr)
            return
        except OSError as exc:
            derniere_erreur = exc
        finally:
            sock.close()
    if derniere_erreur is not None:
        raise derniere_erreur
    raise OSError("Aucune adresse cible disponible")


def echanger_udp_epingle(
    cibles: list[tuple[int, int, int, tuple]],
    donnees: bytes,
    timeout: float,
    taille_max: int = 512,
) -> bytes:
    """Envoie un datagramme UDP a l'une des adresses deja resolues et validees, puis lit la reponse sur le meme socket.

    Le socket UDP est « connecte » a l'adresse epinglee : le noyau ecarte tout datagramme venant d'une autre adresse.
    Une seule reponse est lue, tronquee a taille_max octets. Leve OSError (dont TimeoutError) si aucune adresse ne repond.
    """
    derniere_erreur: OSError | None = None
    for family, socktype, proto, sockaddr in cibles:
        sock = socket.socket(family, socktype, proto)
        try:
            sock.settimeout(timeout)
            sock.connect(sockaddr)
            sock.send(donnees)
            return sock.recv(taille_max)
        except OSError as exc:
            derniere_erreur = exc
        finally:
            sock.close()
    if derniere_erreur is not None:
        raise derniere_erreur
    raise OSError("Aucune adresse cible disponible")
