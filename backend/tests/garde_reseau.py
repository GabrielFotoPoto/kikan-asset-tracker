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

"""Garde des tests unitaires : aucune connexion hors boucle locale, hors services de la pile de test.

Limites : ne voit ni les sous-processus ni les clients reseau ecrits en C (libpq).
"""
import asyncio
import functools
import ipaddress
import os
import socket
import sys

SERVICES_DE_TEST = ("localhost", "db", "api", "api2", "web", "converter", "mailpit")

# (test en cours, destination) de chaque refus : un code qui avale l'OSError laisse quand meme une trace.
REFUS: list[tuple[str, str]] = []


class ConnexionExterneRefusee(OSError):
    pass


def _adresse_ip(hote: str):
    try:
        return ipaddress.ip_address(hote)
    except ValueError:
        return None


@functools.lru_cache(maxsize=None)
def _ips_des_services() -> frozenset[str]:
    ips = set()
    for nom in SERVICES_DE_TEST:
        try:
            ips.update(info[4][0] for info in socket.getaddrinfo(nom, None))
        except OSError:
            pass
    return frozenset(ips)


def connexion_autorisee(hote: str) -> bool:
    ip = _adresse_ip(hote)
    if ip is None:
        return hote in SERVICES_DE_TEST or hote == ""
    return ip.is_loopback or ip.is_unspecified or hote in _ips_des_services()


def _resolution_autorisee(hote: str) -> bool:
    # Une adresse ecrite en chiffres ne provoque aucune requete DNS : c'est la connexion qui est controlee.
    return _adresse_ip(hote) is not None or connexion_autorisee(hote)


def _refuser(hote: str) -> None:
    REFUS.append((os.environ.get("PYTEST_CURRENT_TEST", "collecte"), hote))
    raise ConnexionExterneRefusee(
        f"garde reseau des tests : connexion vers {hote!r} refusee (boucle locale ou services "
        f"{', '.join(SERVICES_DE_TEST)} seulement)"
    )


def _texte(hote) -> str:
    return hote.decode("ascii", "replace") if isinstance(hote, bytes) else str(hote or "")


def _controler_destination(adresse) -> None:
    # Les sockets Unix (chemin en texte) restent locales ; None = socket deja connectee.
    if isinstance(adresse, tuple) and not connexion_autorisee(_texte(adresse[0])):
        _refuser(_texte(adresse[0]))


def _crochet_audit(evenement: str, arguments: tuple) -> None:
    if evenement in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        _controler_destination(arguments[1])
    elif evenement in ("socket.getaddrinfo", "socket.gethostbyname"):
        hote = _texte(arguments[0])
        if not _resolution_autorisee(hote):
            _refuser(hote)


def _garder_asyncio_windows() -> None:
    # La boucle par defaut de Windows se connecte par ConnectEx, qui ne declenche pas "socket.connect".
    from asyncio import windows_events
    connecter = windows_events.IocpProactor.connect

    def connecter_garde(proacteur, connexion, adresse):
        _controler_destination(adresse)
        return connecter(proacteur, connexion, adresse)

    windows_events.IocpProactor.connect = connecter_garde


def installer() -> None:
    sys.addaudithook(_crochet_audit)
    if sys.platform == "win32":
        _garder_asyncio_windows()
