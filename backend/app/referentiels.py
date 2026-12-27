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

"""Referentiels en lecture pour l'API /v1 (lot 0b-1) : valeurs actives autorisees, avec une version et un ETag.

Une brique (ou un assistant) lit la liste avant d'ecrire, puis la relit avec If-None-Match : 304 tant qu'elle n'a pas change.
La version est l'empreinte du contenu renvoye : elle change a chaque modification de la liste (ajout, renommage,
desactivation, ordre) sans colonne de date ni migration, et elle differe d'un perimetre a l'autre pour les entites.
Aucune donnee personnelle : des noms de listes de parametrage et des codes d'entite seulement.
Postes (lot 0b-2) : liste fermee ; ses alias regroupent les autres noms du poste et ses anciens codes.
"""
import hashlib
import json
import unicodedata
from typing import TYPE_CHECKING

from sqlmodel import Session, select

from . import postes
from .models import AssetType, BesoinCategorie, Entite, Poste, Service, TicketNature

if TYPE_CHECKING:   # annotation seulement : scope importe la configuration (secret), inutile aux tests unitaires
    from .scope import Scope

TYPES = ("services", "types-materiel", "categories-besoin", "natures-ticket", "entites", "postes")
TYPES_COMPLETS = ("services", "types-materiel", "categories-besoin", "postes")
MAX_LIBELLE = 100       # longueur maximale d'une valeur de liste souple (catalogs.MAX_NAME)
LONGUEUR_VERSION = 20   # caracteres hexadecimaux (80 bits) : largement assez pour distinguer deux etats d'une liste


def element(code: str, libelle: str, alias: list[str] | None = None, gammes: list[str] | None = None) -> dict:
    """Element du contrat : code a renvoyer tel quel dans les ecritures, libelle a afficher, autres graphies (postes seulement),
    gammes proposees (categories de besoin seulement)."""
    return {"code": code, "libelle": libelle, "alias": list(alias or []), "gammes": list(gammes or [])}


def element_complet(item_id: int, code: str, libelle: str, actif: bool, utilise: int,
                    alias: list[str] | None = None, gammes: list[str] | None = None) -> dict:
    """Element complet (#759) : ajoute id, actif et utilise pour le parametrage global (informatique)."""
    return {"id": item_id, "code": code, "libelle": libelle, "actif": actif, "utilise": utilise,
            "alias": list(alias or []), "gammes": list(gammes or [])}


def par_nom(rows) -> list[dict]:
    """Listes souples (services, types, categories) : le nom sert de code ; ordre des menus (alphabetique, sans casse)."""
    return [element(r.nom, r.nom) for r in sorted(rows, key=lambda r: (r.nom.lower(), r.nom))]


def version_liste(type_: str, elements: list[dict], *, complet: bool = False) -> str:
    """Empreinte stable du contenu (type et elements, dans l'ordre renvoye)."""
    charge = {"type": type_, "elements": elements}
    if complet:
        charge["complet"] = True
    contenu = json.dumps(charge, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(contenu.encode("utf-8")).hexdigest()[:LONGUEUR_VERSION]


def libelle_acceptable(valeur: str | None) -> bool:
    """Valeur qu'une liste peut contenir : non vide, 100 caracteres au plus, sans caractere de controle (NUL, retour a la ligne...).

    Une valeur refusee ici ne peut jamais etre dans un referentiel : en mode strict, on la refuse sans interroger la base."""
    texte = valeur.strip() if isinstance(valeur, str) else ""
    return bool(texte) and len(texte) <= MAX_LIBELLE and not any(unicodedata.category(c) == "Cc" for c in texte)


def etag(version: str) -> str:
    return f'"{version}"'


def etag_correspond(if_none_match: str | None, etag_courant: str) -> bool:
    """Vrai si l'en-tete If-None-Match designe l'etat courant (liste d'ETags, forme faible W/ ou *)."""
    for valeur in (if_none_match or "").split(","):
        valeur = valeur.strip()
        if valeur.startswith("W/"):
            valeur = valeur[2:]
        if valeur and (valeur == "*" or valeur == etag_courant):
            return True
    return False


def lister(session: Session, type_: str, scope: "Scope") -> list[dict] | None:
    """Elements actifs du referentiel, ou None si le type est inconnu. Entites : celles du perimetre seulement."""
    if type_ == "services":
        return par_nom(session.exec(select(Service).where(Service.actif == True)).all())  # noqa: E712
    if type_ == "types-materiel":
        return par_nom(session.exec(select(AssetType).where(AssetType.actif == True)).all())  # noqa: E712
    if type_ == "categories-besoin":
        rows = session.exec(select(BesoinCategorie).where(BesoinCategorie.actif == True)).all()  # noqa: E712
        return [element(c.nom, c.nom, gammes=c.gammes) for c in sorted(rows, key=lambda c: (c.nom.lower(), c.nom))]
    if type_ == "natures-ticket":
        rows = session.exec(select(TicketNature).where(TicketNature.actif == True)  # noqa: E712
                            .order_by(TicketNature.ordre, TicketNature.id)).all()
        return [element(n.code, n.libelle) for n in rows]
    if type_ == "entites":
        rows = session.exec(select(Entite).where(Entite.actif == True).order_by(Entite.code)).all()  # noqa: E712
        return [element(e.code, e.nom) for e in rows if scope.allows(e.id)]
    if type_ == "postes":
        return [element(p.code, p.libelle, p.alias) for p in postes.actifs(session)]
    return None


def lister_complet(session: Session, type_: str) -> list[dict] | None:
    """Tous les elements (actifs et desactives) avec id, actif et utilise, ou None si le type ne le supporte pas."""
    from . import parametrage_service

    if type_ == "services":
        usages = parametrage_service.usages_liste(session, "services")
        rows = sorted(session.exec(select(Service)).all(), key=lambda r: (r.nom.lower(), r.nom))
        return [element_complet(r.id, r.nom, r.nom, r.actif, usages.get(r.nom.lower(), 0)) for r in rows]
    if type_ == "types-materiel":
        usages = parametrage_service.usages_liste(session, "types")
        rows = sorted(session.exec(select(AssetType)).all(), key=lambda r: (r.nom.lower(), r.nom))
        return [element_complet(r.id, r.nom, r.nom, r.actif, usages.get(r.nom.lower(), 0)) for r in rows]
    if type_ == "categories-besoin":
        usages = parametrage_service.usages_liste(session, "categories-besoin")
        rows = sorted(session.exec(select(BesoinCategorie)).all(), key=lambda c: (c.nom.lower(), c.nom))
        return [element_complet(c.id, c.nom, c.nom, c.actif, usages.get(c.nom.lower(), 0), gammes=c.gammes)
                for c in rows]
    if type_ == "postes":
        compte = postes.salaries_par_code(session)
        rows = sorted(session.exec(select(Poste)).all(), key=lambda p: (postes.cle(p.libelle), p.code))
        return [element_complet(p.id, p.code, p.libelle, p.actif, compte.get(p.code, 0), alias=p.alias) for p in rows]
    return None
