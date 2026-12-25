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

"""Codes d'erreur RGPD et purge (issue #539, lot L15)."""
import re

CODES: dict[str, str] = {
    "La durée de conservation des statistiques de tickets ne peut pas être inférieure à celle des tickets clos": "rgpd_conservation_stats_inferieure",
    "La conservation du journal d'audit est illimitée (0) : aucune purge possible": "rgpd_audit_conservation_illimitee",
    "Purge du journal d'audit refusée : l'export SIEM syslog est actif mais son curseur est absent (refus par défaut)": "rgpd_audit_curseur_siem_absent",
    "Purge du journal d'audit refusée : le curseur de l'export SIEM syslog est illisible (refus par défaut)": "rgpd_audit_curseur_siem_illisible",
    "Purge du journal d'audit refusée : le curseur de l'export SIEM syslog est incohérent (refus par défaut)": "rgpd_audit_curseur_siem_incoherent",
    "Une purge du journal d'audit est déjà en cours : réessayez dans quelques instants": "rgpd_audit_purge_en_cours",
    "Les pièces jointes en quarantaine ne peuvent pas être restaurées": "rgpd_quarantaine_non_restaurable",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"^Journal d'audit occupé : \d+ document\(s\) déjà supprimé\(s\), relancez pour la suite$"),
        "journal_occupe_lot_supprimes",
    ),
    (
        re.compile(r"^Journal d'audit occupé : \d+ document\(s\) déjà restauré\(s\), relancez pour la suite$"),
        "journal_occupe_lot_restaures",
    ),
)
