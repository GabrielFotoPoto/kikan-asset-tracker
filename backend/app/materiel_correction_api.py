# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Correction explicite d'une fiche materiel et remise en stock (rendu -> stock) par un assistant (/v1).

Chaque champ envoye remplace la valeur (null efface un champ facultatif) ; un champ absent n'est pas touche.
Le champ notes reste exclu (modification a l'ecran uniquement). ExternalLink.empreinte n'est jamais avance,
pour preserver la protection anti-ecrasement de PUT /v1/assets/{id_externe}.
"""
from types import SimpleNamespace

from sqlalchemy import func
from sqlmodel import Session, select

from . import arrivees, integration, regles_materiel
from .asset_catalog import AssetCatalog
from .confirmation_regles import empreinte_etat
from .models import Asset, AssetStatus, AssetType, utcnow
from .catalogs import canonical_type, valeur_active
from .resultats import INCHANGE, MODIFIE
from .scope import Scope

INTROUVABLE = "Actif introuvable"
FICHE_CLOSE = "Fiche close : un matériel réformé ou non restitué ne peut pas être corrigé par un assistant"
REMISE_EN_STOCK_SEULEMENT = "Seul un matériel au statut rendu peut être remis en stock par un assistant"

LONGUEURS = {
    "type": 100,
    "marque": 100,
    "modele": 100,
    "numero_serie": 100,
    "identifiant_interne": 100,
    "entite_code": 100,
}


_ABSENT = object()


def etat_materiel(asset: Asset, *, entite_cible_id: int | None | object = _ABSENT) -> str:
    """Empreinte SHA-256 de tous les champs actuels de la fiche (dont notes, sans jamais l'exposer),
    et de l'entite cible resolue quand entite_code est corrige : toute modification concurrente ou
    reattribution du code d'entite entre la carte et le clic provoque un 409 situation_modifiee."""
    donnees = {
        "statut": getattr(asset.statut, "value", asset.statut),
        "entite_id": asset.entite_id,
        "type": asset.type,
        "marque": asset.marque,
        "modele": asset.modele,
        "numero_serie": asset.numero_serie,
        "identifiant_interne": asset.identifiant_interne,
        "date_achat": asset.date_achat.isoformat() if asset.date_achat else None,
        "fin_garantie": asset.fin_garantie.isoformat() if asset.fin_garantie else None,
        "notes": asset.notes,
    }
    if entite_cible_id is not _ABSENT:
        donnees["entite_cible_id"] = entite_cible_id
    return empreinte_etat(donnees)


def _dans_la_portee(session: Session, scope: Scope, stmt) -> Asset:
    asset = session.exec(stmt).first()
    if asset is None or not scope.allows(asset.entite_id):
        raise arrivees.Refus(404, INTROUVABLE)
    return asset


def _materiel_verrouille(session: Session, scope: Scope, asset_id: int) -> Asset:
    """Portee controlee avant le verrou (aucune fuite par attente hors perimetre), puis relue sous FOR UPDATE
    (ordre_verrous.py : Asset rang 7, apres Confirmation rang 6 et avant journal rang 8)."""
    stmt = select(Asset).where(Asset.id == asset_id).execution_options(populate_existing=True)
    _dans_la_portee(session, scope, stmt)
    return _dans_la_portee(session, scope, stmt.with_for_update())


def _deja_pris(session: Session, champ: str, valeur: str | None, *, sauf: int) -> None:
    if not valeur:
        return
    col = Asset.numero_serie if champ == "numero_serie" else Asset.identifiant_interne
    if session.exec(select(Asset.id).where(func.lower(col) == valeur.lower(), Asset.id != sauf)).first() is not None:
        if champ == "numero_serie":
            raise arrivees.Refus(409, "Numéro de série déjà utilisé")
        raise arrivees.Refus(409, "Identifiant interne déjà utilisé")


def _nouvelles_valeurs(session: Session, scope: Scope, asset: Asset, champs: dict, *, strict: bool) -> dict:
    statut_actuel = AssetStatus(asset.statut)
    if statut_actuel in (AssetStatus.reforme, AssetStatus.non_restitue):
        raise arrivees.Refus(409, FICHE_CLOSE)
    valeurs: dict = {}
    if "statut" in champs:
        nouveau_statut = AssetStatus(champs["statut"])
        if nouveau_statut != statut_actuel and (statut_actuel != AssetStatus.rendu or nouveau_statut != AssetStatus.stock):
            raise arrivees.Refus(409, REMISE_EN_STOCK_SEULEMENT)
        valeurs["statut"] = nouveau_statut
    if "type" in champs:
        val_type = integration.clean(champs["type"], LONGUEURS["type"])
        if val_type is not None:
            if strict and not valeur_active(session, AssetType, val_type):
                raise arrivees.Refus(422, integration.HORS_REFERENTIEL + "type")
            val_type = canonical_type(session, val_type)
        valeurs["type"] = val_type
    catalogue = AssetCatalog(session) if ("marque" in champs or "modele" in champs) else None
    if "marque" in champs:
        valeurs["marque"] = catalogue.canon_marque(integration.clean(champs["marque"], LONGUEURS["marque"]))
    if "modele" in champs:
        marque_cible = valeurs["marque"] if "marque" in valeurs else asset.marque
        valeurs["modele"] = catalogue.canon_modele(marque_cible, integration.clean(champs["modele"], LONGUEURS["modele"]))
    for champ in ("numero_serie", "identifiant_interne"):
        if champ in champs:
            val = integration.clean(champs[champ], LONGUEURS[champ])
            _deja_pris(session, champ, val, sauf=asset.id)
            valeurs[champ] = val
    if "entite_code" in champs:
        valeurs["entite_id"] = arrivees._entite(session, scope, integration.clean(champs["entite_code"], LONGUEURS["entite_code"]))
    for champ in ("date_achat", "fin_garantie"):
        if champ in champs:
            valeurs[champ] = champs[champ]

    fusion = SimpleNamespace(
        type=valeurs["type"] if "type" in valeurs else asset.type,
        numero_serie=valeurs["numero_serie"] if "numero_serie" in valeurs else asset.numero_serie,
        identifiant_interne=valeurs["identifiant_interne"] if "identifiant_interne" in valeurs else asset.identifiant_interne,
        id_externe=asset.id_externe,
    )
    refus = regles_materiel.message_refus(fusion)
    if refus:
        raise arrivees.Refus(422, refus)
    return valeurs


def _verifier_ecrit_egal_valide(valeurs: dict, champs: dict) -> None:
    """Ecrit = valide : au clic, toute divergence entre les valeurs recalculees (catalogue marque/modele, type...)
    et celles affichees sur la carte provoque un refus 409 situation_modifiee, sans rien ecrire.
    L'entite resolue pour entite_code est controlee par entite_cible_id dans l'empreinte etat_materiel."""
    for champ, attendu in champs.items():
        if champ == "entite_code":
            continue
        reel = valeurs.get(champ)
        if champ == "statut" and reel is not None:
            reel = getattr(reel, "value", reel)
        if reel != attendu:
            raise arrivees.Refus(
                409,
                "La situation a changé depuis la préparation : rien n'a été écrit, demandez à l'assistant de la préparer à nouveau",
            )


def corriger_materiel(session: Session, scope: Scope, asset_id: int, champs: dict, *,
                      strict: bool = True, verifier_valeurs: bool = False) -> dict:
    """Applique la correction sur la fiche verrouillee dans la transaction courante (sans commit ni avancement d'empreinte)."""
    asset = _materiel_verrouille(session, scope, asset_id)
    valeurs = _nouvelles_valeurs(session, scope, asset, champs, strict=strict)
    etat = etat_materiel(
        asset,
        entite_cible_id=valeurs["entite_id"] if "entite_id" in valeurs else _ABSENT,
    )
    if verifier_valeurs:
        _verifier_ecrit_egal_valide(valeurs, champs)
    changes = sorted(champ for champ, valeur in valeurs.items() if getattr(asset, champ) != valeur)
    if changes:
        for champ in changes:
            setattr(asset, champ, valeurs[champ])
        asset.maj_le = utcnow()
        session.add(asset)
        session.flush()
    return {
        "resultat": MODIFIE if changes else INCHANGE,
        "id": asset.id,
        "champs": ["entite_code" if c == "entite_id" else c for c in changes],
        "etat": etat,
    }
