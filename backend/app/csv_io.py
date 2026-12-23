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

"""Encodage des fichiers CSV echanges avec les tableurs (fonctions pures, sans dependance a l'application).

Lecture : Excel enregistre un CSV en UTF-8 avec BOM (« CSV UTF-8 ») ou en Windows-1252 (« CSV (separateur : point-virgule) »
sous Windows en francais). Un seul decodage pour tous les imports, qui ne remplace jamais un caractere par U+FFFD en silence.
Ecriture : UTF-8 avec BOM et separateur point-virgule, ce qu'Excel en francais ouvre directement avec les accents.
"""
import codecs
import csv
import io
import re
from collections.abc import Iterable

UTF8 = "UTF-8"
WINDOWS_1252 = "Windows-1252"
MENTION_WINDOWS_1252 = ("Fichier lu en Windows-1252 (il n'est pas en UTF-8) : vérifiez les accents dans la simulation. "
                        "Pour éviter toute ambiguïté, enregistrez-le depuis Excel au format CSV UTF-8.")


class EncodageIllisible(ValueError):
    """Le fichier n'est ni en UTF-8 ni en Windows-1252 : il est refuse plutot que lu avec des caracteres remplaces."""


def decoder_csv(raw: bytes) -> tuple[str, str]:
    """(texte, encodage) d'un fichier CSV : UTF-8 avec BOM (retire), sinon UTF-8 strict, sinon Windows-1252 strict.

    Un fichier qui commence par le BOM UTF-8 se declare UTF-8 : s'il ne l'est pas ensuite, il est refuse (pas de repli).
    Windows-1252 n'est essaye qu'en dernier : un texte UTF-8 valide n'est jamais relu comme Windows-1252."""
    if raw.startswith(codecs.BOM_UTF8):
        try:
            return raw[len(codecs.BOM_UTF8):].decode("utf-8"), UTF8
        except UnicodeDecodeError as exc:
            raise EncodageIllisible(f"fichier marqué UTF-8 (BOM) mais invalide à l'octet {exc.start + len(codecs.BOM_UTF8)}") from exc
    try:
        return raw.decode("utf-8"), UTF8
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252"), WINDOWS_1252
    except UnicodeDecodeError as exc:
        raise EncodageIllisible(f"encodage non reconnu (ni UTF-8 ni Windows-1252, octet {exc.start}) : "
                                "enregistrez le fichier depuis Excel au format CSV UTF-8") from exc


def mention_encodage(encodage: str) -> str | None:
    """Remarque a afficher dans le rapport d'import, ou None quand le fichier est en UTF-8."""
    return MENTION_WINDOWS_1252 if encodage == WINDOWS_1252 else None


# Texte qu'un tableur peut prendre pour une formule : = + - @, meme derriere des espaces, des sauts de ligne ou la marque
# invisible U+FEFF ; ou commencant par une tabulation ou un retour a la ligne. scripts/export_hyperv.ps1 ajoute en plus une
# apostrophe a un texte qui commence deja par des apostrophes suivies de cela ('=x devient ''=x) ; le serveur le laisse tel quel.
_FORMULE = re.compile(r"[\s\ufeff]*[=+\-@]|[\t\r\n]")
# Apostrophe de protection a retirer a l'import : celle de cellule_sure comme celle du script. Une valeur qui commencait
# vraiment par '= et vient d'un export du serveur perd donc son apostrophe ; un nouvel export la neutralise.
_PROTECTION = re.compile(r"'(?='*(?:" + _FORMULE.pattern + r"))")


def cellule_sure(valeur) -> str:
    """Cellule de texte d'un export CSV : une apostrophe devant ce qu'un tableur pourrait executer."""
    texte = "" if valeur is None else str(valeur)
    return "'" + texte if _FORMULE.match(texte) else texte


def sans_protection(valeur: str) -> str:
    """Cellule lue d'un CSV : retire l'apostrophe ajoutee contre les formules ; une autre apostrophe est gardee."""
    return valeur[1:] if _PROTECTION.match(valeur) else valeur


def ecrire_csv(lignes: Iterable[Iterable]) -> bytes:
    """Export CSV pour Excel : UTF-8 avec BOM, separateur point-virgule, fins de ligne CRLF.

    Les cellules sont ecrites telles quelles : la neutralisation des formules (cellule_sure) reste a l'appelant, qui sait
    quelles colonnes sont des nombres."""
    buf = io.StringIO()
    csv.writer(buf, delimiter=";").writerows(lignes)
    return codecs.BOM_UTF8 + buf.getvalue().encode("utf-8")
