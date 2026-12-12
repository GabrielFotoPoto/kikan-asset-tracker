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

"""Tests des codes d'erreur du lot L16e : tickets, pieces jointes, affectations (issue #539).

Criteres (GIVEN/WHEN/THEN) :
- C1 : GIVEN les 30 messages de L16e WHEN on cherche leur code THEN chacun en a un stable, sans valeur saisie ;
- C2 : GIVEN une erreur L16e hors /v1 WHEN le gestionnaire repond THEN le corps francais est inchange, plus "code" ;
- C3 : GIVEN un ticket inexistant ou hors droits, ou une ecriture securite sans compte informatique WHEN l'erreur
  est produite THEN les codes neutres existants sont reutilises (aucune fuite d'existence) ;
- C4 : tous les codes figurent dans frontend/src/i18n/{fr,en}/erreurs.js ;
- C5 : /v1 ne recoit jamais "code" ;
- C6 : tickets_securite_api.py n'est plus en attente de suivi (les autres fichiers restent listes tant que le test
  AST ne reconnait pas les f-strings couvertes par MOTIFS : lot L16b2).
"""
import json

import pytest
from fastapi import HTTPException

from app.codes_erreurs import FORMAT_CODE, code_pour_message
from tests.test_codes_erreurs import (
    CLE_CODE_JS,
    FICHIERS_EN_ATTENTE_SUIVI_REFUS,
    RACINE_DEPOT,
    _appeler_asgi,
    _construire_app_test,
)

CAS_MESSAGES = [
    # attachments.py
    ("Image invalide ou refus\u00e9e : ValueError", "piece_jointe_image_invalide"),
    ("Fichier trop volumineux (max 10 Mio)", "piece_jointe_trop_volumineuse"),
    ("Format de fichier interdit (.exe)", "piece_jointe_format_interdit"),
    ("Fichier trop volumineux apr\u00e8s traitement (max 10 Mio)", "piece_jointe_trop_volumineuse_apres_traitement"),
    ("Quota atteint (5 pi\u00e8ces jointes maximum)", "piece_jointe_quota_atteint"),
    # tickets.py
    ("titre obligatoire", "champ_obligatoire"),
    ("description trop long (max 5000 caract\u00e8res)", "champ_trop_long"),
    ("Fen\u00eatre de regroupement de campagne hors bornes (0 pour d\u00e9sactiver, ou 1 \u00e0 72 h)",
     "ticket_campagne_fenetre_hors_bornes"),
    ("Seuil de regroupement de campagne hors bornes (2 \u00e0 100 mails)", "ticket_campagne_seuil_hors_bornes"),
    ("D\u00e9lai de cl\u00f4ture auto hors bornes (0 \u00e0 365 jours)", "ticket_cloture_auto_hors_bornes"),
    ("D\u00e9lai cible 'critique' hors bornes (1 \u00e0 720 h)", "ticket_delai_cible_hors_bornes"),
    ("Taille max PJ hors bornes (1 \u00e0 50 Mio)", "ticket_pj_taille_max_hors_bornes"),
    ("Plafond global PJ hors bornes (100 \u00e0 10000 Mio)", "ticket_pj_plafond_global_hors_bornes"),
    ("Transition interdite : ferme -> en_cours", "ticket_transition_interdite"),
    ("Transition s\u00e9curit\u00e9 interdite : aucun -> incident", "ticket_securite_transition_interdite"),
    # tickets_securite_api.py
    ("Aucun champ \u00e0 modifier", "aucun_champ_a_modifier"),
    # deja couverts (exact ou motif) : assignments, besoins, previsions, rules
    ("Actif 42 introuvable", "actif_introuvable"),
    ("Le besoin 17 est d\u00e9j\u00e0 clos", "besoin_deja_clos"),
    ("La p\u00e9riode ne peut pas d\u00e9passer 60 mois", "previsions_periode_trop_longue"),
    ("Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9 : DEMO-SN-01", "numero_serie_deja_utilise"),
]


def test_c1_chaque_message_l16e_a_un_code_stable_sans_valeur_saisie():
    for message, attendu in CAS_MESSAGES:
        code = code_pour_message(message)
        assert code == attendu, f"{message!r} -> {code!r} (attendu {attendu!r})"
        assert FORMAT_CODE.match(code)
        for valeur in ("10", "5000", "exe", "valueerror", "critique", "demo", "ferme", "incident"):
            assert valeur not in code, f"Valeur {valeur!r} dans {code!r}"


def test_c1_motifs_refusent_les_messages_hors_forme():
    assert code_pour_message("Quota atteint (abc pi\u00e8ces jointes maximum)") is None
    assert code_pour_message("Transition interdite : Ferm\u00e9 -> en_cours") is None


def test_c3_droits_et_existence_gardent_les_codes_neutres():
    assert code_pour_message("Ticket introuvable") == "ticket_introuvable"
    assert code_pour_message("Pi\u00e8ce jointe introuvable") == "piece_jointe_introuvable"
    ecriture = (
        "La qualification et l'instruction s\u00e9curit\u00e9 d'un ticket exigent une validation humaine par un "
        "compte informatique (jeton assistant sous d\u00e9l\u00e9gation)"
    )
    assert code_pour_message(ecriture) == "droits_insuffisants"


def test_c2_et_c5_corps_francais_identique_plus_code_hors_v1_et_rien_sur_v1():
    app_test = _construire_app_test()
    message = "Quota atteint (5 pi\u00e8ces jointes maximum)"

    @app_test.get("/demo/l16e")
    def route_ecran():
        raise HTTPException(409, message)

    @app_test.get("/v1/demo/l16e")
    def route_v1():
        raise HTTPException(409, message)

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16e")
    assert statut == 409
    assert json.loads(corps) == {"detail": message, "code": "piece_jointe_quota_atteint"}
    statut_v1, _, corps_v1 = _appeler_asgi(app_test, "/v1/demo/l16e")
    assert statut_v1 == 409
    assert json.loads(corps_v1) == {"detail": message}


def test_c4_codes_l16e_dans_les_dictionnaires_fr_et_en():
    dossier = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier.is_dir():
        pytest.skip("frontend/ absent dans l'image backend")
    codes = {code for _, code in CAS_MESSAGES}
    for langue in ("fr", "en"):
        cles = set(CLE_CODE_JS.findall((dossier / langue / "erreurs.js").read_text(encoding="utf-8")))
        assert not codes - cles, f"Codes absents de i18n/{langue}/erreurs.js : {sorted(codes - cles)}"


def test_c6_tickets_securite_api_retire_de_la_liste_d_attente():
    assert "tickets_securite_api.py" not in FICHIERS_EN_ATTENTE_SUIVI_REFUS
