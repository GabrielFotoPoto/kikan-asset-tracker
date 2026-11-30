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

"""Resultat d'une ecriture par l'API /v1 : une seule definition.

Lue par les services qui ecrivent (arrivees, besoins_api, depart_service, remise_api, acces_regles, acces_api, echeance_api,
integration), par la confirmation prouvee (confirmations.proposer refuse toute autre valeur) et par le contrat /v1
(ConfirmationStatutOut : resultat et effet en derivent leur enumeration). backend/tests/test_resultats.py echoue si un service
renvoie une valeur qui n'est pas ici.
"""
CREE = "cree"
MODIFIE = "modifie"
LIE = "lie"
SUPPRIME = "supprime"
INCHANGE = "inchange"
REFUSE = "refuse"
CONFLIT = "conflit"

# Une ecriture reelle : seules valeurs qui ouvrent une confirmation, donc seules valeurs de resultat apres le clic.
ECRITS = (CREE, MODIFIE, LIE, SUPPRIME)
# Rien n'est ecrit : jamais de confirmation.
SANS_ECRITURE = (INCHANGE, REFUSE, CONFLIT)
TOUS = ECRITS + SANS_ECRITURE

# Relecture d'une confirmation validee (GET /v1/confirmations/{id}). "resultat" garde l'enumeration publiee (contrat 1.5.0) :
# une valeur de plus serait une rupture pour un client strict. "effet" (champ facultatif, contrat 1.12.0) dit ce que Kikan a
# ecrit, toutes les valeurs d'ECRITS comprises ; une valeur nouvelle s'ajoute a EFFETS, jamais a RESULTATS_RELUS.
RESULTATS_RELUS = (CREE, MODIFIE, LIE)
EFFETS = ECRITS


def relu(ecrit: str | None) -> dict:
    """resultat et effet d'une confirmation validee : resultat null si l'effet n'a pas de valeur dans l'enumeration publiee
    (supprime : retrait d'un acces)."""
    return {"resultat": ecrit if ecrit in RESULTATS_RELUS else None, "effet": ecrit}
