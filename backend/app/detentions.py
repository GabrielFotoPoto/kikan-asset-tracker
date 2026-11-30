# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Service de lecture des detentions de materiel (partage entre portail et tickets)."""
from sqlmodel import Session, select

from .models import Asset, AssetStatus, Assignment, AssignmentAsset


def conditions_detention() -> tuple:
    """Une ligne d'affectation est detenue quand l'affectation est en cours, l'actif affecte et la ligne ni rendue ni
    constatee non restituee. Les trois filtres comptent : un actif rendu puis remis a un autre salarie redevient affecte,
    mais l'ancienne ligne (date de retour renseignee) ne doit plus le designer."""
    return (Assignment.statut == "en_cours", Asset.statut == AssetStatus.affecte,
            AssignmentAsset.date_retour.is_(None), AssignmentAsset.non_restitue_le.is_(None))


def ligne_soldee(lien: AssignmentAsset, asset: Asset | None) -> bool:
    """Ligne qui ne retient plus son affectation : rendue, constatee non restituee, ou actif qui n'est plus affecte."""
    return (lien.date_retour is not None or lien.non_restitue_le is not None
            or asset is None or asset.statut != AssetStatus.affecte)


def lignes_detenues(session: Session, user_id: int) -> list[tuple[Asset, int]]:
    """Materiel detenu par le salarie, avec l'identifiant de l'affectation qui le porte (ordre des actifs)."""
    return [(asset, aid) for asset, aid in session.exec(
        select(Asset, AssignmentAsset.assignment_id)
        .join(AssignmentAsset, AssignmentAsset.asset_id == Asset.id)
        .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
        .where(Assignment.user_id == user_id, *conditions_detention())
        .order_by(Asset.id, AssignmentAsset.assignment_id)
    ).all()]


def actifs_detenus_salarie(session: Session, user_id: int) -> list[tuple[Asset, Assignment]]:
    """Materiel actuellement detenu par le salarie (voir conditions_detention), une fois par actif."""
    rows = session.exec(
        select(Asset, Assignment)
        .join(AssignmentAsset, AssignmentAsset.asset_id == Asset.id)
        .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
        .where(Assignment.user_id == user_id, *conditions_detention())
        .order_by(Asset.id)
    ).all()
    seen: set[int] = set()
    out: list[tuple[Asset, Assignment]] = []
    for asset, assign in rows:
        if asset.id not in seen:
            seen.add(asset.id)
            out.append((asset, assign))
    return out


def detenteur_actuel_actif(session: Session, asset_id: int) -> int | None:
    """Retourne le user_id du salarie detenant actuellement cet actif, ou None s'il n'est pas affecte."""
    return session.exec(
        select(Assignment.user_id)
        .join(AssignmentAsset, AssignmentAsset.assignment_id == Assignment.id)
        .join(Asset, Asset.id == AssignmentAsset.asset_id)
        .where(Asset.id == asset_id, *conditions_detention())
    ).first()
