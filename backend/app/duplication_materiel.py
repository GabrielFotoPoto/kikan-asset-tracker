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

"""Duplication d'un materiel en N exemplaires (issue #554, maquette validee : un exemplaire par ligne, tout ou rien).

Copie du modele : type, marque, modele, date d'achat, fin de garantie, entite ; statut "stock" ; notes seulement si demande
(une note peut citer une personne : RGPD). Jamais copies, car propres a chaque exemplaire ou a son historique : numero de
serie, identifiant interne (saisis par ligne), identifiant externe, echeance de renouvellement, affectation, historique,
tickets. La regle de saisie #268 reste celle de regles_materiel : le type (porte par le modele) et un numero de serie ou
un identifiant interne par ligne. Rien n'est cree tant qu'une ligne est invalide.

Module pur (aucune route) : l'ecran (routers/assets_duplication.py) et /v1 (routers/api_v1.py) l'appellent tous deux.
"""
from collections.abc import Callable
import hashlib
import json

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_
from sqlmodel import Session, select

from .models import Asset, AssetStatus

MAX_EXEMPLAIRES = 50
LIGNE_VIDE = "Saisissez un n° de série ou un id interne."
DEJA_UTILISE = "Déjà utilisé."
SOURCE_SANS_TYPE = "Ce matériel n'a pas de type : complétez-le avant de le dupliquer."


class ExemplaireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    numero_serie: str | None = Field(default=None, max_length=100)
    identifiant_interne: str | None = Field(default=None, max_length=100)


class DuplicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exemplaires: list[ExemplaireIn] = Field(min_length=1, max_length=MAX_EXEMPLAIRES,
                                            description="Un element par exemplaire a creer (1 a 50)")
    copier_notes: bool = Field(default=False, description="Copier aussi les notes du modele (faux par defaut : RGPD)")


class ExemplaireCree(BaseModel):
    id: int
    numero_serie: str | None = None
    identifiant_interne: str | None = None


class DuplicationOut(BaseModel):
    crees: list[ExemplaireCree]


class LignesInvalides(Exception):
    """Une ou plusieurs lignes refusees : rien n'a ete cree.  : [{ligne, champ, erreur}], ligne numerotee depuis 1."""

    def __init__(self, lignes: list[dict]):
        super().__init__(f"{len(lignes)} ligne(s) à corriger")
        self.lignes = lignes


class ErreurLignes(BaseModel):
    detail: str
    lignes: list[dict] = Field(description="Une entree par ligne refusee : ligne (depuis 1), champ, erreur")


def refus_lignes(exc: LignesInvalides) -> JSONResponse:
    """Reponse 422 commune a l'ecran et a /v1 : rien n'est cree, chaque ligne refusee est motivee."""
    n = len(exc.lignes)
    detail = f"{n} ligne{'s' if n > 1 else ''} à corriger : rien n'est créé tant que toutes les lignes ne sont pas valides."
    return JSONResponse(status_code=422, content={"detail": detail, "lignes": exc.lignes})


def _propre(valeur: str | None) -> str | None:
    valeur = (valeur or "").strip()
    return valeur or None


def controler_lignes(lignes: list[tuple[str | None, str | None]],
                     pris: Callable[[str, str], str | None]) -> list[dict]:
    """Erreurs par ligne ; liste vide : toutes les lignes sont valides.

    `pris(champ, valeur_en_minuscules)` renvoie None si la valeur est libre, sinon ce qui l'utilise ("" si on ne peut
    pas le nommer). Les index uniques de la base sont insensibles a la casse : les doublons de la saisie le sont aussi."""
    erreurs: list[dict] = []
    vues: dict[tuple[str, str], int] = {}
    for rang, (numero_serie, identifiant_interne) in enumerate(lignes, start=1):
        if not numero_serie and not identifiant_interne:
            erreurs.append({"ligne": rang, "champ": "numero_serie", "erreur": LIGNE_VIDE})
            continue
        for champ, valeur in (("numero_serie", numero_serie), ("identifiant_interne", identifiant_interne)):
            if not valeur:
                continue
            cle = (champ, valeur.lower())
            if cle in vues:
                erreurs.append({"ligne": rang, "champ": champ, "erreur": f"Déjà saisi à la ligne {vues[cle]}."})
                continue
            vues[cle] = rang
            utilise_par = pris(champ, valeur.lower())
            if utilise_par is not None:
                erreurs.append({"ligne": rang, "champ": champ,
                                "erreur": f"Déjà utilisé par {utilise_par}." if utilise_par else DEJA_UTILISE})
    return erreurs


def _preneurs(session: Session, lignes: list[tuple[str | None, str | None]],
              permet: Callable[[int | None], bool], *, nommer_detenteur: bool = True) -> Callable[[str, str], str | None]:
    """Assets qui portent deja l'un des numeros de serie ou identifiants internes saisis (une requete pour tout le lot).
    Hors perimetre du compte (ou sans droit de lecture materiel), le detenteur n'est pas nomme : la valeur saisie est seule
    revelee comme prise."""
    series = {s.lower() for s, _ in lignes if s}
    internes = {i.lower() for _, i in lignes if i}
    conditions = []
    if series:
        conditions.append(func.lower(Asset.numero_serie).in_(series))
    if internes:
        conditions.append(func.lower(Asset.identifiant_interne).in_(internes))
    if not conditions:
        return lambda champ, valeur: None
    existants: dict[tuple[str, str], str] = {}
    for actif in session.exec(select(Asset).where(or_(*conditions))).all():
        nom = (actif.identifiant_interne or f"matériel n° {actif.id}") if (nommer_detenteur and permet(actif.entite_id)) else ""
        if actif.numero_serie:
            existants[("numero_serie", actif.numero_serie.lower())] = nom
        if actif.identifiant_interne:
            existants[("identifiant_interne", actif.identifiant_interne.lower())] = nom
    return lambda champ, valeur: existants.get((champ, valeur))


def empreinte_modele(modele: Asset) -> str:
    """Empreinte SHA-256 des champs copies du materiel modele : reverifiee sous verrou FOR KEY SHARE au clic."""
    canon = json.dumps({
        "id": modele.id,
        "type": modele.type,
        "marque": modele.marque,
        "modele": modele.modele,
        "date_achat": modele.date_achat.isoformat() if modele.date_achat else None,
        "fin_garantie": modele.fin_garantie.isoformat() if modele.fin_garantie else None,
        "entite_id": modele.entite_id,
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def verifier_duplication(session: Session, modele: Asset, data: DuplicationIn, *, permet: Callable[[int | None], bool],
                         nommer_detenteur: bool = True) -> list[tuple[str | None, str | None]]:
    """Valide le modele et toutes les lignes sans rien ecrire : retourne les couples (numero_serie, identifiant_interne)."""
    if not _propre(modele.type):
        raise HTTPException(409, SOURCE_SANS_TYPE)
    lignes = [(_propre(e.numero_serie), _propre(e.identifiant_interne)) for e in data.exemplaires]
    erreurs = controler_lignes(lignes, _preneurs(session, lignes, permet, nommer_detenteur=nommer_detenteur))
    if erreurs:
        raise LignesInvalides(erreurs)
    return lignes


def dupliquer(session: Session, modele: Asset, data: DuplicationIn, *, permet: Callable[[int | None], bool],
              source: str, nommer_detenteur: bool = True) -> list[Asset]:
    """Cree les exemplaires dans la transaction courante, sans commit (flush seulement : les identifiants sont connus).

    LignesInvalides (rien d'ecrit) si une ligne est refusee ; 409 si le modele n'a pas de type. Une valeur prise au meme
    instant par une autre requete est arretee par les index uniques a la validation (IntegrityError : a traiter par l'appelant)."""
    lignes = verifier_duplication(session, modele, data, permet=permet, nommer_detenteur=nommer_detenteur)
    nouveaux = [
        Asset(type=modele.type, marque=modele.marque, modele=modele.modele, date_achat=modele.date_achat,
              fin_garantie=modele.fin_garantie, entite_id=modele.entite_id, statut=AssetStatus.stock, source=source,
              notes=modele.notes if data.copier_notes else None, numero_serie=serie, identifiant_interne=interne)
        for serie, interne in lignes
    ]
    session.add_all(nouveaux)
    session.flush()
    return nouveaux


def trace(modele: Asset, crees: list[Asset], copier_notes: bool) -> str:
    """Detail du journal d'audit : identifiants techniques seulement (ni numero de serie, ni note, ni nom)."""
    ids = ",".join(str(a.id) for a in crees)
    return f"duplication de assets/{modele.id} : {len(crees)} créé(s) ({ids})" + (", notes copiées" if copier_notes else "")
