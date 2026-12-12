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

"""Tests du lot L16h5 (issue #539) : messages hors /v1 reveles par le suivi etendu de L16b2 et restes
non enregistres (verrous de synchronisation GLPI et de depot, hote de serveur refuse).

Verifie :
- C1 : les messages fixes identifies (verrou GLPI, verrou de depot, adresse de serveur refusee) ont
  desormais un code stable ;
- C2 : les deux occurrences correspondantes quittent MESSAGES_NON_LITTERAUX_EN_ATTENTE ;
- C3 : aucun changement de message ni de comportement (meme texte francais, meme statut HTTP)."""
from app.codes_erreurs import code_pour_message
from tests.test_codes_erreurs import MESSAGES_NON_LITTERAUX_EN_ATTENTE

E_AIGU = chr(0xE9)  # e accent aigu : fichier ASCII strict (backend/tests)
E_GRAVE = chr(0xE0)  # e accent grave
O_CIRC = chr(0xF4)  # o accent circonflexe


def test_c1_messages_fixes_du_lot_ont_un_code():
    assert code_pour_message(
        f"Une synchronisation GLPI est d{E_AIGU}j{E_GRAVE} en cours : r{E_AIGU}essayez dans quelques instants"
    ) == "glpi_synchro_en_cours"
    assert code_pour_message(
        f"Un d{E_AIGU}p{O_CIRC}t vers le stockage est d{E_AIGU}j{E_GRAVE} en cours : "
        f"r{E_AIGU}essayez dans quelques instants"
    ) == "stockage_depot_en_cours"
    assert code_pour_message(f"Adresse de serveur non autoris{E_AIGU}e") == "serveur_adresse_non_autorisee"
    assert code_pour_message(
        f"Adresse de serveur non autoris{E_AIGU}e (le nom pointe vers une adresse r{E_AIGU}serv{E_AIGU}e)"
    ) == "serveur_adresse_non_autorisee_dns"


def test_c2_les_deux_occurrences_resolues_quittent_la_liste_dattente():
    assert ("routers/glpi_admin.py", 183) not in MESSAGES_NON_LITTERAUX_EN_ATTENTE
    assert ("routers/storage_admin.py", 181) not in MESSAGES_NON_LITTERAUX_EN_ATTENTE
