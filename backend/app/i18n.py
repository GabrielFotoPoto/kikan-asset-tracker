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

"""Socle i18n du serveur (issue #539, lot L3) : textes des mails et des PDF dans la langue de l'instance (fr ou en).

Dictionnaires Python sans dependance (paquet textes : une cle = "domaine.element", un module par domaine et par langue).
tr(cle, langue, **params) : texte de la langue demandee, sinon du francais, sinon la cle (jamais d'exception ni de cle brute
tant que le francais existe). Les parametres {nom} sont remplaces sans eval ni format() (pas d'acces aux attributs) ; la
sortie n'est pas echappee : l'appelant passe echappement=... selon la destination (xml.sax.saxutils.escape pour un paragraphe
ReportLab, rien pour un mail en texte brut)."""
import re
from collections.abc import Callable, Mapping

from sqlmodel import Session

from .langue import LANGUE_DEFAUT, LANGUES, langue_instance
from .textes import en, fr

DICTIONNAIRES: dict[str, Mapping[str, str]] = {"fr": fr.TEXTES, "en": en.TEXTES}
_PARAMETRE = re.compile(r"\{(\w+)\}")


def _lire(dictionnaire: Mapping[str, str], cle: str) -> str | None:
    texte = dictionnaire.get(cle)
    return texte if isinstance(texte, str) and texte else None


def tr(cle: str, langue: str, /, *, echappement: Callable[[str], str] | None = None, **params) -> str:
    """Langue hors liste blanche : francais. Cle absente de la langue : texte francais, puis la cle (oubli de developpeur,
    signale par le test de parite)."""
    langue = langue if langue in LANGUES else LANGUE_DEFAUT
    texte = _lire(DICTIONNAIRES[langue], cle) or _lire(DICTIONNAIRES[LANGUE_DEFAUT], cle) or cle

    def remplacer(trouve: re.Match) -> str:
        nom = trouve.group(1)
        if nom not in params:
            return trouve.group(0)
        valeur = str(params[nom])
        return echappement(valeur) if echappement else valeur

    return _PARAMETRE.sub(remplacer, texte)


def _categorie_pluriel(langue: str, n: int) -> str:
    """Francais : 0 et 1 au singulier ; anglais : seul 1 (comme Intl.PluralRules cote interface)."""
    singulier = abs(n) < 2 if langue == "fr" else n == 1
    return "one" if singulier else "other"


def trn(cle: str, n: int, langue: str, /, **params) -> str:
    """Pluriel : cle.one ou cle.other selon la langue ; {n} est fourni."""
    langue = langue if langue in LANGUES else LANGUE_DEFAUT
    return tr(f"{cle}.{_categorie_pluriel(langue, n)}", langue, n=n, **params)


def tr_instance(session: Session, cle: str, **params) -> str:
    """Texte dans la langue de l'instance, lue en base (reglage d'administration)."""
    return tr(cle, langue_instance(session), **params)
