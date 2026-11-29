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

"""Helpers de parsing CSV pour l'import (reprise de l'existant) et regles de perimetre de l'import (fonctions pures)."""
import csv
import io
from collections.abc import Iterable
from datetime import date
from typing import Protocol


class Portee(Protocol):
    """Ce que l'import utilise de app.scope.Scope (non importe ici : app.scope charge l'authentification)."""
    globale: bool

    def allows(self, entite_id: int | None) -> bool: ...


def decode_text(raw: bytes) -> tuple[str, str]:
    """UTF-8 (BOM gere) en priorite, sinon Windows-1252 (export Excel francais)."""
    try:
        return raw.decode("utf-8-sig"), "UTF-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), "Windows-1252"


def read_csv(raw: bytes) -> tuple[list[dict], list[str], dict]:
    """Lignes (dict), en-tetes nettoyes et informations de lecture (encodage, separateur)."""
    if b"\x00" in raw[:4096]:
        raise ValueError("fichier binaire, un CSV (texte) est attendu")
    text, encoding = decode_text(raw)
    first = next((ligne for ligne in text.splitlines() if ligne.strip()), "")
    delim = ";" if first.count(";") >= first.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    headers = [(h or "").strip() for h in (reader.fieldnames or [])]
    rows = []
    for raw_row in reader:
        rows.append({(k or "").strip(): (v.strip() if isinstance(v, str) else v)
                     for k, v in raw_row.items() if k is not None})
    return rows, headers, {"encodage": encoding, "separateur": delim}


def read_rows(raw: bytes) -> tuple[list[dict], str]:
    """Compatibilite : lignes et separateur."""
    rows, _, info = read_csv(raw)
    return rows, info["separateur"]


def as_bool(value, default: bool = True) -> bool:
    if value is None or value == "":
        return default
    return str(value).strip().lower() in ("oui", "yes", "true", "1", "vrai", "o")


def as_date(value):
    value = (value or "").strip()
    if not value:
        return None
    return date.fromisoformat(value)  # leve ValueError si invalide


def as_str(value):
    value = (value or "").strip()
    return value or None


def refus_entite(portee: Portee, code: str | None, entite_id: int | None) -> str | None:
    """Motif de refus d'une ligne d'import selon son entite (colonne code_entite), ou None si la ligne est acceptee.

    La ligne nomme elle-meme son entite : hors du perimetre du compte, elle est refusee avec un motif explicite (comme le 403
    de scope.require_in_scope). Sans entite, la donnee ne serait visible que des comptes globaux : seul un compte global peut
    la creer."""
    if code and entite_id is None:
        return f"entite inconnue: {code}"
    if portee.allows(entite_id):
        return None
    if code:
        return f"entite hors de votre perimetre: {code}"
    return "code_entite obligatoire: une entite de votre perimetre est requise"


REFUS_ENTITE_PORTEE_LIMITEE = "creation d'entite reservee aux comptes a portee globale"


def refus_creation_entite(portee: Portee) -> str | None:
    """Motif de refus d'une ligne de l'import des entites, ou None si la ligne peut etre traitee.

    Creer une entite elargit le referentiel commun a toutes les entites : seul un compte global le peut, comme la creation
    d'une entite a l'ecran. Le refus est le meme pour chaque ligne et passe avant la recherche du code : un compte limite
    n'apprend pas si une entite hors de son perimetre existe deja."""
    return None if portee.globale else REFUS_ENTITE_PORTEE_LIMITEE


def contient_hors_perimetre(portee: Portee, entites: Iterable[int | None]) -> bool:
    """Vrai si une des entites (celle de chaque element d'un lot) est hors du perimetre ; un element sans entite l'est
    pour un compte limite."""
    return not portee.globale and any(not portee.allows(e) for e in entites)
