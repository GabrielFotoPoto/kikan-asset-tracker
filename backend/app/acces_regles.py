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
Une seule regle d'etat : aucun acces n'est accorde a un salarie sorti (409), a l'ecran comme par /v1 ; l'enregistrer comme
refuse ou retire (acces false) et le retrait restent permis, un depart se terminant par le retrait de ses acces. L'import
d'un historique (routers/import_data.py) ne passe pas par ces regles : un salarie deja sorti peut y arriver avec ses acces,
et la revue des acces signale alors l'anomalie.
"""
from collections.abc import Iterable

from .resultats import CREE, INCHANGE, MODIFIE

PROFIL_OUTIL = "outil"
# Attribuer, modifier ou retirer un acces est un geste du RH ou de l'informatique, comme a l'ecran Acces : dans l'interface,
# ou par un assistant dont la personne valide la carte. Un jeton outil ne fait ni l'un ni l'autre (un acces ouvre un systeme
# d'information : jamais sans validation humaine).
PROFILS_ACCES = ("rh", "informatique")
NOTE_MAX = 200
SALARIES_PAR_ENTREE = 200   # au journal : une entree reste lisible, un import en masse n'en ecrit pas une par acces

Acces = tuple[bool, str | None]   # (accorde, note)
Changement = tuple[int, int, Acces | None, Acces | None]   # salarie, application, avant, apres

STATUT_SORTI = "sorti"
SALARIE_SORTI = "Ce salarié est sorti : aucun accès ne peut lui être accordé"

ACCES_HUMAIN = ("L'attribution et le retrait d'un accès applicatif sont réservés au RH et à l'informatique : dans l'interface, "
                "ou par un assistant dont la personne valide la demande")


def refus_acces(profil: str | None) -> tuple[int, str] | None:
    """Attribution, modification ou retrait d'un acces : (403, message) pour un profil qui n'est ni RH ni informatique (refus
    par defaut, jeton outil compris), sinon None."""
    return None if profil in PROFILS_ACCES else (403, ACCES_HUMAIN)


def refus_etat(statut: str | None, accorde: bool) -> tuple[int, str] | None:
    """Accorder un acces (le creer ou le garder accorde) a un salarie sorti : (409, message neutre) ; sinon None."""
    return (409, SALARIE_SORTI) if accorde and statut == STATUT_SORTI else None


def resultat_attribution(actuel: tuple[bool, str | None] | None, accorde: bool, note: str | None) -> str:
    """cree (aucune ligne pour cette application), inchange (meme acces, meme note : rien n'est ecrit) ou modifie."""
    if actuel is None:
        return CREE
    return INCHANGE if actuel == (accorde, note) else MODIFIE


def _etat(acces: Acces | None) -> str:
    return "aucun" if acces is None else "oui" if acces[0] else "non"


def _note_modifiee(avant: Acces | None, apres: Acces | None) -> bool:
    return bool(avant and apres and avant[1] != apres[1])


def detail_journal(resultat: str, *, user_id: int | list[int], application_id: int, avant: Acces | None, apres: Acces | None) -> str:
    """Detail d'audit d'un acces change, a l'ecran comme par /v1 : salarie(s) (identifiants), application, etat avant et apres.
    La note est un texte libre : seul le fait qu'elle change est trace, jamais son contenu."""
    ids = user_id if isinstance(user_id, list) else [user_id]
    salaries = f"{'salarie' if len(ids) == 1 else 'salaries'} {' '.join(map(str, ids))}"
    note = ", note modifiee" if _note_modifiee(avant, apres) else ""
    return f"{resultat}, application {application_id}, acces {_etat(apres)}, {salaries}, acces precedent {_etat(avant)}{note}"


def details_groupes(resultat: str, changements: Iterable[Changement]) -> list[str]:
    """Details d'un changement en masse : une entree par application et par etat precedent (jamais melanges), de
    SALARIES_PAR_ENTREE salaries au plus."""
    groupes: dict[tuple, list[Changement]] = {}
    for changement in changements:
        _, application_id, avant, apres = changement
        groupes.setdefault((application_id, _etat(avant), _etat(apres), _note_modifiee(avant, apres)), []).append(changement)
    details = []
    for (application_id, *_), groupe in sorted(groupes.items()):
        _, _, avant, apres = groupe[0]
        ids = sorted({user_id for user_id, *_ in groupe})
        details += [detail_journal(resultat, user_id=ids[i:i + SALARIES_PAR_ENTREE], application_id=application_id, avant=avant, apres=apres)
                    for i in range(0, len(ids), SALARIES_PAR_ENTREE)]
    return details
