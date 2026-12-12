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

"""Tests du lot L16h3 (issue #539) : codes d'erreur parametrage, logos, chartes et horodatage."""
import json
import re
from pathlib import Path

from fastapi import HTTPException

from app.codes_erreurs import FORMAT_CODE, code_pour_message
from tests.test_codes_erreurs import (
    FICHIERS_EN_ATTENTE_SUIVI_REFUS,
    MESSAGES_NON_LITTERAUX_EN_ATTENTE,
    _appeler_asgi,
    _construire_app_test,
)

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')

# Messages du lot L16h3 (parametrage_service, apparence_chartes_api, routers/parametres,
# pdf_template.LogoError, charte.CharteError, docx_convert.CharteError, horodatage) + relais verifies.
CAS_L16H3: tuple[tuple[str, str], ...] = (
    # parametrage_regles.py (parametrage_service.py:53, apparence_chartes_api.py:56,58,62,67,364,438)
    ("Liste de param\u00e9trage inconnue", "parametrage_liste_inconnue"),
    (
        "Le param\u00e9trage est r\u00e9serv\u00e9 \u00e0 l'informatique : dans l'interface, "
        "ou par un assistant dont la personne valide la demande",
        "parametrage_reserve_informatique",
    ),
    (
        "Le param\u00e9trage global exige un jeton de port\u00e9e globale",
        "parametrage_portee_globale_requise",
    ),
    # pdf_template.LogoError (apparence_chartes_api.py:120,226, routers/parametres.py:350,364)
    ("Image trop volumineuse (300 Ko maximum)", "logo_trop_volumineux"),
    ("Format attendu : PNG ou JPEG", "logo_format_invalide"),
    ("Image illisible", "logo_illisible"),
    (
        "Dimensions trop grandes (maximum 1000 x 400 pixels)",
        "logo_dimensions_trop_grandes",
    ),
    ("Dimensions trop petites", "logo_dimensions_trop_petites"),
    (
        "Image trop volumineuse apr\u00e8s traitement",
        "logo_trop_volumineux_apres_traitement",
    ),
    # charte.CharteError (apparence_chartes_api.py:375)
    (
        "Format non pris en charge : d\u00e9posez un PDF, un document Word (.docx) "
        "ou un fichier Markdown (.md).",
        "charte_format_non_pris_en_charge",
    ),
    (
        "Format non reconnu : d\u00e9posez un PDF, un document Word (.docx) "
        "ou un fichier Markdown (.md).",
        "charte_format_non_reconnu",
    ),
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
    ("Le fichier est vide.", "charte_fichier_vide"),
    ("Fichier trop volumineux (maximum 10 Mo).", "charte_fichier_trop_volumineux"),
    # docx_convert.CharteError (apparence_chartes_api.py:375)
    (
        "Document Word refus\u00e9 (archive anormalement volumineuse).",
        "charte_docx_archive_trop_volumineuse",
    ),
    ("Document Word illisible ou corrompu.", "charte_docx_illisible"),
    ("Ce fichier n'est pas un document Word (.docx).", "charte_docx_invalide"),
    (
        "Les documents contenant des macros sont refus\u00e9s : "
        "enregistrez-les en .docx sans macro.",
        "charte_docx_macros_refusees",
    ),
    (
        "La conversion des documents Word est indisponible : exportez la charte en PDF depuis Word "
        "(Fichier, Enregistrer sous, PDF) ou demandez \u00e0 l'administrateur de d\u00e9marrer le service de conversion.",
        "charte_docx_conversion_indisponible",
    ),
    (
        "Ce document Word n'a pas pu \u00eatre converti : v\u00e9rifiez qu'il s'ouvre dans Word, "
        "ou exportez-le en PDF.",
        "charte_docx_conversion_echouee",
    ),
    (
        "La conversion du document Word a pris trop de temps : exportez-le en PDF.",
        "charte_docx_conversion_delai_depasse",
    ),
    ("Conversion du document Word invalide.", "charte_docx_conversion_invalide"),
    # routers/parametres.py:441 (horodatage)
    (
        "Un essai a eu lieu depuis moins de 10 s (ou est en cours) : patientez",
        "horodatage_essai_trop_rapproche",
    ),
    # Relais deja couverts (parametrage_service.py:341, exploitation_actions.py:145)
    ("Code nature invalide (snake_case, 2 \u00e0 40 caract\u00e8res)", "ticket_nature_code_invalide"),
    ("libelle obligatoire", "champ_obligatoire"),
    ("libelle trop long (max 100 caract\u00e8res)", "champ_trop_long"),
    ("Nom de serveur invalide", "mail_serveur_invalide"),
    ("Adresse d'exp\u00e9diteur invalide", "mail_expediteur_invalide"),
    ("Adresse de liste invalide", "mail_liste_invalide"),
    (
        "Le serveur et l'exp\u00e9diteur sont requis pour activer les e-mails",
        "mail_serveur_expediteur_requis",
    ),
)


def test_l16h3_tous_les_messages_ont_un_code_et_une_cle_i18n():
    """Critere 1 : chaque message du lot L16h3 resout vers un code valide et present en fr/en."""
    codes_attendus: set[str] = set()
    for message, code_attendu in CAS_L16H3:
        assert FORMAT_CODE.match(code_attendu), f"Code mal forme : {code_attendu!r}"
        obtenu = code_pour_message(message)
        assert obtenu == code_attendu, f"Message {message!r} -> {obtenu!r} (attendu {code_attendu!r})"
        codes_attendus.add(code_attendu)

    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if dossier_i18n.is_dir():
        for langue in ("fr", "en"):
            cles_js = set(CLE_CODE_JS.findall((dossier_i18n / langue / "erreurs.js").read_text(encoding="utf-8")))
            absents = sorted(codes_attendus - cles_js)
            assert not absents, f"Codes L16h3 absents de i18n/{langue}/erreurs.js : {absents}"


def test_l16h3_reponses_hors_v1_et_v1_droits_et_neutralite():
    """Criteres 2 et 3 : hors /v1 detail conserve + code ajoute ; 403/404 sans fuite ; /v1 sans code."""
    app_test = _construire_app_test()

    msg_403_admin = (
        "Le param\u00e9trage est r\u00e9serv\u00e9 \u00e0 l'informatique : dans l'interface, "
        "ou par un assistant dont la personne valide la demande"
    )
    msg_403_portee = "Le param\u00e9trage global exige un jeton de port\u00e9e globale"
    msg_429 = "Un essai a eu lieu depuis moins de 10 s (ou est en cours) : patientez"

    @app_test.get("/demo/l16h3-403-admin")
    def route_403_admin():
        raise HTTPException(403, msg_403_admin)

    @app_test.get("/v1/demo/l16h3-403-admin")
    def route_v1_403_admin():
        raise HTTPException(403, msg_403_admin)

    @app_test.get("/demo/l16h3-403-portee")
    def route_403_portee():
        raise HTTPException(403, msg_403_portee)

    @app_test.get("/demo/l16h3-429")
    def route_429():
        raise HTTPException(429, msg_429)

    @app_test.get("/v1/demo/l16h3-429")
    def route_v1_429():
        raise HTTPException(429, msg_429)

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16h3-403-admin")
    assert statut == 403
    assert json.loads(corps) == {"detail": msg_403_admin, "code": "parametrage_reserve_informatique"}

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/l16h3-403-admin")
    assert statut == 403
    assert json.loads(corps) == {"detail": msg_403_admin}

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16h3-403-portee")
    assert statut == 403
    assert json.loads(corps) == {"detail": msg_403_portee, "code": "parametrage_portee_globale_requise"}

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16h3-429")
    assert statut == 429
    assert json.loads(corps) == {"detail": msg_429, "code": "horodatage_essai_trop_rapproche"}

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/l16h3-429")
    assert statut == 429
    assert json.loads(corps) == {"detail": msg_429}


def test_l16h3_fichiers_retires_de_la_liste_attente():
    """Critere 4 : les 3 fichiers du lot L16h3 sont retires de FICHIERS_EN_ATTENTE_SUIVI_REFUS."""
    for fichier in ("parametrage_service.py", "apparence_chartes_api.py", "routers/parametres.py"):
        assert fichier not in FICHIERS_EN_ATTENTE_SUIVI_REFUS
    assert ("routers/parametres.py", 441) not in MESSAGES_NON_LITTERAUX_EN_ATTENTE
