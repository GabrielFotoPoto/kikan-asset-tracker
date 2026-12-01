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

"""Comparaison sans accents ni casse, identique en Python et en SQL (fonctions pures).

La meme table de correspondance sert des deux cotes : une recherche en base (sql_replier) et une comparaison en memoire
(replier) donnent le meme resultat. Seules les lettres latines accentuees qui se ramenent a une seule lettre sont
concernees (e accent aigu -> e, c cedille -> c...) ; les ligatures (oe, ae) et les lettres sans decomposition restent
telles quelles ici, car translate() en SQL ne remplace qu'un caractere par un caractere. translitterer(), Python seulement,
les developpe (oe, ae, ss...)."""
import unicodedata

from sqlalchemy import func


def _lettre_de_base(c: str) -> str | None:
    base = "".join(x for x in unicodedata.normalize("NFKD", c) if not unicodedata.combining(x))
    return base if len(base) == 1 and base.isascii() and base.isalpha() and base != c else None


_PAIRES = [(c, b) for c in map(chr, range(0xC0, 0x250)) if (b := _lettre_de_base(c))]

# Lettres que NFKD ne decompose pas : ligatures (oe, ae), eszett, o barre, l barre, d barre, i sans point, thorn. Sans cette
# table, un repli par NFKD les supprime ou les garde telles quelles ("Laetitia" ecrit avec la ligature devenait "L-TITIA").
LIGATURES = {
    "\u0153": "oe", "\u0152": "OE", "\u00e6": "ae", "\u00c6": "AE", "\u00df": "ss", "\u1e9e": "SS",
    "\u00f8": "o", "\u00d8": "O", "\u0142": "l", "\u0141": "L", "\u0111": "d", "\u0110": "D",
    "\u0131": "i", "\u00fe": "th", "\u00de": "TH",
}
_TABLE_LIGATURES = str.maketrans(LIGATURES)
ACCENTUEES = "".join(c for c, _ in _PAIRES)
SANS_ACCENT = "".join(b for _, b in _PAIRES)
_TABLE = str.maketrans(ACCENTUEES, SANS_ACCENT)


def translitterer(texte: str | None) -> str:
    """Texte sans accents ni ligatures, casse conservee : ligatures developpees (table LIGATURES), puis signes diacritiques
    retires par NFKD. Pour les noms de fichiers, acronymes, identifiants et cles de comparaison calculees en Python."""
    t = (texte or "").translate(_TABLE_LIGATURES)
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def replier(texte: str | None) -> str:
    """Cle de comparaison : accents retires, minuscules, espaces de bord retires."""
    return (texte or "").translate(_TABLE).lower().strip()


def sql_replier(expression):
    """Equivalent SQL de replier (sans le retrait des espaces) : lower(translate(expression, accentuees, sans accent))."""
    return func.lower(func.translate(expression, ACCENTUEES, SANS_ACCENT))


def echapper_like(texte: str, escape: str = "!") -> str:
    """Echappe les jokers LIKE (% et _) et le caractere d'echappement lui-meme pour une recherche litterale."""
    return texte.replace(escape, escape + escape).replace("%", escape + "%").replace("_", escape + "_")
