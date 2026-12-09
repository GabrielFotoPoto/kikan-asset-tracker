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

"""`tickets.nettoyer_texte` retire les caracteres bidirectionnels et invisibles cote serveur, quelle que soit l'entree :
portail, API v1 (PUT /v1/tickets/{id_externe}), mail. Titre, description, messages (reponses) et notes internes d'un ticket
passent tous par cette meme fonction (`creer_ticket`, `ajouter_commentaire`) : la couvrir ici couvre ces quatre chemins sans
base de donnees. Donnees fictives uniquement (DEMO-*). ASCII strict : les caracteres testes sont des echappements
unicode (barre oblique inverse suivie de u), jamais des caracteres litteraux."""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app.tickets import nettoyer_texte  # noqa: E402

BIDI_ET_INVISIBLES = [
    "\u202e", "\u200b", "\u2066", "\u2067", "\u2068", "\u2069", "\u061c",
    "\ufeff", "\u2060", "\u00ad",
]


@pytest.mark.parametrize("caractere", BIDI_ET_INVISIBLES)
def test_caractere_bidi_ou_invisible_retire(caractere):
    brut = f"DEMO {caractere}titre inverse{caractere} fin"
    assert caractere not in nettoyer_texte(brut, 200, champ="titre")


def test_titre_u202e_complet_retire_sans_tromper_laffichage():
    # U+202E (RLO) inverserait visuellement "exe.erocs" en "scorse.exe" sans le retrait.
    brut = "DEMO-PIECE\u202eexe.erocs"
    assert nettoyer_texte(brut, 200, champ="titre") == "DEMO-PIECEexe.erocs"


def test_description_avec_plusieurs_caracteres_bidi_et_invisibles():
    brut = "DEMO \u200b\u2066\u2069\u061c\u202e description"
    assert nettoyer_texte(brut, 5000, champ="description") == "DEMO  description"


def test_texte_normal_accentue_et_emoji_intact():
    brut = "Ecran casse a l'entrepot \U0001f642 DEMO-\u00e9\u00e0\u00e7"
    assert nettoyer_texte(brut, 200, champ="titre") == brut


def test_retours_a_la_ligne_de_la_description_intacts():
    brut = "Ligne 1\nLigne 2\n\nLigne 4 apres une ligne vide"
    assert nettoyer_texte(brut, 5000, champ="description") == brut


def test_requis_vide_apres_assainissement_refuse():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        nettoyer_texte("\u202e\u200b", 200, requis=True, champ="titre")
    assert exc.value.status_code == 422


def test_titre_uniquement_invisibles_sans_chasse_refuse():
    # U+FEFF (BOM), U+2060 (jointeur sans chasse) et U+00AD (trait d'union conditionnel) :
    # visuellement vide a l'ecran, mais non vide avant assainissement.
    from fastapi import HTTPException
    sans_chasse = chr(0xFEFF) + chr(0x2060) + chr(0xAD)
    with pytest.raises(HTTPException) as exc:
        nettoyer_texte(sans_chasse, 200, requis=True, champ="titre")
    assert exc.value.status_code == 422


def test_none_non_requis_reste_none():
    assert nettoyer_texte(None, 200, champ="description") is None


def test_emoji_famille_avec_zwj_intact():
    # Famille (homme, femme, fille) liee par des ZWJ (U+200D) : la sequence doit rester entiere.
    zwj = chr(0x200D)
    brut = "DEMO " + chr(0x1F468) + zwj + chr(0x1F469) + zwj + chr(0x1F467) + " photo"
    assert nettoyer_texte(brut, 200, champ="titre") == brut


def test_emoji_drapeau_arc_en_ciel_avec_variation_selector_intact():
    # Drapeau blanc + U+FE0F (variation selector emoji) : sequence a conserver telle quelle.
    brut = "DEMO " + chr(0x1F3F3) + chr(0xFE0F) + " incident"
    assert nettoyer_texte(brut, 200, champ="titre") == brut


def test_texte_arabe_intact():
    # "al-arabiya" (l'arabe), en echappements unicode pour rester en ASCII strict.
    arabe = "".join(chr(c) for c in (0x0627, 0x0644, 0x0639, 0x0631, 0x0628, 0x064A, 0x0629))
    brut = arabe + " DEMO-1"
    assert nettoyer_texte(brut, 200, champ="titre") == brut


def test_texte_hebreu_intact():
    # "ivrit" (l'hebreu), en echappements unicode pour rester en ASCII strict.
    hebreu = "".join(chr(c) for c in (0x05E2, 0x05D1, 0x05E8, 0x05D9, 0x05EA))
    brut = hebreu + " DEMO-1"
    assert nettoyer_texte(brut, 200, champ="titre") == brut
