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

"""Tests du lot L17a (#539) : couverture prouvable des relais RH, postes, besoins et remises.

Verifie :
- les 15 entrees retirees ne sont plus dans MESSAGES_NON_LITTERAUX_EN_ATTENTE ;
- chaque constante de relais correspond exactement a sa source (texte inchange) ;
- exhaustivite des exceptions relayees (BesoinInvalide, DONNEE_INVALIDE, SignatureImageError) ;
- statut et corps identiques hors champ code pour les refus 403/404 du perimetre (et sans code sur /v1).
"""
import ast
import json
import os
from pathlib import Path

os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")

import pytest
from fastapi import FastAPI, HTTPException

from app import arrivees, besoins_service, docname, integration, parametrage_regles, postes_api, remise_api, remise_service
from app.codes_erreurs import code_pour_message
from app.models import MOTIFS_NON_RESTITUTION
from tests.test_codes_erreurs import (
    MESSAGES_NON_LITTERAUX_EN_ATTENTE,
    _appeler_asgi,
)

DOSSIER_APP = Path(__file__).resolve().parents[1] / "app"

FICHIERS_L17A = frozenset({
    "arrivees.py",
    "besoins_api.py",
    "routers/besoins.py",
    "comptes_entites_actions.py",
    "postes_api.py",
    "remise_api.py",
    "remise_service.py",
    "routers/assignments.py",
})


def test_l17a_entrees_en_attente_reduites_aux_seuls_relais_dynamiques():
    """GIVEN les 15 relais resolus WHEN on inspecte MESSAGES_NON_LITTERAUX_EN_ATTENTE
    THEN seules les 6 entrees multi-messages/dynamiques restent pour le perimetre L17a."""
    restantes = {(c, l) for c, l in MESSAGES_NON_LITTERAUX_EN_ATTENTE if c in FICHIERS_L17A}
    fichiers_zero = {
        "arrivees.py",
        "besoins_api.py",
        "routers/besoins.py",
        "remise_api.py",
        "remise_service.py",
    }
    assert {c for c, _ in restantes}.isdisjoint(fichiers_zero), (
        f"Entrees inattendues encore en attente : {sorted(restantes)}"
    )
    assert len(restantes) == 6, f"Attendu 6 entrees restantes dans le perimetre L17a, trouve {sorted(restantes)}"


def test_l17a_constantes_relais_identiques_aux_sources():
    """Les constantes nommees utilisees dans les relais conservent exactement le texte d'origine."""
    assert arrivees.MATRICULE_DEJA_UTILISE == integration.DEJA_UTILISE["matricule"]
    assert arrivees.EMAIL_DEJA_UTILISE == integration.DEJA_UTILISE["email"]
    with pytest.raises(ValueError) as err_acr:
        docname.normaliser_acronyme("AB")
    assert arrivees.ACRONYME_INVALIDE == str(err_acr.value)

    assert remise_service.MOTIF_INVALIDE == (
        "Motif invalide : doit \xeatre parmi " + ", ".join(MOTIFS_NON_RESTITUTION)
    )
    assert code_pour_message(remise_service.MOTIF_INVALIDE) == "remise_motif_non_restitution_invalide"
    assert code_pour_message(postes_api.DEMANDE_PROPRE_INTERDITE) == "droits_insuffisants"
    assert code_pour_message(postes_api.DEMANDE_INTROUVABLE) == "demande_introuvable"


def test_l17a_besoin_invalide_exhaustif():
    """Tous les raise BesoinInvalide de besoins_service.py utilisent CATEGORIE_INCONNUE ou GAMME_INCONNUE."""
    arbre = ast.parse((DOSSIER_APP / "besoins_service.py").read_text(encoding="utf-8"))
    arguments = set()
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Raise) and isinstance(noeud.exc, ast.Call):
            fn = noeud.exc.func
            nom = fn.id if isinstance(fn, ast.Name) else None
            if nom == "BesoinInvalide" and noeud.exc.args:
                arg = noeud.exc.args[0]
                assert isinstance(arg, ast.Name), f"Argument inattendu pour BesoinInvalide ligne {noeud.lineno}"
                arguments.add(arg.id)
    assert arguments == {"CATEGORIE_INCONNUE", "GAMME_INCONNUE"}
    assert code_pour_message(besoins_service.CATEGORIE_INCONNUE) is not None
    assert code_pour_message(besoins_service.GAMME_INCONNUE) is not None


def test_l17a_contrat_v1_couvre_tous_les_donnee_invalide():
    """remise_api._contrat_v1 traduit en 422 tous les Refus(DONNEE_INVALIDE, ...) de remise_service."""
    messages = (
        remise_service.BESOIN_INVALIDE,
        remise_service.CHARTE_INVALIDE,
        remise_service.MATERIEL_REQUIS,
        remise_service.MOTIF_INVALIDE,
    )
    for msg in messages:
        traduit = remise_api._contrat_v1(arrivees.Refus(remise_service.DONNEE_INVALIDE, msg))
        assert traduit.code == 422
        assert traduit.message == msg
        assert code_pour_message(msg) is not None

    refus_409 = arrivees.Refus(409, remise_service.NON_DETENU)
    assert remise_api._contrat_v1(refus_409) is refus_409


def test_l17a_signature_image_error_tous_au_registre():
    """Preuve AST : chaque raise SignatureImageError de signature_image.py a un code au registre."""
    arbre = ast.parse((DOSSIER_APP / "signature_image.py").read_text(encoding="utf-8"))
    messages = []
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Raise) and isinstance(noeud.exc, ast.Call):
            fn = noeud.exc.func
            nom = fn.id if isinstance(fn, ast.Name) else None
            if nom == "SignatureImageError" and noeud.exc.args:
                arg = noeud.exc.args[0]
                assert isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                messages.append(arg.value)
    assert messages, "Aucun SignatureImageError trouve dans signature_image.py"
    manquants = [m for m in messages if code_pour_message(m) is None]
    assert not manquants, f"Messages SignatureImageError absents du registre : {manquants}"


def test_l17a_refus_403_404_perimetre_statut_et_corps_inchanges():
    """GIVEN un refus 403/404 du perimetre L17a WHEN il est renvoye
    THEN statut et corps sont identiques a avant hors champ code (et sans code sur /v1)."""
    from starlette.exceptions import HTTPException as StarletteHTTPException
    from app.main import http_exception_handler

    app_test = FastAPI()
    app_test.add_exception_handler(StarletteHTTPException, http_exception_handler)

    cas = [
        ("ecriture-humaine", 403, parametrage_regles.ECRITURE_HUMAINE, "droits_insuffisants"),
        ("portee-globale", 403, parametrage_regles.PORTEE_GLOBALE_REQUISE, "droits_insuffisants"),
        ("propre-demande", 403, postes_api.DEMANDE_PROPRE_INTERDITE, "droits_insuffisants"),
        ("demande-introuvable", 404, postes_api.DEMANDE_INTROUVABLE, "demande_introuvable"),
        ("document-introuvable", 404, remise_service.DOCUMENT_INTROUVABLE, "document_scelle_introuvable"),
    ]

    for slug, statut_attendu, message, _ in cas:
        def _faire_route(s: int, m: str):
            def _route():
                raise HTTPException(s, m)
            return _route

        app_test.add_api_route(f"/demo/l17a-{slug}", _faire_route(statut_attendu, message), methods=["GET"])
        app_test.add_api_route(f"/v1/demo/l17a-{slug}", _faire_route(statut_attendu, message), methods=["GET"])

    for slug, statut_attendu, message, code_attendu in cas:
        statut, _, corps = _appeler_asgi(app_test, f"/demo/l17a-{slug}")
        assert statut == statut_attendu
        assert json.loads(corps) == {"detail": message, "code": code_attendu}

        statut_v1, _, corps_v1 = _appeler_asgi(app_test, f"/v1/demo/l17a-{slug}")
        assert statut_v1 == statut_attendu
        assert json.loads(corps_v1) == {"detail": message}
