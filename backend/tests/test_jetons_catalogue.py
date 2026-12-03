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

"""Parite stricte entre le catalogue des droits de frontend/src/jetons.js et le catalogue serveur (/v1)."""

import os
from pathlib import Path
import re

os.environ.setdefault("KIKAN_ENV", "development")

from app import apitoken, confirmation_regles  # noqa: E402
from app.routers import api_v1  # noqa: E402

RACINE = Path(__file__).resolve().parents[2]
JETONS_JS = RACINE / "frontend" / "src" / "jetons.js"

CONSTANTES_ROLES = {
    "INFO": {"informatique"},
    "RH_INFO": {"rh", "informatique"},
    "TOUS_ROLES": {"rh", "informatique", "lecture"},
}


def _extraire_catalogue_ui() -> dict[str, dict]:
    texte = JETONS_JS.read_text(encoding="utf-8")
    debut = texte.index("export const CATALOGUE_DROITS = [")
    fin = texte.index("];", debut)
    bloc = texte[debut:fin]

    catalogue: dict[str, dict] = {}
    motif_appel = re.compile(
        r'\b(lecture|actionMixte|actionAssistant)\(\s*"([a-z0-9_]+)"\s*,\s*"([a-z_]+)"\s*,\s*(INFO|RH_INFO|TOUS_ROLES)\b'
    )
    for appel, cle, domaine, roles_const in motif_appel.findall(bloc):
        assert cle not in catalogue, f"Doublon UI : {cle}"
        catalogue[cle] = {
            "domaine": domaine,
            "genre": "lecture" if appel == "lecture" else "action",
            "modeAssistant": "lecture" if appel == "lecture" else "confirmation",
            "outilPermis": appel != "actionAssistant",
            "roles": set(CONSTANTES_ROLES[roles_const]),
        }

    motif_objet = re.compile(
        r'\{\s*cle:\s*"([a-z0-9_]+)"\s*,\s*domaine:\s*"([a-z_]+)"\s*,\s*genre:\s*"(lecture|action)"\s*,'
        r'\s*modeAssistant:\s*"([a-z_]+)"\s*,\s*outilPermis:\s*(true|false)\s*,\s*rolesAssistant:\s*(INFO|RH_INFO|TOUS_ROLES)\b',
        re.DOTALL,
    )
    for cle, domaine, genre, mode_assistant, outil_permis, roles_const in motif_objet.findall(bloc):
        assert cle not in catalogue, f"Doublon UI : {cle}"
        catalogue[cle] = {
            "domaine": domaine,
            "genre": genre,
            "modeAssistant": mode_assistant,
            "outilPermis": outil_permis == "true",
            "roles": set(CONSTANTES_ROLES[roles_const]),
        }
    return catalogue


def test_aucun_droit_affiche_hors_serveur_ni_droit_serveur_omis():
    catalogue = _extraire_catalogue_ui()
    droits_serveur = set(apitoken.DROITS)
    assert set(catalogue.keys()) == droits_serveur

    droits_routes_v1 = {
        (route.openapi_extra or {}).get("x-kikan-droit")
        for route in api_v1.router.routes
        if getattr(route, "openapi_extra", None) and route.openapi_extra.get("x-kikan-droit")
    }
    # Toutes les routes /v1 portant x-kikan-droit sont couvertes ; tickets_interne complete tickets_lecture/ecriture.
    assert droits_routes_v1 | {"tickets_interne"} == set(catalogue.keys())


def test_parite_modes_confirmation_et_roles_delegants():
    catalogue = _extraire_catalogue_ui()
    droits_confirmables_serveur = set(confirmation_regles.DROIT_ECRITURE.values())
    droits_confirmables_ui = {
        cle for cle, meta in catalogue.items() if meta["modeAssistant"] == "confirmation"
    }
    assert droits_confirmables_ui == droits_confirmables_serveur

    interdits_assistant_ui = {
        cle for cle, meta in catalogue.items() if meta["modeAssistant"] == "interdit"
    }
    assert interdits_assistant_ui == {"tickets_ecriture"}

    demandes_sans_conf_ui = {
        cle for cle, meta in catalogue.items() if meta["modeAssistant"] == "demande"
    }
    assert demandes_sans_conf_ui == {"postes_demande"}

    for cle, meta in catalogue.items():
        roles_attendus = {
            role for role, ensemble in confirmation_regles.ROLE_DROITS.items() if cle in ensemble
        }
        assert meta["roles"] == roles_attendus, f"Roles divergents pour {cle}: UI={meta['roles']} vs serveur={roles_attendus}"


def test_droits_reserves_assistant_non_proposes_aux_outils():
    catalogue = _extraire_catalogue_ui()
    reserves_assistant_ui = {cle for cle, meta in catalogue.items() if not meta["outilPermis"]}
    attendus_assistant_seul = {
        "applications_ecriture", "remises_ecriture", "chartes_ecriture", "tickets_securite_ecriture",
        "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
        "postes_validation", "postes_code_ecriture",
        "exploitation_action", "emails_action", "import_action", "connecteurs_action",
        "revues_action", "rgpd_action", "entites_action", "jetons_action", "comptes_action",
        "salaries_suppression", "materiel_suppression", "materiel_reforme", "pieces_jointes_tickets_suppression",
    }
    assert reserves_assistant_ui == attendus_assistant_seul
