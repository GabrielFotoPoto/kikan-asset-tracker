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

"""Codes d'erreur de l'administration LDAP (issue #539, lot L15)."""
import re

CODES: dict[str, str] = {
    "Attribut de correspondance invalide (mail, userPrincipalName ou sAMAccountName)": "ldap_attribut_invalide",
    "Activation impossible : configuration LDAP incomplète dans l'environnement": "ldap_configuration_incomplete",
}

# Messages dynamiques reserves aux administrateurs informatique (lot L25a) : le code est statique, la valeur
# (hote, erreur, noms de variables) reste dans le detail francais et n'entre jamais dans le code.
MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Hote LDAP refusé \(.*\) : .*", re.DOTALL), "ldap_hote_refuse"),
    (re.compile(r"Annuaire LDAP injoignable ou refusé \(.*\)", re.DOTALL), "ldap_annuaire_injoignable"),
    (re.compile(r"Configuration LDAP incomplète : .*", re.DOTALL), "ldap_configuration_incomplete_champs"),
)
