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

"""Noms de fichiers servis et recus : en-tete Content-Disposition avec repli ASCII et nom exact en UTF-8 (RFC 6266, RFC 8187),
et nom d'affichage d'une piece jointe deposee (lettres et chiffres de toute ecriture conserves, le reste remplace)."""
import re
import unicodedata
from urllib.parse import quote

from .accents import translitterer

_REPLI_INTERDIT = re.compile(r"[^A-Za-z0-9._ ()-]+")
_GARDES = "._- "


def content_disposition(nom: str, disposition: str = "attachment") -> str:
    """En-tete pour servir `nom`. Toujours en ASCII (Starlette encode les en-tetes en latin-1 : un "EUR" ou une espace fine
    provoquaient une erreur 500) : filename="..." porte un repli translittere, filename*=UTF-8''... le nom exact, lu par les
    navigateurs et par frontend/src/fichiers.js (nomServi)."""
    repli = _REPLI_INTERDIT.sub("_", translitterer(nom)).strip(" .") or "telechargement"
    entete = f'{disposition}; filename="{repli}"'
    if repli != nom:
        entete += "; filename*=UTF-8''" + quote(nom, safe="")
    return entete


def _caractere_garde(c: str) -> bool:
    return c in _GARDES or unicodedata.category(c)[0] in "LN"


def nom_affichage_sur(nom: str) -> str:
    """Nom deja reduit a son dernier element : forme NFC, lettres et chiffres de toute ecriture gardes (accents compris), tout
    autre caractere (controle, inversion de sens d'ecriture, guillemet, symbole) remplace par un seul "_" par sequence."""
    sortie, precedent_remplace = [], False
    for c in unicodedata.normalize("NFC", nom):
        if _caractere_garde(c):
            sortie.append(c)
            precedent_remplace = False
        elif not precedent_remplace:
            sortie.append("_")
            precedent_remplace = True
    return "".join(sortie)
