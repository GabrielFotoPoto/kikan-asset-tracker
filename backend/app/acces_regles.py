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

"""Regles des acces applicatifs d'un salarie (A.5.18), sans base de donnees (lot 0d-5) : communes a l'interface
(routers/user_apps.py, par acces_service) et a l'API /v1 (acces_api.py), testees par backend/tests/test_acces_regles.py.

profil = role du compte (interface), ou du compte qui delegue un jeton assistant ; un jeton outil agit avec le profil "outil".
Codes communs : 403 pour un refus lie au role ou au profil, 409 pour un refus lie a l'etat du salarie.
"""
PROFIL_OUTIL = "outil"
# Attribuer, modifier ou retirer un acces est un geste du RH ou de l'informatique, comme a l'ecran Acces : dans l'interface,
# ou par un assistant dont la personne valide la carte. Un jeton outil ne fait ni l'un ni l'autre (un acces ouvre un systeme
# d'information : jamais sans validation humaine).
PROFILS_ACCES = ("rh", "informatique")
NOTE_MAX = 200

ACCES_HUMAIN = ("L'attribution et le retrait d'un accès applicatif sont réservés au RH et à l'informatique : dans l'interface, "
                "ou par un assistant dont la personne valide la demande")
SALARIE_SORTI = "Ce salarié est sorti : aucun accès ne peut lui être accordé"


def refus_acces(statut: str | None, profil: str | None, *, accorde: bool = False) -> tuple[int, str] | None:
    """Attribution ou modification d'un acces : (code HTTP, message) du refus, ou None si elle est permise. statut None :
    salarie pas encore lu (seul le profil est controle). Un salarie sorti ne recoit plus d'acces accorde ; enregistrer un
    acces refuse ou retire (accorde False) reste possible, comme le retrait."""
    if profil not in PROFILS_ACCES:   # refus par defaut, jeton outil compris
        return 403, ACCES_HUMAIN
    if accorde and statut == "sorti":
        return 409, SALARIE_SORTI
    return None


def refus_retrait(profil: str | None) -> tuple[int, str] | None:
    """Retrait d'un acces (la ligne est supprimee) : permis au RH et a l'informatique, quel que soit le statut du salarie (un
    depart se termine par le retrait de ses acces)."""
    return None if profil in PROFILS_ACCES else (403, ACCES_HUMAIN)


def resultat_attribution(actuel: tuple[bool, str | None] | None, accorde: bool, note: str | None) -> str:
    """cree (aucune ligne pour cette application), inchange (meme acces, meme note : rien n'est ecrit) ou modifie."""
    if actuel is None:
        return "cree"
    return "inchange" if actuel == (accorde, note) else "modifie"
