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

"""Tests des codes d'erreur du lot L16 : materiel, personnes, postes (issue #539).

Verifie :
- C1 : les 10 fichiers de L16 sont retires de FICHIERS_EN_ATTENTE_LOTS et chaque routeur
  possede son module sous backend/app/codes/ ;
- C2 : les messages statiques, de services metier et en f-string de L16 produisent un code
  stable en snake_case ASCII, sans jamais inclure de valeur saisie ni d'identifiant ;
- C3 : les 404 d'existence/perimetre et les 403 de droits gardent les codes neutres existants
  ("introuvable" et "droits_insuffisants") ;
- C4 : tous les codes backend (exact + motifs) figurent dans frontend/src/i18n/{fr,en}/erreurs.js ;
- C5 : aucune reponse sous /v1 ne recoit de champ code.
"""
import importlib
import json
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.codes_erreurs import FORMAT_CODE, code_pour_message
from tests.test_codes_erreurs import (
    CLE_CODE_JS,
    FICHIERS_EN_ATTENTE_LOTS,
    RACINE_DEPOT,
    _appeler_asgi,
    _construire_app_test,
)

MODULES_L16 = (
    "applications",
    "assets",
    "assignments",
    "besoins",
    "entites",
    "lifecycle",
    "portail",
    "postes",
    "previsions",
    "rules",
)

FICHIERS_L16 = (
    "besoins_regles.py",
    "routers/applications.py",
    "routers/assets.py",
    "routers/assignments.py",
    "routers/besoins.py",
    "routers/entites.py",
    "routers/lifecycle.py",
    "routers/portail.py",
    "routers/postes.py",
    "routers/previsions.py",
    "rules.py",
)


def test_c1_fichiers_l16_retires_et_un_module_par_routeur():
    for chemin in FICHIERS_L16:
        assert chemin not in FICHIERS_EN_ATTENTE_LOTS, f"{chemin} encore en attente"
    for nom in MODULES_L16:
        mod = importlib.import_module(f"app.codes.{nom}")
        assert isinstance(getattr(mod, "CODES", None), dict), f"CODES absent de app.codes.{nom}"


def test_c2_messages_metier_et_fstrings_l16_sans_fuite_de_valeur():
    cas = [
        # assignments + signature_image + remise_service
        ("L'\u00e9change concerne un salari\u00e9 en poste (statut actif)", "echange_salarie_non_actif"),
        ("Deux devenirs diff\u00e9rents pour le mat\u00e9riel 42", "echange_devenirs_contradictoires"),
        ("Le besoin 17 est d\u00e9j\u00e0 clos", "besoin_deja_clos"),
        ("Actif 42 d\u00e9j\u00e0 affect\u00e9", "actif_deja_affecte"),
        ("Actif 42 r\u00e9form\u00e9 : il ne peut pas \u00eatre remis", "actif_reforme_remise_impossible"),
        ("Mat\u00e9riel DEMO-PC-01 non restitu\u00e9 : il ne peut pas \u00eatre remis", "materiel_non_restitue_remise_impossible"),
        ("Le mat\u00e9riel 42 n'est pas d\u00e9tenu par ce salari\u00e9", "materiel_non_detenu_par_salarie"),
        ("Signature vide ou trop courte", "signature_vide_ou_trop_courte"),
        ("Cette remise est d\u00e9j\u00e0 sign\u00e9e", "remise_deja_signee"),
        # assets + regles_materiel + duplication
        ("Champs obligatoires manquants : type ; num\u00e9ro de s\u00e9rie ou identifiant interne",
         "materiel_type_et_identifiant_manquants"),
        ("Cet actif est affect\u00e9 : il se lib\u00e8re par la restitution du salari\u00e9",
         "materiel_affecte_liberation_par_restitution"),
        ("Une valeur vient d'\u00eatre utilis\u00e9e par une autre saisie : relancez la duplication.",
         "duplication_valeur_prise"),
        # postes + postes_demandes
        ("Code d\u00e9j\u00e0 utilis\u00e9 par le poste ZZ-QUAI", "poste_code_deja_utilise"),
        ('"agent de quai" est d\u00e9j\u00e0 port\u00e9 par le poste ZZ-QUAI', "poste_nom_deja_porte"),
        ("Le nombre de salari\u00e9s concern\u00e9s a chang\u00e9 (12) : confirmez de nouveau", "poste_salaries_modifies"),
        ("Fichier illisible : encodage non reconnu (octet 5)", "postes_import_fichier_illisible"),
        ("Ce poste existe d\u00e9j\u00e0 : Agent de quai (ZZ-QUAI)", "poste_existe_deja"),
        ("Trop de demandes en attente : attendez leur traitement avant d'en faire une autre", "poste_trop_de_demandes"),
        # besoins + besoins_regles + besoins_service
        ("Ce besoin est pris en charge par l'informatique : il n'est plus modifiable par les RH",
         "besoin_pris_en_charge"),
        ("Cat\u00e9gorie de besoin inconnue : choisissez une cat\u00e9gorie de la liste", "besoin_categorie_inconnue"),
        # applications
        ("Application d\u00e9j\u00e0 pr\u00e9sente : ERP-DEMO", "application_deja_presente"),
        # entites + hierarchie_entites
        ("Entit\u00e9 parente inconnue : FILIALE-DEMO", "entite_parente_inconnue"),
        ("Cette parente cr\u00e9erait une boucle dans la hi\u00e9rarchie des entit\u00e9s", "entite_boucle_hierarchie"),
        # previsions
        ("La date de d\u00e9but est post\u00e9rieure \u00e0 la date de fin", "date_debut_apres_fin"),
        ("La p\u00e9riode ne peut pas d\u00e9passer 60 mois", "previsions_periode_trop_longue"),
        # lifecycle + depart_regles
        ("Aucun mat\u00e9riel \u00e0 restituer pour ce salari\u00e9", "restitution_aucun_materiel"),
        ("Impossible de cl\u00f4turer : il reste 3 mat\u00e9riel(s) affect\u00e9(s)", "depart_cloture_materiel_restant"),
        # portail
        ("Ce salari\u00e9 poss\u00e8de d\u00e9j\u00e0 un compte", "portail_salarie_deja_compte"),
        # rules (taken + refuse_delete)
        ("Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9 : DEMO-SN-01", "numero_serie_deja_utilise"),
        ("Identifiant interne d\u00e9j\u00e0 utilis\u00e9 : DEMO-PC-01", "identifiant_interne_deja_utilise"),
        ("Code d'entit\u00e9 d\u00e9j\u00e0 utilis\u00e9 : FILIALE-DEMO", "code_entite_deja_utilise"),
        ("Suppression impossible : cet actif est utilis\u00e9(e) par 2 affectation(s). "
         "Un actif d\u00e9j\u00e0 remis se conserve : passez-le au statut r\u00e9form\u00e9.",
         "suppression_actif_deja_remis"),
        ("Suppression impossible : cette application est utilis\u00e9(e) par 4 acc\u00e8s attribu\u00e9(s). "
         "D\u00e9sactivez l'application (actif = non) plut\u00f4t que de la supprimer.",
         "suppression_application_utilisee"),
        ("Suppression impossible : cette entit\u00e9 est utilis\u00e9(e) par 1 salari\u00e9(s). "
         "D\u00e9sactivez l'entit\u00e9 (actif = non) plut\u00f4t que de la supprimer.",
         "suppression_entite_utilisee"),
    ]
    marqueurs_saisis = ("42", "17", "12", "DEMO", "ZZ", "ERP", "FILIALE")
    for message, code_attendu in cas:
        code = code_pour_message(message)
        assert code == code_attendu, f"Message {message!r} -> {code!r} (attendu {code_attendu!r})"
        assert FORMAT_CODE.match(code)
        for marqueur in marqueurs_saisis:
            assert marqueur.lower() not in code, f"Valeur saisie {marqueur!r} presente dans {code!r}"


def test_c3_neutralite_404_et_403_sur_tous_les_routeurs_l16():
    # Meme code 404 neutre par ressource, que l'element soit hors perimetre ou inexistant.
    messages_404 = [
        ("Actif introuvable", "actif_introuvable"),
        ("Actif 99 introuvable", "actif_introuvable"),
        ("Affectation introuvable", "affectation_introuvable"),
        ("Ce mat\u00e9riel n'est d\u00e9tenu par aucun salari\u00e9", "materiel_sans_detenteur"),
        ("Document scell\u00e9 introuvable", "document_scelle_introuvable"),
        ("Poste introuvable", "poste_introuvable"),
        ("Demande introuvable", "demande_introuvable"),
        ("Besoin introuvable", "besoin_introuvable"),
        ("Application introuvable", "application_introuvable"),
        ("Entit\u00e9 introuvable", "entite_introuvable"),
        ("Salari\u00e9 introuvable", "salarie_introuvable"),
        ("Utilisateur introuvable", "utilisateur_introuvable"),
    ]
    for msg, attendu in messages_404:
        assert code_pour_message(msg) == attendu, f"404 inattendu pour {msg!r}"
    # Un actif par id (remise/echange) et un actif unitaire partagent le meme code sans l'id.
    assert code_pour_message("Actif introuvable") == code_pour_message("Actif 99 introuvable")

    messages_403_scope = [
        ("Entit\u00e9 hors de votre p\u00e9rim\u00e8tre", "entite_hors_perimetre"),
        ("Une entit\u00e9 de votre p\u00e9rim\u00e8tre est requise", "entite_perimetre_requise"),
    ]
    for msg, attendu in messages_403_scope:
        assert code_pour_message(msg) == attendu

    messages_403_droits = [
        "cr\u00e9ation d'entit\u00e9 r\u00e9serv\u00e9e aux comptes \u00e0 port\u00e9e globale",
        "Droits insuffisants pour ce statut : les RH ne peuvent qu'annuler un besoin",
        "Droits insuffisants pour changer le statut d'un besoin",
        "Droits insuffisants pour d\u00e9clarer un d\u00e9part",
        ("Vous ne pouvez pas traiter votre propre demande (y compris celle d'un jeton que vous avez cr\u00e9\u00e9 "
         "ou d\u00e9l\u00e9gu\u00e9) : un autre compte informatique doit le faire"),
    ]
    for msg in messages_403_droits:
        assert code_pour_message(msg) == "droits_insuffisants", f"403 non neutre pour {msg!r}"


def test_c4_tous_les_codes_exacts_et_motifs_dans_les_dictionnaires_frontend():
    from app.codes_erreurs import TOUS_LES_CODES

    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend")
    for code in TOUS_LES_CODES:
        assert FORMAT_CODE.match(code), f"Code mal forme : {code!r}"
    for langue in ("fr", "en"):
        fichier = dossier_i18n / langue / "erreurs.js"
        cles_js = set(CLE_CODE_JS.findall(fichier.read_text(encoding="utf-8")))
        absents = sorted(set(TOUS_LES_CODES) - cles_js)
        assert not absents, f"Codes absents de i18n/{langue}/erreurs.js : {absents}"


def test_c5_handler_hors_v1_et_isolation_v1_sur_fstring_l16():
    app_test = _construire_app_test()

    @app_test.get("/demo/l16-fstring")
    def route_ecran():
        raise HTTPException(409, "Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9 : DEMO-SN-99")

    @app_test.get("/v1/demo/l16-fstring")
    def route_v1():
        raise HTTPException(409, "Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9 : DEMO-SN-99")

    statut_ecran, _, corps_ecran = _appeler_asgi(app_test, "/demo/l16-fstring")
    assert statut_ecran == 409
    assert json.loads(corps_ecran) == {
        "detail": "Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9 : DEMO-SN-99",
        "code": "numero_serie_deja_utilise",
    }

    statut_v1, _, corps_v1 = _appeler_asgi(app_test, "/v1/demo/l16-fstring")
    assert statut_v1 == 409
    assert json.loads(corps_v1) == {
        "detail": "Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9 : DEMO-SN-99",
    }


def test_alignement_constantes_modules_regles_purs():
    """Garantit que les constantes des modules de regles purs de L16 restent alignees avec le registre."""
    from app import besoins_regles, depart_regles, duplication_materiel, hierarchie_entites, importer, remise_regles
    from app.codes_erreurs import assembler_motifs

    constantes = [
        besoins_regles.PRIS_EN_CHARGE,
        besoins_regles.RH_ANNULE_SEULEMENT,
        besoins_regles.CLOS,
        besoins_regles.DEJA_CE_STATUT,
        besoins_regles.SATISFAIT_PAR_REMISE,
        besoins_regles.PROFIL_REFUSE,
        depart_regles.DEJA_SORTI,
        depart_regles.PAS_EN_DEPART,
        depart_regles.DECLARATION_REFUSEE,
        depart_regles.CLOTURE_HUMAINE,
        depart_regles.materiel_restant(2),
        remise_regles.REMISE_HUMAINE,
        remise_regles.NON_RESTITUTION_HUMAINE,
        remise_regles.SALARIE_SORTI,
        remise_regles.PAS_EN_DEPART,
        hierarchie_entites.PROPRE_PARENT,
        hierarchie_entites.BOUCLE,
        importer.REFUS_ENTITE_PORTEE_LIMITEE,
        duplication_materiel.SOURCE_SANS_TYPE,
    ]
    for msg in constantes:
        assert code_pour_message(msg) is not None, f"Constante non enregistree : {msg!r}"

    with pytest.raises(ValueError, match="Motif non compile"):
        assembler_motifs([("mod_test", [("pas_un_pattern", "code_ok")])])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="invalide"):
        assembler_motifs([("mod_test", [(re.compile(r"^x$"), "Code-Invalide")])])

