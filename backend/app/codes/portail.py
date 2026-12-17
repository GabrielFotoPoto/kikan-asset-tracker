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

"""Codes d'erreur du portail salarie et du provisionnement demandeur (routers/portail.py, issue #539, lot L16)."""

CODES: dict[str, str] = {
    "Salarié introuvable": "salarie_introuvable",
    "Création de compte demandeur local désactivée : le SSO est actif en mode secours": (
        "portail_creation_locale_desactivee_sso"
    ),
    "Le salarié n'est pas actif": "portail_salarie_non_actif",
    "Ce salarié possède déjà un compte": "portail_salarie_deja_compte",
    "Le salarié doit avoir une adresse e-mail ou un matricule": "portail_email_ou_matricule_requis",
    "Identifiant invalide ou réservé : ce nom ne peut pas être utilisé pour un compte": (
        "portail_identifiant_invalide_ou_reserve"
    ),
    "Cet identifiant de connexion est déjà utilisé par un autre compte": "portail_identifiant_deja_utilise",
    "Mode de provisionnement invalide (mot_de_passe ou lien)": "portail_mode_provisionnement_invalide",
    "Envoi du lien impossible : vérifiez l'e-mail du salarié, le SMTP et KIKAN_PUBLIC_URL": (
        "portail_envoi_lien_impossible"
    ),
}
