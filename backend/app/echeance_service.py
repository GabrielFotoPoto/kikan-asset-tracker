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

"""Report (ou avancement) de l'echeance de renouvellement d'un materiel : ecriture commune a l'interface
(routers/renouvellements.py) et a l'API /v1 (echeance_api.py, clic d'une confirmation), lot 0d-5.

Les regles sont celles d'echeance_regles ; un refus est une exception arrivees.Refus (RefusDeRole pour un refus lie au role).
Le materiel est verrouille et relu en base (populate_existing) avant de lire la situation : un autre report, une restitution
ou une reforme simultanes sont vus. Aucun commit ici, ni audit : l'appelant ecrit (et journalise les dates, jamais le motif),
ou annule une simulation. L'historique (EcheanceReport) garde le motif facultatif et qui a reporte.
"""
from dataclasses import dataclass, field
from datetime import date

from sqlmodel import Session, select

from . import durees_reglages
from .arrivees import Refus, lever
from .depart_service import statut_de
from .docname import jour_local
from .echeance_regles import refus_report
from .models import Asset, EcheanceReport
from .remise_service import materiel_vu
from .scope import Scope

MATERIEL_INTROUVABLE = "Matériel introuvable"


@dataclass
class Report:
    asset: Asset
    ancienne: date | None
    nouvelle: date | None
    situation: dict = field(default_factory=dict)


def materiel_verrouille(session: Session, scope: Scope, asset_id: int) -> Asset:
    """Materiel du perimetre verrouille et relu ; sinon 404 identique (inconnu ou hors perimetre)."""
    asset = session.exec(select(Asset).where(Asset.id == asset_id).with_for_update()
                         .execution_options(populate_existing=True)).first()
    if asset is None or not scope.allows(asset.entite_id):
        raise Refus(404, MATERIEL_INTROUVABLE)
    return asset


def reporter(session: Session, scope: Scope, asset_id: int, nouvelle: date | None, motif: str | None, *, profil: str | None,
             par: str, aujourd_hui: date | None = None) -> Report:
    """Nouvelle echeance (None : plus aucun renouvellement prevu) ; historique conserve avec le motif facultatif."""
    maximum = durees_reglages.lire_echeance_max_mois(session)
    lever(refus_report(None, None, None, jour_local(), profil, maximum))
    asset = materiel_verrouille(session, scope, asset_id)
    ancienne = asset.echeance_renouvellement
    lever(refus_report(statut_de(asset), ancienne, nouvelle, aujourd_hui or jour_local(), profil, maximum))
    situation = {"materiel": [asset.id, statut_de(asset), asset.entite_id, *materiel_vu(asset)],
                 "echeance": ancienne.isoformat() if ancienne else None}
    asset.echeance_renouvellement = nouvelle
    session.add(asset)
    session.add(EcheanceReport(asset_id=asset.id, ancienne=ancienne, nouvelle=nouvelle, motif=motif, par=par))
    session.flush()
    return Report(asset, ancienne, nouvelle, situation)
