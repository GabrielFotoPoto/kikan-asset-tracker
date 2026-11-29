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

"""Exporte le contrat OpenAPI de l'API /v1 (ou, avec --guide, le guide compact pour LLM) sur la sortie standard.

Le document est genere depuis le code (backend/app/openapi_v1.py) : chemins /v1 seuls, cles triees, version du contrat
API_V1_VERSION. A relancer apres toute modification d'une route /v1, puis commiter le fichier :

  docker exec -i kikan-api python - < scripts/export_openapi_v1.py > docs/api/openapi-v1.json
  docker exec -i kikan-api python - --guide < scripts/export_openapi_v1.py > docs/api/guide-llm-v1.md

Le script s'execute dans le conteneur API (dependances de l'application presentes, chemin /app).
"""
import sys

sys.path.insert(0, "/app")

from app.openapi_v1 import guide_llm_v1, texte_v1  # noqa: E402

sys.stdout.buffer.write((guide_llm_v1() if "--guide" in sys.argv[1:] else texte_v1()).encode("utf-8"))
