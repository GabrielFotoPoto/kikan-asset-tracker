# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Tests du lot L16h2 (issue #539, RGPD, revues, periodes, chartes et suppressions, T2).

Couvre :
- chaque refus remontant a l'utilisateur dans revues_rgpd_actions.py, revue_acces.py,
  routers/revue_periode.py, routers/policies.py et suppressions_api.py dispose d'un code stable ;
- aucune valeur saisie ni identifiant n'entre dans le code ;
- en fr hors /v1 : detail identique octet pour octet + champ code ;
- /v1 ne recoit jamais de champ code ;
- neutralite 403/404 sur les chemins reels (routers/policies.py upload_policy et
  suppressions_api.preparer) : aucune fuite d'existence hors perimetre ;
- coherence des codes L16h2 avec frontend/src/i18n/{fr,en}/erreurs.js (si frontend/ present).
"""
import asyncio
import io
import json
import os
import re
from pathlib import Path

os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")

import pytest
from fastapi import FastAPI, HTTPException, UploadFile
from sqlmodel import Session, SQLModel, create_engine
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import charte, depot_verrou, docx_convert, revues_rgpd_actions_regles as rgpd_regles
from app import suppressions_api, suppressions_regles
from app.codes_erreurs import FORMAT_CODE, TOUS_LES_CODES, code_pour_message
from app.models import Account, Asset, AssetStatus, Assignment, AssignmentAsset, Entite, User
from app.routers import policies as policies_router
from app.routers import revue_periode as revue_periode_router
from app.scope import Scope

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')

CODES_L16H2 = (
    "revue_lancement_en_cours",
    "rgpd_conservation_baisse_interdite",
    "rgpd_audit_illimite_api_interdit",
    "rgpd_audit_retention_hors_bornes",
    "rgpd_conservation_champ_inconnu",
    "rgpd_conservation_duree_refusee",
    "suppression_materiel_non_restitue_conserve",
    "suppression_materiel_deja_remis_reformer",
    "charte_fichier_vide",
    "charte_format_non_pris_en_charge",
    "charte_format_non_reconnu",
    "charte_pdf_protege_mot_de_passe",
    "charte_pdf_sans_page",
    "charte_pdf_trop_de_pages",
    "charte_pdf_illisible",
    "charte_pdf_incoherent",
    "charte_markdown_utf8_requis",
    "charte_markdown_trop_volumineux",
    "charte_word_archive_trop_volumineuse",
    "charte_word_illisible",
    "charte_word_format_invalide",
    "charte_word_macros_refusees",
    "charte_word_conversion_indisponible",
    "charte_word_conversion_impossible",
    "charte_word_conversion_delai_depasse",
    "charte_word_conversion_invalide",
)


def _construire_app_l16h2() -> FastAPI:
    from app.main import http_exception_handler

    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @test_app.get("/demo/l16h2-verrou-revue")
    def route_verrou_revue():
        raise HTTPException(409, depot_verrou.REVUE_LANCEMENT_EN_COURS)

    @test_app.get("/demo/l16h2-periode-globale")
    def route_periode_globale():
        raise HTTPException(
            409,
            "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
            "(valeur actuelle : p\u00e9riode globale) : rechargez la page.",
        )

    @test_app.get("/demo/l16h2-periode-mois")
    def route_periode_mois():
        raise HTTPException(
            409,
            "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
            "(valeur actuelle : 6 mois) : rechargez la page.",
        )

    @test_app.get("/demo/l16h2-charte-vide")
    def route_charte_vide():
        raise HTTPException(400, "Le fichier est vide.")

    @test_app.get("/demo/l16h2-charte-pages")
    def route_charte_pages():
        raise HTTPException(400, "Le PDF compte trop de pages (maximum 60).")

    @test_app.get("/v1/demo/l16h2-verrou-revue")
    def route_v1_verrou_revue():
        raise HTTPException(409, depot_verrou.REVUE_LANCEMENT_EN_COURS)

    @test_app.get("/v1/demo/l16h2-charte-vide")
    def route_v1_charte_vide():
        raise HTTPException(400, "Le fichier est vide.")

    return test_app


def _appeler_asgi(app: FastAPI, path: str) -> tuple[int, bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    morceaux: list[bytes] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, b"".join(morceaux)


@pytest.mark.parametrize(
    ("message", "code_attendu"),
    [
        (depot_verrou.REVUE_LANCEMENT_EN_COURS, "revue_lancement_en_cours"),
        (rgpd_regles.BAISSE_A_L_ECRAN, "rgpd_conservation_baisse_interdite"),
        (rgpd_regles.AUDIT_ILLIMITE_A_L_ECRAN, "rgpd_audit_illimite_api_interdit"),
        (rgpd_regles.AUDIT_BORNES_API, "rgpd_audit_retention_hors_bornes"),
        ("Champ inconnu : champ_factice_a, champ_factice_b", "rgpd_conservation_champ_inconnu"),
        ("Dur\u00e9e refus\u00e9e", "rgpd_conservation_duree_refusee"),
        ("Non restitu\u00e9 : conserv\u00e9 dans l'inventaire", "suppression_materiel_non_restitue_conserve"),
        ("D\u00e9j\u00e0 remis : passez-le au statut r\u00e9form\u00e9", "suppression_materiel_deja_remis_reformer"),
        (
            "Suppression impossible : ce salari\u00e9 est utilis\u00e9(e) par 2 remises. "
            "Un salari\u00e9 avec historique se conserve (statut sorti via la page Sorties) ; "
            "son effacement d\u00e9finitif rel\u00e8ve de la purge RGPD.",
            "suppression_salarie_utilise",
        ),
        (
            "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
            "(valeur actuelle : p\u00e9riode globale) : rechargez la page.",
            "revue_periode_application_conflit_modification",
        ),
        (
            "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
            "(valeur actuelle : 12 mois) : rechargez la page.",
            "revue_periode_application_conflit_modification",
        ),
        ("Le fichier est vide.", "charte_fichier_vide"),
        ("Fichier trop volumineux (maximum 10 Mo).", "charte_fichier_trop_volumineux"),
        ("Format non pris en charge : " + charte.FORMAT_HELP, "charte_format_non_pris_en_charge"),
        ("Format non reconnu : " + charte.FORMAT_HELP, "charte_format_non_reconnu"),
        (
            "Le PDF est prot\u00e9g\u00e9 par mot de passe : d\u00e9posez une version non chiffr\u00e9e.",
            "charte_pdf_protege_mot_de_passe",
        ),
        ("Le PDF ne contient aucune page.", "charte_pdf_sans_page"),
        ("Le PDF compte trop de pages (maximum 60).", "charte_pdf_trop_de_pages"),
        ("PDF illisible ou corrompu.", "charte_pdf_illisible"),
        ("PDF incoh\u00e9rent (nombre de pages).", "charte_pdf_incoherent"),
        ("Texte de la charte indisponible.", "charte_texte_indisponible"),
        ("Le fichier Markdown doit \u00eatre encod\u00e9 en UTF-8.", "charte_markdown_utf8_requis"),
        ("Le fichier Markdown est trop volumineux.", "charte_markdown_trop_volumineux"),
        ("Document Word refus\u00e9 (archive anormalement volumineuse).", "charte_word_archive_trop_volumineuse"),
        ("Document Word illisible ou corrompu.", "charte_word_illisible"),
        ("Ce fichier n'est pas un document Word (.docx).", "charte_word_format_invalide"),
        (
            "Les documents contenant des macros sont refus\u00e9s : enregistrez-les en .docx sans macro.",
            "charte_word_macros_refusees",
        ),
        (docx_convert.UNAVAILABLE, "charte_word_conversion_indisponible"),
        (
            "Ce document Word n'a pas pu \u00eatre converti : v\u00e9rifiez qu'il s'ouvre dans Word, "
            "ou exportez-le en PDF.",
            "charte_word_conversion_impossible",
        ),
        (
            "La conversion du document Word a pris trop de temps : exportez-le en PDF.",
            "charte_word_conversion_delai_depasse",
        ),
        ("Conversion du document Word invalide.", "charte_word_conversion_invalide"),
    ],
)
def test_codes_l16h2_resolus_sans_fuite_de_valeur(message: str, code_attendu: str):
    """GIVEN un message de refus du perimetre L16h2 WHEN code_pour_message est appele
    THEN le code stable attendu est retourne au format snake_case ASCII strict."""
    code = code_pour_message(message)
    assert code == code_attendu
    assert FORMAT_CODE.match(code)
    assert "champ_factice" not in code
    assert "60" not in code
    assert "10" not in code


def test_l16h2_reponses_hors_v1_et_v1_inchange():
    """GIVEN les gestionnaires d'exceptions de app.main WHEN une route hors /v1 ou /v1 leve un refus L16h2
    THEN hors /v1 le detail est inchange avec le champ code, et /v1 ne recoit jamais de champ code."""
    app = _construire_app_l16h2()

    statut, brut = _appeler_asgi(app, "/demo/l16h2-verrou-revue")
    assert statut == 409
    assert json.loads(brut) == {
        "detail": depot_verrou.REVUE_LANCEMENT_EN_COURS,
        "code": "revue_lancement_en_cours",
    }

    statut, brut = _appeler_asgi(app, "/demo/l16h2-periode-globale")
    assert statut == 409
    assert json.loads(brut) == {
        "detail": (
            "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
            "(valeur actuelle : p\u00e9riode globale) : rechargez la page."
        ),
        "code": "revue_periode_application_conflit_modification",
    }

    statut, brut = _appeler_asgi(app, "/demo/l16h2-charte-pages")
    assert statut == 400
    assert json.loads(brut) == {
        "detail": "Le PDF compte trop de pages (maximum 60).",
        "code": "charte_pdf_trop_de_pages",
    }

    statut_v1, brut_v1 = _appeler_asgi(app, "/v1/demo/l16h2-verrou-revue")
    assert statut_v1 == 409
    assert json.loads(brut_v1) == {"detail": depot_verrou.REVUE_LANCEMENT_EN_COURS}

    statut_v1_c, brut_v1_c = _appeler_asgi(app, "/v1/demo/l16h2-charte-vide")
    assert statut_v1_c == 400
    assert json.loads(brut_v1_c) == {"detail": "Le fichier est vide."}


def test_revue_periode_application_messages_reels_inchanges():
    """GIVEN une application dont la periode a change entre-temps (globale ou en mois)
    WHEN appliquer_periode_application est appelee avec une valeur obsolete
    THEN le 409 conserve le texte exact et porte le code revue_periode_application_conflit_modification."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    from app.models import Application

    with Session(engine) as session:
        app_glob = Application(nom="App-Globale-Test", revue_periode_mois=None)
        app_6m = Application(nom="App-6M-Test", revue_periode_mois=6)
        session.add(app_glob)
        session.add(app_6m)
        session.commit()
        session.refresh(app_glob)
        session.refresh(app_6m)

        with pytest.raises(HTTPException) as exc_glob:
            revue_periode_router.appliquer_periode_application(session, "admin_test", app_glob.id, 12, 3)
        assert exc_glob.value.status_code == 409
        assert exc_glob.value.detail == (
            "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
            "(valeur actuelle : p\u00e9riode globale) : rechargez la page."
        )
        assert code_pour_message(exc_glob.value.detail) == "revue_periode_application_conflit_modification"

        with pytest.raises(HTTPException) as exc_6m:
            revue_periode_router.appliquer_periode_application(session, "admin_test", app_6m.id, 12, None)
        assert exc_6m.value.status_code == 409
        assert exc_6m.value.detail == (
            "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
            "(valeur actuelle : 6 mois) : rechargez la page."
        )
        assert code_pour_message(exc_6m.value.detail) == "revue_periode_application_conflit_modification"


def test_policies_upload_neutralite_403_et_404_sans_fuite_existence():
    """GIVEN un compte limite a l'entite A WHEN il depose une charte globale, sur une entite hors perimetre B
    ou sur une entite inexistante THEN 403 sur globale, et 404 strictement identique (detail et code) entre B et inexistante."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        ent_a = Entite(code="ENT-TEST-A", nom="Entite Test A")
        ent_b = Entite(code="ENT-TEST-B", nom="Entite Test B")
        session.add(ent_a)
        session.add(ent_b)
        session.commit()
        session.refresh(ent_a)
        session.refresh(ent_b)

        compte = Account(username="it_ent_a", role="informatique", password_hash="x")
        scope_a = Scope(False, frozenset({ent_a.id}))

        def _upload_vide() -> UploadFile:
            return UploadFile(filename="charte.md", file=io.BytesIO(b""))

        with pytest.raises(HTTPException) as exc_globale:
            policies_router.upload_policy(
                file=_upload_vide(), titre="Charte test", entite_id=None,
                session=session, account=compte, scope=scope_a,
            )
        assert exc_globale.value.status_code == 403
        assert code_pour_message(exc_globale.value.detail) == "charte_globale_depot_portee_requise"

        with pytest.raises(HTTPException) as exc_hors_scope:
            policies_router.upload_policy(
                file=_upload_vide(), titre="Charte test", entite_id=ent_b.id,
                session=session, account=compte, scope=scope_a,
            )
        with pytest.raises(HTTPException) as exc_inexistante:
            policies_router.upload_policy(
                file=_upload_vide(), titre="Charte test", entite_id=999999,
                session=session, account=compte, scope=scope_a,
            )
        assert exc_hors_scope.value.status_code == 404
        assert exc_inexistante.value.status_code == 404
        assert exc_hors_scope.value.detail == exc_inexistante.value.detail
        assert code_pour_message(exc_hors_scope.value.detail) == code_pour_message(exc_inexistante.value.detail)
        assert code_pour_message(exc_hors_scope.value.detail) == "entite_introuvable"

        with pytest.raises(HTTPException) as exc_vide:
            policies_router.upload_policy(
                file=_upload_vide(), titre="Charte test", entite_id=ent_a.id,
                session=session, account=compte, scope=scope_a,
            )
        assert exc_vide.value.status_code == 400
        assert code_pour_message(exc_vide.value.detail) == "charte_fichier_vide"


def test_suppressions_materiel_refus_reels_et_neutralite_404():
    """GIVEN un materiel non restitue et un materiel deja remis dans l'entite A, et un materiel dans l'entite B
    WHEN suppressions_api.preparer est appelee avec un scope limite a A
    THEN 409 porte les codes attendus sur A, et 404 est strictement identique entre B et un id inexistant."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        ent_a = Entite(code="ENT-SUP-A", nom="Entite Sup A")
        ent_b = Entite(code="ENT-SUP-B", nom="Entite Sup B")
        session.add(ent_a)
        session.add(ent_b)
        session.commit()
        session.refresh(ent_a)
        session.refresh(ent_b)

        user_a = User(matricule="ZZ-TEST-L16H2", nom="Test", prenom="Alice", entite_id=ent_a.id)
        session.add(user_a)
        session.commit()
        session.refresh(user_a)

        actif_nr = Asset(
            identifiant_interne="PC-L16H2-NR", type="PC portable",
            statut=AssetStatus.non_restitue, entite_id=ent_a.id,
        )
        actif_remis = Asset(
            identifiant_interne="PC-L16H2-RM", type="PC portable",
            statut=AssetStatus.stock, entite_id=ent_a.id,
        )
        actif_b = Asset(
            identifiant_interne="PC-L16H2-B", type="PC portable",
            statut=AssetStatus.stock, entite_id=ent_b.id,
        )
        session.add(actif_nr)
        session.add(actif_remis)
        session.add(actif_b)
        session.commit()
        session.refresh(actif_nr)
        session.refresh(actif_remis)
        session.refresh(actif_b)

        remise = Assignment(user_id=user_a.id)
        session.add(remise)
        session.commit()
        session.refresh(remise)
        session.add(AssignmentAsset(assignment_id=remise.id, asset_id=actif_nr.id))
        session.add(AssignmentAsset(assignment_id=remise.id, asset_id=actif_remis.id))
        session.commit()

        scope_a = Scope(False, frozenset({ent_a.id}))

        from app import arrivees

        with pytest.raises(arrivees.Refus) as exc_nr:
            suppressions_api.preparer(
                session, suppressions_regles.MATERIEL_SUPPRESSION,
                {"asset_id": actif_nr.id}, scope_a, profil="informatique",
            )
        assert exc_nr.value.code == 409
        assert code_pour_message(exc_nr.value.message) == "suppression_materiel_non_restitue_conserve"

        with pytest.raises(arrivees.Refus) as exc_rm:
            suppressions_api.preparer(
                session, suppressions_regles.MATERIEL_SUPPRESSION,
                {"asset_id": actif_remis.id}, scope_a, profil="informatique",
            )
        assert exc_rm.value.code == 409
        assert code_pour_message(exc_rm.value.message) == "suppression_materiel_deja_remis_reformer"

        with pytest.raises(arrivees.Refus) as exc_b:
            suppressions_api.preparer(
                session, suppressions_regles.MATERIEL_SUPPRESSION,
                {"asset_id": actif_b.id}, scope_a, profil="informatique",
            )
        with pytest.raises(arrivees.Refus) as exc_inconnu:
            suppressions_api.preparer(
                session, suppressions_regles.MATERIEL_SUPPRESSION,
                {"asset_id": 999999}, scope_a, profil="informatique",
            )
        assert exc_b.value.code == 404
        assert exc_inconnu.value.code == 404
        assert exc_b.value.message == exc_inconnu.value.message
        assert code_pour_message(exc_b.value.message) == code_pour_message(exc_inconnu.value.message)


def test_codes_l16h2_presents_dans_registre_et_frontend():
    """GIVEN les codes L16h2 WHEN on verifie le registre et les dictionnaires i18n
    THEN tous existent dans TOUS_LES_CODES et dans frontend/src/i18n/{fr,en}/erreurs.js (si present)."""
    for code in CODES_L16H2:
        assert code in TOUS_LES_CODES, f"Code absent du registre backend : {code}"

    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    for langue in ("fr", "en"):
        contenu = (dossier_i18n / langue / "erreurs.js").read_text(encoding="utf-8")
        cles = set(CLE_CODE_JS.findall(contenu))
        absents = [c for c in CODES_L16H2 if c not in cles]
        assert not absents, f"Codes L16h2 absents de i18n/{langue}/erreurs.js : {absents}"
