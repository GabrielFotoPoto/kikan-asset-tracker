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

"""Hebergement d'un jeton d'API (local ou externe) et adresses IP autorisees (lot 1e).

Fonctions pures, testees sans base (backend/tests/test_jetons_reseau.py). Un jeton "local" est celui de la brique d'IA
hebergee par l'organisation : il n'est accepte que depuis les adresses de sa liste (obligatoire). Un jeton "externe" (le
defaut, le plus protecteur pour les futures actions qui produisent un secret) peut aussi avoir une liste : il est alors
refuse hors liste. L'adresse du client est celle que determine auth.client_ip (X-Real-IP pose par le nginx de Kikan,
accepte seulement d'un proxy de confiance) : jamais un en-tete fourni par le client.
"""
import ipaddress

LOCAL = "local"
EXTERNE = "externe"
HEBERGEMENTS = (LOCAL, EXTERNE)
MAX_RESEAUX = 20
# Un jeton se lie a un serveur, pas a un reseau entier : au plus un /16 en IPv4 et un /48 en IPv6.
PREFIXE_MIN = {4: 16, 6: 48}

LOCAL_SANS_IP = "Un jeton local exige au moins une adresse IP ou un réseau (serveur d'IA de l'organisation)"
RESEAU_INVALIDE = "Adresse IP ou réseau invalide (exemples : 10.0.0.12, 10.0.0.0/28, fd00::12)"
RESEAU_TROP_LARGE = "Réseau trop large : au plus un /16 en IPv4 et un /48 en IPv6"
TROP_DE_RESEAUX = f"Au plus {MAX_RESEAUX} adresses ou réseaux"
ELARGISSEMENT = ("Ce changement élargirait l'accès du jeton (repasser en externe, ajouter ou élargir une adresse) : "
                 "créez un nouveau jeton")

Reseau = ipaddress.IPv4Network | ipaddress.IPv6Network


def _reseau(texte: str) -> Reseau:
    try:
        reseau = ipaddress.ip_network(texte.strip(), strict=False)
    except ValueError:
        raise ValueError(RESEAU_INVALIDE) from None
    if reseau.prefixlen < PREFIXE_MIN[reseau.version]:
        raise ValueError(RESEAU_TROP_LARGE)
    return reseau


def analyser_reseaux(entrees) -> tuple[str, ...]:
    """Liste normalisee (forme CIDR canonique, sans doublon, triee) ; ValueError au message fixe si une entree est invalide.
    Accepte une liste ou un texte separe par des virgules, des espaces ou des retours a la ligne."""
    if entrees is None:
        return ()
    if isinstance(entrees, str):
        entrees = entrees.replace(",", " ").split()
    reseaux = {_reseau(e) for e in entrees if str(e).strip()}
    if len(reseaux) > MAX_RESEAUX:
        raise ValueError(TROP_DE_RESEAUX)
    return tuple(str(r) for r in sorted(reseaux, key=lambda r: (r.version, r)))


def lire(stockees: str | None) -> tuple[Reseau, ...]:
    """Reseaux enregistres sur le jeton (texte separe par des virgules) ; une entree illisible est ignoree, et une liste
    qui devient vide reste traitee comme restreinte par controle_acces (refus par defaut)."""
    reseaux = []
    for texte in (stockees or "").split(","):
        try:
            reseaux.append(ipaddress.ip_network(texte.strip(), strict=False))
        except ValueError:
            continue
    return tuple(reseaux)


def stocker(reseaux: tuple[str, ...]) -> str | None:
    return ",".join(reseaux) or None


def _adresse(ip: str | None):
    try:
        adresse = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return None
    if adresse.version == 6 and adresse.ipv4_mapped is not None:   # ::ffff:10.0.0.12 = 10.0.0.12
        return adresse.ipv4_mapped
    return adresse


def ip_autorisee(ip: str | None, reseaux) -> bool:
    adresse = _adresse(ip)
    return adresse is not None and any(adresse.version == r.version and adresse in r for r in reseaux)


def acces_reseau_autorise(hebergement: str, stockees: str | None, ip: str | None) -> bool:
    """Controle a l'authentification : un jeton local exige une liste et une adresse de la liste ; un jeton externe avec
    une liste aussi ; un jeton externe sans liste passe (comportement d'avant). Refus par defaut sur une valeur inconnue."""
    if hebergement not in HEBERGEMENTS:
        return False
    if hebergement == EXTERNE and not stockees:
        return True
    return ip_autorisee(ip, lire(stockees))


def jeton_est_local(jeton, ip: str | None) -> bool:
    """Pour les futures routes qui produisent un secret : vrai seulement pour un jeton local, actif, appele depuis une
    adresse de sa liste. Toute autre situation (externe, liste vide, adresse inconnue ou hors liste) : faux."""
    return (getattr(jeton, "hebergement", None) == LOCAL and bool(getattr(jeton, "actif", False))
            and bool(jeton.ips_autorisees) and ip_autorisee(ip, lire(jeton.ips_autorisees)))


def verifier_creation(hebergement: str, reseaux: tuple[str, ...]) -> None:
    if hebergement not in HEBERGEMENTS:
        raise ValueError("Hébergement inconnu")
    if hebergement == LOCAL and not reseaux:
        raise ValueError(LOCAL_SANS_IP)


def _inclus(nouveau: Reseau, anciens) -> bool:
    return any(nouveau.version == a.version and nouveau.subnet_of(a) for a in anciens)


def est_restriction(avant: tuple[str, str | None], apres: tuple[str, tuple[str, ...]]) -> bool:
    """Vrai si le nouvel etat n'ouvre rien que l'ancien n'ouvrait pas : externe -> local permis, jamais l'inverse ; une
    liste existante ne peut que perdre des adresses ou se resserrer (chaque nouveau reseau inclus dans un ancien) ; une
    liste absente peut etre posee. Une liste ne redevient jamais vide."""
    heb_avant, stockees = avant
    heb_apres, reseaux = apres
    if heb_avant == LOCAL and heb_apres != LOCAL:
        return False
    anciens = lire(stockees)
    if not stockees:
        return heb_apres == EXTERNE or bool(reseaux)
    if not reseaux:
        return False
    return all(_inclus(ipaddress.ip_network(r), anciens) for r in reseaux)


def libelle(hebergement: str, stockees: str | None) -> str:
    """Pour le journal d'audit : adresses de serveurs (pas de personne)."""
    return f"{hebergement}" + (f" [{stockees}]" if stockees else "")
