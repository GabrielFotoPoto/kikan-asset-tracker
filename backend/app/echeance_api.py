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

"""Report de l'echeance de renouvellement d'un materiel par l'API /v1 (lot 0d-5).

Partage par la route /v1 et par le clic de confirmation (confirmations.py). L'ecriture est celle de l'ecran Renouvellements
(echeance_service), avec le profil de qui agit : informatique seulement ; un jeton outil (profil echeance_regles.PROFIL_OUTIL)
et une personne du RH recoivent 403. "etat" : empreinte de la situation lue sous verrou (materiel tel que la carte le decrit,
echeance actuelle), comparee au clic (409 situation_modifiee). Le materiel est designe par son id_externe pour ce jeton.
"""
from sqlmodel import Session

from . import durees_reglages, echeance_service, integration
from .arrivees import Refus, lever
from .confirmation_regles import empreinte_etat
from .docname import jour_local
from .echeance_regles import DONNEE_INVALIDE, refus_report
from .resultats import MODIFIE
from .scope import Scope


def materiel_lie(session: Session, systeme: str, ext: str) -> int:
    """Identifiant du materiel lie a cet id_externe pour ce systeme ; 404 identique s'il est inconnu (le perimetre est controle
    sous verrou par echeance_service)."""
    lien = integration.get_link(session, systeme, "asset", ext)
    if lien is None:
        raise Refus(404, echeance_service.MATERIEL_INTROUVABLE)
    return lien.kikan_id


def reporter(session: Session, systeme: str, scope: Scope, ext: str, item: dict, *, profil: str, acteur: str) -> dict:
    """Nouvelle echeance (obligatoire en /v1 : supprimer l'echeance reste un geste de l'ecran) et motif facultatif."""
    maximum = durees_reglages.lire_echeance_max_mois(session)
    lever(refus_report(None, None, None, jour_local(), profil, maximum))   # profil d'abord : jeton outil 403, avant toute recherche
    asset_id = materiel_lie(session, systeme, ext)
    try:
        report = echeance_service.reporter(session, scope, asset_id, item["echeance"], item.get("motif"), profil=profil,
                                           par=acteur)
    except Refus as exc:   # donnee invalide : 400 a l'ecran, 422 dans le contrat /v1 (meme message)
        raise (Refus(422, exc.message) if exc.code == DONNEE_INVALIDE else exc) from exc
    return {"resultat": MODIFIE, "id": report.asset.id, "entite_id": report.asset.entite_id,
            "echeance_precedente": report.ancienne, "echeance": report.nouvelle, "etat": empreinte_etat(report.situation)}
