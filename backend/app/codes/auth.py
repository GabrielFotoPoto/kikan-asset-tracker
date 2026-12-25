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

"""Codes d'erreur de l'authentification et des comptes (issue #539, lots L15 et L16g).

Couvre backend/app/auth.py et backend/app/routers/auth.py.
Les reponses uniformes de connexion et de reinitialisation partagent un code unique
pour ne jamais distinguer compte inconnu, mot de passe faux ou compte desactive.
"""
import re

CODES: dict[str, str] = {
    "Mot de passe trop long (72 octets maximum)": "mot_de_passe_trop_long",
    "Mot de passe trop court (12 caractères minimum)": "mot_de_passe_trop_court",
    "En-tête anti-CSRF manquant": "csrf_manquant",
    "Token invalide ou expiré": "session_invalide",
    "Session fermée, reconnectez-vous": "session_fermee",
    "Compte inconnu ou désactivé": "compte_inconnu_ou_desactive",
    "Session révoquée, reconnectez-vous": "session_revoquee",
    "Changement de mot de passe requis": "changement_mot_de_passe_requis",
    "Compte demandeur non rattaché à une fiche salarié active": "demandeur_sans_fiche_active",
    "Accès portail suspendu (salarié inactif)": "portail_suspendu",
    "Trop de tentatives, réessayez plus tard": "trop_de_tentatives",
    "Identifiants invalides": "identifiants_invalides",
    "Connexion par mot de passe réservée aux comptes de secours : utilisez Microsoft 365": "connexion_mot_de_passe_secours",
    "Trop de demandes, réessayez dans un instant": "trop_de_demandes_instant",
    "Session arrivée à son terme (durée maximale atteinte), reconnectez-vous.": "session_terminee",
    "Trop de demandes, réessayez plus tard": "trop_de_demandes",
    "Lien invalide ou expiré : refaites une demande de réinitialisation": "lien_reinitialisation_invalide",
    "Entité inconnue dans la portée": "entite_inconnue_portee",
    "Une portée globale n'a pas de liste d'entités": "portee_globale_sans_entites",
    "Compte inactif": "compte_inactif",
    "Ancien mot de passe incorrect": "ancien_mot_de_passe_incorrect",
    "Le nouveau mot de passe doit être différent de l'ancien": "nouveau_mot_de_passe_identique",
    "Un compte demandeur se crée depuis la fiche salarié (/users/{id}/compte-demandeur)": "compte_demandeur_depuis_fiche",
    "Nom d'utilisateur déjà pris": "nom_utilisateur_deja_pris",
    "Les comptes informatique sont administrateurs : accès à toute l'organisation": "compte_it_portee_globale",
    "Compte introuvable": "compte_introuvable",
    "Le rôle demandeur ne peut pas être modifié depuis cette route": "role_demandeur_non_modifiable",
    "L'adresse d'un compte du portail est reprise de la fiche du salarié": "adresse_compte_portail",
    "Seule l'adresse d'un compte du portail se confirme": "adresse_confirmation_hors_portail",
    "L'adresse de la fiche a changé : rechargez la page avant de confirmer": "adresse_fiche_changee",
    "Vous ne pouvez pas désactiver votre propre compte": "auto_desactivation_interdite",
    "Impossible : ce serait le dernier compte informatique actif": "dernier_compte_it_actif",
    "Impossible : ce serait le dernier compte de secours actif": "dernier_compte_secours_actif",
    "Cette demande ne peut plus aboutir : votre session a changé": "session_changee",
    "Le rôle de ce compte est géré par Microsoft 365 ou Active Directory": "role_gere_externe",
    "Compte de secours lié à Microsoft 365 : déliez-le avant de changer son rôle": "role_compte_secours_lie",
    "Ce compte est géré par Microsoft 365 ou Active Directory : il n'a pas de mot de passe local": "compte_externe_sans_mot_de_passe",
    "Ce compte est géré par Microsoft 365 ou Active Directory : pas de mot de passe local": "compte_externe_sans_mot_de_passe",
    "Ce compte est géré par Active Directory (LDAP)": "compte_gere_ldap",
    "Ce compte est déjà lié à un compte Microsoft 365": "compte_deja_lie_m365",
    "Ce nom d'utilisateur Microsoft est déjà associé à un autre compte": "upn_deja_associe",
    "Ce compte a été créé par Microsoft 365 : désactivez-le plutôt que de le délier": "compte_m365_non_deliable",
    "Ce compte n'est pas lié à Microsoft 365": "compte_non_lie_m365",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Mot de passe trop long \(\d+ octets maximum\)$"), "mot_de_passe_trop_long"),
    (re.compile(r"^Mot de passe trop court \(\d+ caractères minimum\)$"), "mot_de_passe_trop_court"),
)
