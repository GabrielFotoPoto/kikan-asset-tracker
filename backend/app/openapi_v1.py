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

"""Contrat OpenAPI de l'API /v1 (docs/api/openapi-v1.json), genere depuis le code.

Partage par scripts/export_openapi_v1.py (ecriture du fichier) et tests/openapi_v1_check.py (fichier a jour).
Le document ne decrit que les chemins /v1, porte la version du contrat (API_V1_VERSION) et non celle de l'application,
et ne contient ni serveur, ni exemple : il est identique d'une installation a l'autre.
"""
import json

from fastapi.openapi.utils import get_openapi

from .routers.api_v1 import API_V1_VERSION, router

TITRE = "Kikan API v1"
DESCRIPTION = (
    "API d'integration de Kikan, pour un outil externe ou un assistant. Authentification par jeton d'API uniquement "
    "(en-tete Authorization: Bearer kik_...), cree par l'informatique dans Integrations ; chaque route exige un droit du "
    "jeton (x-kikan-droit). Un objet hors du perimetre du jeton repond 404 (refuse dans un lot), sans reveler son "
    "existence. Ecritures "
    "idempotentes par id_externe, jamais de suppression, lots de 100 elements au plus, simulation avec ?dry_run=1. "
    "Les tickets de securite (signale, incident) sont masques en lecture et refuses en ecriture (403). "
    "Erreurs : corps {\"detail\": ...} ; en 422, detail est un message ou la liste des erreurs de validation. "
    "Mode d'emploi : docs/API.md."
)


def document_v1() -> dict:
    """Document OpenAPI limite aux routes /v1, avec le schema d'authentification par jeton."""
    doc = get_openapi(title=TITRE, version=API_V1_VERSION, description=DESCRIPTION, routes=router.routes)
    doc["paths"] = {chemin: ops for chemin, ops in doc["paths"].items() if chemin.startswith("/v1/")}
    doc.setdefault("components", {})["securitySchemes"] = {
        "jeton": {"type": "http", "scheme": "bearer", "description": "Jeton d'API Kikan (prefixe kik_)"},
    }
    doc["security"] = [{"jeton": []}]
    return doc


def texte_v1() -> str:
    """Texte exact du fichier commite : cles triees, indentation fixe, fin de ligne finale."""
    return json.dumps(document_v1(), sort_keys=True, indent=2, ensure_ascii=False) + "\n"
