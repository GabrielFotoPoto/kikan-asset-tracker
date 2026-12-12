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

"""Codes d'erreur des regles communes d'unicite et de suppression protegee (rules.py, issue #539, lot L16)."""
import re

CODES: dict[str, str] = {}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Unicite (taken)
    (re.compile(r"^Numéro de série déjà utilisé : .+$", re.DOTALL), "numero_serie_deja_utilise"),
    (re.compile(r"^Identifiant interne déjà utilisé : .+$", re.DOTALL), "identifiant_interne_deja_utilise"),
    (re.compile(r"^Code d'entité déjà utilisé : .+$", re.DOTALL), "code_entite_deja_utilise"),
    (re.compile(r"^Matricule déjà utilisé : .+$", re.DOTALL), "matricule_deja_utilise"),
    (re.compile(r"^E-mail déjà utilisé : .+$", re.DOTALL), "email_deja_utilise"),
    (re.compile(r"^[^:\n]+ déjà utilisé : .+$", re.DOTALL), "valeur_deja_utilisee"),
    # Suppression protegee (refuse_delete)
    (
        re.compile(
            r"^Suppression impossible : cet actif est utilisé\(e\) par [^\n]+\. "
            r"Un matériel non restitué se conserve dans l'inventaire \(son statut est figé\)\.$"
        ),
        "suppression_actif_non_restitue",
    ),
    (
        re.compile(
            r"^Suppression impossible : cet actif est utilisé\(e\) par [^\n]+\. "
            r"Un actif déjà remis se conserve : passez-le au statut réformé\.$"
        ),
        "suppression_actif_deja_remis",
    ),
    (
        re.compile(
            r"^Suppression impossible : cette application est utilisé\(e\) par [^\n]+\. "
            r"Désactivez l'application \(actif = non\) plutôt que de la supprimer\.$"
        ),
        "suppression_application_utilisee",
    ),
    (
        re.compile(
            r"^Suppression impossible : cette entité est utilisé\(e\) par [^\n]+\. "
            r"Désactivez l'entité \(actif = non\) plutôt que de la supprimer\.$"
        ),
        "suppression_entite_utilisee",
    ),
    (
        re.compile(
            r"^Suppression impossible : ce salarié est utilisé\(e\) par [^\n]+\. "
            r"Un salarié avec historique se conserve \(statut sorti via la page Sorties\) ; "
            r"son effacement définitif relève de la purge RGPD\.$"
        ),
        "suppression_salarie_utilise",
    ),
    (
        re.compile(r"^Suppression impossible : [^\n]+$"),
        "suppression_element_utilise",
    ),
)
