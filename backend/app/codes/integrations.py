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

"""Codes d'erreur des integrations et jetons d'API (issue #539, lots L17 et L16g)."""
import re

CODES: dict[str, str] = {
    "Ce jeton est déjà un assistant : pour changer ses rôles, créer un nouveau jeton": "jeton_deja_assistant",
    "Choisissez au moins une entité, ou un périmètre global": "jeton_entite_ou_global_requis",
    "Entité inconnue": "entite_inconnue",
    "Jeton introuvable": "jeton_introuvable",
    "Jeton révoqué : son hébergement ne se modifie plus": "jeton_revoque_hebergement_verrouille",
    "Jeton révoqué : son mode ne se modifie plus": "jeton_revoque_mode_verrouille",
    "Jeton révoqué : son usage ne se modifie plus": "jeton_revoque_usage_verrouille",
    "Le rôle lecture exige un droit de lecture complémentaire": "jeton_role_lecture_droit_requis",
    "Mode souple impossible pour un assistant : une IA ne crée jamais de valeur de liste": (
        "jeton_assistant_mode_souple_interdit"
    ),
    "Un assistant exige au moins un rôle autorisé à lui confier une conversation": "jeton_assistant_role_delegant_requis",
    "Un jeton global n'a pas de liste d'entités": "jeton_global_sans_liste_entites",
    "Un jeton outil n'a pas de rôles délégants": "jeton_outil_sans_roles_delegants",
    "Adresse IP ou réseau invalide (exemples : 10.0.0.12, 10.0.0.0/28, fd00::12)": "jeton_reseau_invalide",
    "Réseau trop large : au plus un /16 en IPv4 et un /48 en IPv6": "jeton_reseau_trop_large",
    "Au plus 20 adresses ou réseaux": "jeton_trop_de_reseaux",
    "Hébergement inconnu": "jeton_hebergement_inconnu",
    "Un jeton local exige au moins une adresse IP ou un réseau (serveur d'IA de l'organisation)": (
        "jeton_local_sans_ip"
    ),
    "Durée de validité : 1 à 365 jours": "jeton_duree_hors_bornes",
    "Ce changement élargirait l'accès du jeton (repasser en externe, ajouter ou élargir une adresse) : créez un nouveau jeton": (
        "jeton_elargissement_reseau_interdit"
    ),
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"^Ces droits exigent un jeton assistant avec validation humaine : [^\n]+$"),
        "jeton_droits_assistant_requis",
    ),
    (
        re.compile(r"^Ces droits exigent un jeton outil \(jamais un assistant\) : [^\n]+$"),
        "jeton_droits_outil_requis",
    ),
    (
        re.compile(r"^Durée de validité : 1 à \d+ jours$"),
        "jeton_duree_hors_bornes",
    ),
    (
        re.compile(r"^Droit inconnu : .+$", re.DOTALL),
        "jeton_droit_inconnu",
    ),
)
