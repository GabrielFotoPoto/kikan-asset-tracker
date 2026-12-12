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

"""Preuve de couverture des 8 relais parametrage / apparence / exploitation (issue #539, lot L24c)."""
import ast
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI, HTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException

import app
from app.codes_erreurs import (
    _alias_modules_importes,
    _constantes_chaines_de_module,
    _constantes_importees_par_nom,
    _resoudre_fstring,
    _resoudre_valeur_chaine,
    code_pour_message,
    extraire_appels_a_message_hors_v1,
)
from tests.test_codes_erreurs import MESSAGES_NON_LITTERAUX_EN_ATTENTE, _appeler_asgi

# Utiliser le paquet installe (compatible runner ET conteneur pytest_backend ou tests/ est dans /tmp/ut).
DOSSIER_APP = Path(app.__file__).resolve().parent


def _extraire_messages_exception(fichier: Path, nom_exception: str) -> list[tuple[int, str]]:
    """Extrait par AST chaque message passe a `nom_exception(...)` dans un module."""
    source = fichier.read_text(encoding="utf-8")
    arbre = ast.parse(source)
    alias_modules = _alias_modules_importes(arbre, fichier)
    constantes = _constantes_chaines_de_module(arbre, fichier, _constantes_importees_par_nom(arbre, fichier))
    resultats: list[tuple[int, str]] = []
    for noeud in ast.walk(arbre):
        if not isinstance(noeud, ast.Call):
            continue
        fn = noeud.func
        nom = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
        if nom != nom_exception or not noeud.args:
            continue
        arg = noeud.args[0]
        if isinstance(arg, ast.JoinedStr):
            resolu = _resoudre_fstring(arg)
            assert resolu is not None, f"{fichier.name}:{noeud.lineno}: f-string {nom_exception} non couverte"
            resultats.append((noeud.lineno, resolu))
            continue
        valeur = _resoudre_valeur_chaine(arg, constantes, alias_modules)
        assert valeur is not None, f"{fichier.name}:{noeud.lineno}: {nom_exception} non resolu statiquement"
        resultats.append((noeud.lineno, valeur))
    assert resultats, f"Aucun appel {nom_exception} trouve dans {fichier.name}"
    return resultats


def test_relais_l24c_retires_de_la_liste_dattente():
    """Critere 1 : les 7 relais resolus ne sont plus en attente et sont couverts par l'AST ;
    seul le relai CharteError d'apparence_chartes_api.py reste en attente (prouve par test exhaustif)."""
    fichiers_sans_attente = {
        "routers/parametres.py",
        "parametrage_service.py",
        "exploitation_actions.py",
    }
    en_attente_perimetre = [
        (chemin, ligne)
        for chemin, ligne in MESSAGES_NON_LITTERAUX_EN_ATTENTE
        if chemin in fichiers_sans_attente or chemin == "apparence_chartes_api.py"
    ]
    assert [c for c, _ in en_attente_perimetre] == ["apparence_chartes_api.py"], (
        f"Entrees inattendues dans MESSAGES_NON_LITTERAUX_EN_ATTENTE : {en_attente_perimetre}"
    )

    occurrences = extraire_appels_a_message_hors_v1(DOSSIER_APP)
    for occ in occurrences:
        if occ.chemin in fichiers_sans_attente:
            assert occ.raison_non_resolu is None, f"{occ.chemin}:{occ.ligne}: {occ.raison_non_resolu}"
            assert not occ.est_fstring_non_couverte, f"{occ.chemin}:{occ.ligne}: f-string non couverte"
            assert code_pour_message(occ.message) is not None, f"{occ.chemin}:{occ.ligne}: {occ.message!r}"
        elif occ.chemin == "apparence_chartes_api.py" and occ.raison_non_resolu is not None:
            assert (occ.chemin, occ.ligne) == en_attente_perimetre[0]


def test_tous_les_logo_error_sont_au_registre_et_traduits():
    """Chaque LogoError de pdf_template.py est au registre et relaye sans fuite par les deux adaptateurs."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app import apparence_chartes_api, arrivees, pdf_template
    from app.routers import parametres

    occurrences = _extraire_messages_exception(DOSSIER_APP / "pdf_template.py", "LogoError")
    messages = sorted({msg for _, msg in occurrences})
    assert len(messages) >= 6
    for msg in messages:
        assert code_pour_message(msg) is not None, f"LogoError absent du registre : {msg!r}"

    # Cas reels pour verifier les deux helpers _sanitizer_logo avec la vraie valeur de MAX_W/MAX_H
    messages_runtime = [
        "Image trop volumineuse (300 Ko maximum)",
        "Format attendu : PNG ou JPEG",
        "Image illisible",
        "Dimensions trop petites",
        "Image trop volumineuse apr\u00e8s traitement",
        f"Dimensions trop grandes (maximum {pdf_template.MAX_W} x {pdf_template.MAX_H} pixels)",
    ]
    for msg in messages_runtime:
        assert code_pour_message(msg) is not None
        with patch.object(pdf_template, "sanitize_logo", side_effect=pdf_template.LogoError(msg)):
            with pytest.raises(arrivees.Refus) as exc_api:
                apparence_chartes_api._sanitizer_logo("x")
            assert exc_api.value.code == 422
            assert exc_api.value.message == msg

            with pytest.raises(HTTPException) as exc_web:
                parametres._sanitizer_logo("x")
            assert exc_web.value.status_code == 400
            assert exc_web.value.detail == msg


def test_tous_les_charte_error_sont_au_registre():
    """Preuve exhaustive de l'entree restante (apparence_chartes_api.py, CharteError) :
    100 % des CharteError de charte.py et docx_convert.py sont au registre."""
    for nom_fichier in ("charte.py", "docx_convert.py"):
        occurrences = _extraire_messages_exception(DOSSIER_APP / nom_fichier, "CharteError")
        for ligne, msg in occurrences:
            assert code_pour_message(msg) is not None, f"{nom_fichier}:{ligne}: CharteError absent du registre ({msg!r})"


def test_verifier_admin_statut_texte_et_neutralite():
    """Relai 1 : _verifier_admin renvoie toujours 403 et les memes constantes neutres."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app import apparence_chartes_api, arrivees, parametrage_regles as regles
    from app.scope import Scope

    scope_global = Scope(globale=True)
    scope_limite = Scope(globale=False, ids=frozenset({1}))

    for profil, scope, lecture, attendu in (
        ("outil", scope_global, False, regles.ECRITURE_HUMAINE),
        ("rh", scope_global, True, regles.ECRITURE_HUMAINE),
        ("informatique", scope_limite, False, regles.PORTEE_GLOBALE_REQUISE),
        ("informatique", scope_limite, True, regles.PORTEE_GLOBALE_REQUISE),
    ):
        with pytest.raises(arrivees.RefusDeRole) as exc:
            apparence_chartes_api._verifier_admin(profil, scope, lecture=lecture)
        assert exc.value.code == 403
        assert exc.value.message == attendu
        assert code_pour_message(exc.value.message) == "droits_insuffisants"


def test_relais_tickets_parametrage_service_statut_et_texte():
    """Relai 7 : _valider_code_nature et _nettoyer_libelle_nature conservent 422 et le texte exact."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app import arrivees, parametrage_service

    with pytest.raises(arrivees.Refus) as exc_code:
        parametrage_service._valider_code_nature("INVALID!")
    assert exc_code.value.code == 422
    assert exc_code.value.message == "Code nature invalide (snake_case, 2 \u00e0 40 caract\u00e8res)"
    assert code_pour_message(exc_code.value.message) == "ticket_nature_code_invalide"

    with pytest.raises(arrivees.Refus) as exc_vide:
        parametrage_service._nettoyer_libelle_nature("   ")
    assert exc_vide.value.code == 422
    assert exc_vide.value.message == "libelle obligatoire"
    assert code_pour_message(exc_vide.value.message) == "champ_obligatoire"

    with pytest.raises(arrivees.Refus) as exc_long:
        parametrage_service._nettoyer_libelle_nature("a" * 101)
    assert exc_long.value.code == 422
    assert exc_long.value.message == "libelle trop long (max 100 caract\u00e8res)"
    assert code_pour_message(exc_long.value.message) == "champ_trop_long"


def test_relais_mail_admin_exploitation_actions_statut_et_texte():
    """Relai 8 : _appliquer_reglages conserve le statut 409 et le texte exact des 4 refus mail_admin."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app import arrivees, exploitation_actions
    from app.routers import mail_admin

    cas = (
        ("Nom de serveur invalide", "mail_serveur_invalide"),
        ("Adresse d'exp\u00e9diteur invalide", "mail_expediteur_invalide"),
        ("Adresse de liste invalide", "mail_liste_invalide"),
        ("Le serveur et l'exp\u00e9diteur sont requis pour activer les e-mails", "mail_serveur_expediteur_requis"),
    )
    for detail, code_attendu in cas:
        with patch.object(mail_admin, "appliquer_config", side_effect=HTTPException(400, detail)):
            with pytest.raises(arrivees.Refus) as exc:
                exploitation_actions._appliquer_reglages(None, {}, {})
            assert exc.value.code == 409
            assert exc.value.message == detail
            assert code_pour_message(exc.value.message) == code_attendu


def test_refus_perimetre_corps_et_statut_hors_v1_vs_v1():
    """Critere 2 : un refus du perimetre garde statut et detail identiques ; code ajoute hors /v1, jamais sur /v1."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.main import http_exception_handler
    from app.routers import parametres

    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @test_app.get("/demo/logo")
    def route_logo():
        parametres._sanitizer_logo("not-base64!")

    @test_app.get("/v1/demo/logo")
    def route_logo_v1():
        parametres._sanitizer_logo("not-base64!")

    @test_app.get("/demo/mail")
    def route_mail():
        raise HTTPException(409, "Nom de serveur invalide")

    @test_app.get("/v1/demo/mail")
    def route_mail_v1():
        raise HTTPException(409, "Nom de serveur invalide")

    statut, _, corps = _appeler_asgi(test_app, "/demo/logo")
    assert statut == 400
    assert json.loads(corps) == {"detail": "Image illisible", "code": "logo_illisible"}

    statut_v1, _, corps_v1 = _appeler_asgi(test_app, "/v1/demo/logo")
    assert statut_v1 == 400
    assert json.loads(corps_v1) == {"detail": "Image illisible"}

    statut_m, _, corps_m = _appeler_asgi(test_app, "/demo/mail")
    assert statut_m == 409
    assert json.loads(corps_m) == {"detail": "Nom de serveur invalide", "code": "mail_serveur_invalide"}

    statut_mv1, _, corps_mv1 = _appeler_asgi(test_app, "/v1/demo/mail")
    assert statut_mv1 == 409
    assert json.loads(corps_mv1) == {"detail": "Nom de serveur invalide"}


def test_logo_error_inconnu_garde_statut_et_masque_details():
    """GIVEN un LogoError au message inconnu WHEN on depose le logo THEN statut 422/400 conserve, message generique code et sans str(exc)."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app import apparence_chartes_api, arrivees, pdf_template
    from app.main import http_exception_handler
    from app.routers import parametres

    secret_interne = "erreur PIL interne non repertoriee"
    with patch.object(pdf_template, "sanitize_logo", side_effect=pdf_template.LogoError(secret_interne)):
        with pytest.raises(arrivees.Refus) as exc_api:
            apparence_chartes_api._sanitizer_logo("x")
        assert exc_api.value.code == 422
        assert exc_api.value.message == "Image illisible"
        assert code_pour_message(exc_api.value.message) == "logo_illisible"
        assert secret_interne not in exc_api.value.message

        with pytest.raises(HTTPException) as exc_web:
            parametres._sanitizer_logo("x")
        assert exc_web.value.status_code == 400
        assert exc_web.value.detail == "Image illisible"
        assert code_pour_message(exc_web.value.detail) == "logo_illisible"
        assert secret_interne not in exc_web.value.detail

        test_app = FastAPI()
        test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)

        @test_app.get("/demo/logo-inconnu")
        def route_logo_inconnu():
            parametres._sanitizer_logo("x")

        statut, _, corps = _appeler_asgi(test_app, "/demo/logo-inconnu")
        assert statut == 400
        assert json.loads(corps) == {"detail": "Image illisible", "code": "logo_illisible"}
        assert secret_interne.encode() not in corps

