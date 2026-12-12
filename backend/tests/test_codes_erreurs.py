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

"""Socle des codes d'erreur (issue #539, lot L14, criteres 11 a 15).

Verifie :
- registre message -> code assemble depuis backend/app/codes/*.py, format strict des codes ;
- test AST (critere 14) : tout HTTPException a texte litteral hors /v1 est dans le registre,
  sauf les fichiers explicitement en attente des lots L15 a L17 ;
- gestionnaire d'exceptions (criteres 11, 12, 15) : ajoute "code" hors /v1, jamais sur /v1,
  corps 404 identique entre route inconnue et refus neutre ;
- coherence entre les codes du registre backend et frontend/src/i18n/{fr,en}/erreurs.js ;
- contrat OpenAPI /v1 inchange par rapport a docs/api/openapi-v1.json (critere 12).
"""
import asyncio
import json
import os
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import IntegrityError, TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.charte import MESSAGE_SATURATION, ServiceSature
from app.codes_erreurs import (
    FORMAT_CODE,
    REGISTRE,
    assembler_registres,
    code_pour_message,
    extraire_appels_a_message,
    extraire_appels_a_message_hors_v1,
    extraire_http_exceptions_code,
    extraire_http_exceptions_litterales,
)

RACINE_DEPOT = Path(__file__).resolve().parents[2]
DOSSIER_APP = Path(__file__).resolve().parents[1] / "app"
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')

# Liste justifiee des fichiers non encore migres (vide depuis la fin des lots L15 a L17 de #539).
# Chaque lot retire ses fichiers en meme temps qu'il ajoute ses modules dans backend/app/codes/.
FICHIERS_EN_ATTENTE_LOTS: dict[str, str] = {
}

# Messages dynamiques LDAP/SSO reserves aux administrateurs (hote, annuaire, erreur de connexion Microsoft) :
# jamais saisis par un utilisateur final, jamais dans le registre (lot L16b, #539).
# Exemption par squelette de message (lot L16b2) plutot que par numero de ligne (fragile face aux 5 lots
# paralleles qui modifient ces memes fichiers) : "{}" represente chaque valeur dynamique de la f-string.
EXCEPTIONS_LDAP_SSO_DYNAMIQUES: frozenset[str] = frozenset({
    "Hote LDAP refus\xe9 ({}) : {}",
    "Annuaire LDAP injoignable ou refus\xe9 ({})",
    "Microsoft injoignable ou configuration refus\xe9e ({} : {})",
    "Test impossible ({})",
})

# Fichiers ou le test etendu (suivi de Refus/RefusDeRole et f-strings, lot L16b) trouve des trous : 146 messages
# repartis sur 29 fichiers, trop pour une seule PR lisible. Decoupage propose (lots suivants de l'issue #539) :
# - L16c (arrivees/RH) : arrivees.py, besoins_api.py, remise_api.py, remise_service.py,
#   comptes_entites_actions.py, postes_api.py
# - L16d (RGPD/suppressions) : suppressions_api.py, revues_rgpd_actions.py, revue_acces.py
# - L16e (tickets/pieces jointes) : tickets.py, tickets_securite_api.py, attachments.py,
#   routers/assignments.py, routers/besoins.py
# - L16f (parametrage/connecteurs/apparence) : parametrage_service.py, connecteurs_actions.py,
#   apparence_chartes_api.py, exploitation_actions.py, routers/parametres.py, routers/policies.py,
#   routers/webhooks_api.py, rules.py
# - L16g (auth/integrations/import) : auth.py, routers/integrations.py, routers/import_data.py,
#   routers/applications.py, routers/previsions.py, routers/revue_periode.py, routers/revues.py
# Chaque lot retire ses fichiers de cette liste en meme temps qu'il ajoute ses codes.
# Un nom par ligne (lot L16b2) : moins de conflits de fusion entre les 5 lots paralleles qui retirent chacun
# leurs fichiers.
FICHIERS_EN_ATTENTE_SUIVI_REFUS: frozenset[str] = frozenset()

# Messages hors /v1 reveles par la resolution etendue du lot L16b2 (constantes importees d'un autre module,
# attribut de module, concatenation) que l'on ne peut ni resoudre entierement ni enregistrer dans ce lot court
# (aucun nouveau fichier de registre) : visibles nominativement plutot qu'ignores silencieusement. A traiter par
# un futur lot (enregistrement ou resolution complementaire), signales fichier:ligne dans la PR de ce lot.
#
# Lot L25d1 (#539) : le socle AST reconnait desormais par structure le relais pur d'un Refus/HTTPException
# capture (M1 : except Refus/RefusDeRole/HTTPException as exc, relais via exc.attribut ou str(exc.attribut), y
# compris dans un if/else) et suit une variable locale ou un appel a une fonction/un module du depot jusqu'a ses
# `return` litteraux (M2). Les entrees que ces deux mecanismes prouvent deja couvertes sont retirees de cette
# liste (voir CHANGELOG.md). Aucun site n'est migre dans ce lot (pas de nouveau fichier backend/app/codes/*.py) :
# seules les entrees prouvees par M1/M2 disparaissent, le reste garde sa place. Les fichiers des lots L24a a
# L24d (Gemini, en cours en parallele) ne sont pas touches : leurs entrees restent identiques, sans categorie
# pour l'instant (CATEGORIES_EN_ATTENTE ne couvre que les fichiers hors de ce perimetre).
MESSAGES_NON_LITTERAUX_EN_ATTENTE: frozenset[tuple[str, int]] = frozenset({
    # Lots L16c a L16f (#539) : messages reveles par le suivi etendu de L16b2 (module.CONSTANTE, concatenation,
    # str(...), attribut dynamique) sur des fichiers deja retires de FICHIERS_EN_ATTENTE_SUIVI_REFUS. A traiter
    # par un futur lot (enregistrement ou resolution complementaire).
    ("apparence_chartes_api.py", 62),  # L16h3 : relai regles.refus_admin (ECRITURE_HUMAINE / PORTEE_GLOBALE_REQUISE -> droits_insuffisants)
    ("apparence_chartes_api.py", 120),  # L16h3 : str(LogoError) - tous les messages pdf_template.LogoError couverts dans codes/parametres.py
    ("apparence_chartes_api.py", 226),  # L16h3 : str(LogoError) - tous les messages pdf_template.LogoError couverts dans codes/parametres.py
    ("apparence_chartes_api.py", 375),  # L16h3 : str(CharteError) - tous les messages charte.py et docx_convert.py couverts dans codes/policies.py
    ("arrivees.py", 136),  # L16h1 : integration.DEJA_UTILISE[champ] (subscript) - 4 valeurs enregistrees dans codes/arrivees.py
    ("arrivees.py", 143),  # L16h1 : str(exc) relais normaliser_acronyme - message enregistre dans codes/arrivees.py
    ("arrivees.py", 153),  # L16h1 : str(exc) relais BesoinInvalide - 2 messages couverts par codes/besoins.py
    ("besoins_api.py", 102),  # L16h1 : str(exc) relais BesoinInvalide - 2 messages couverts par codes/besoins.py
    ("comptes_entites_actions.py", 57),  # L16h1 : str(exc.detail) relais entites_ui.valeurs_creation - messages couverts par codes/entites.py et codes/rules.py
    ("connecteurs_actions.py", 82),  # str(exc.detail) sur 413 (import_trop_de_lignes deja enregistre)
    ("connecteurs_actions.py", 83),  # parametre message_neutre (GLPI_INJOIGNABLE / FICHIER_REFUSE enregistres)
    ("connecteurs_actions.py", 179),  # str(exc.detail) relayant glpi_admin.appliquer_config (codes deja enregistres)
    ("connecteurs_actions.py", 271),  # constante webhooks_api.ENVOI_DESACTIVE deja enregistree
    ("connecteurs_actions.py", 274),  # constante webhooks_api.UN_TEST_PAR_MINUTE deja enregistree
    # L16h5 (#539) : les entrees ci-dessous (fichiers hors des lots L16h1 a L16h4) ont ete revues une a une.
    # Celles deja couvertes par un code existant (registre atteint via une fonction ou un attribut d'exception
    # que l'AST ne traverse pas) le signalent ; les autres restent des messages reseau ou une valeur saisie,
    # jamais enregistrables sans risquer de faire fuiter cette valeur dans le code.
    ("confirmations.py", 863),  # dict MESSAGES[verdict.motif/code] : variable non resolue par l'AST (fichier sensible, non suivi par M2 dans ce lot)
    ("exploitation_actions.py", 145),  # conversion str(exc.detail) - relai mail_admin.appliquer_config(verifier_hote=False), tous deja couverts
    ("ldap_auth.py", 281),  # "..." + ", ".join(summary["manque"]) : liste dynamique, admin LDAP uniquement
    ("lecture_minimisee.py", 46),  # message = parametre de la fonction, propre a chaque route appelante
    ("parametrage_service.py", 341),  # L16h3 : conversion str(exc.detail) - relai tickets.valider_code_nature / nettoyer_texte, tous deja couverts
    ("postes_api.py", 42),  # L16h1 : refus_admin()[1] (subscript) - 2 messages 403 enregistres (droits_insuffisants)
    ("postes_api.py", 47),  # L16h1 : exc.motif relais DemandeInterdite - couvert par codes/postes.py (droits_insuffisants)
    ("postes_api.py", 49),  # L16h1 : exc.motif relais DemandeIntrouvable - couvert par codes/postes.py
    ("postes_api.py", 51),  # L16h1 : exc.motif relais PosteConflit - tous messages couverts par codes/postes.py
    ("postes_api.py", 54),  # L16h1 : motif relais PosteInvalide/RefusPrevu/ValueError - tous messages couverts par codes/postes.py
    ("remise_api.py", 45),  # L16h1 : exc.message relais remise_service - tous messages couverts par codes/remise_service.py et codes/assignments.py
    ("remise_service.py", 79),  # L16h1 : appel besoin_clos(bid) - couvert par MOTIFS (besoin_deja_clos)
    ("remise_service.py", 123),  # L16h1 : exc.detail relais routers/besoins.settle - 2 messages couverts
    ("remise_service.py", 229),  # L16h1 : MOTIF_INVALIDE construit par join() - message enregistre (remise_motif_non_restitution_invalide)
    ("revues_rgpd_actions.py", 69),  # L16h2 : relai str(exc.detail) d'HTTPException de revue_acces/revue_periode (tous couverts)
    ("revues_rgpd_actions.py", 218),  # L16h2 : str(exc) de ValueError de revues_rgpd_actions_regles.conservation_demandee (4 messages couverts)
    ("revues_rgpd_actions.py", 226),  # L16h2 : getattr(exc, "detail", None) or "Duree refusee" (rgpd.appliquer_retention et repli couverts)
    ("routers/assets.py", 121),  # regles_materiel.message_refus(data), deja couvert par codes/assets.py (3 messages)
    ("routers/assignments.py", 111),  # L16h1 : exc.message relais remise_service.creer_remise - tous messages couverts
    ("routers/assignments.py", 265),  # L16h1 : str(exc) relais SignatureImageError - 9 messages couverts par codes/assignments.py
    ("routers/assignments.py", 476),  # L16h1 : str(exc) relais SignatureImageError - 9 messages couverts par codes/assignments.py
    ("routers/assignments.py", 565),  # L16h1 : exc.message relais remise_service.document_scelle - 2 messages couverts
    ("routers/besoins.py", 122),  # L16h1 : str(exc) relais BesoinInvalide - 2 messages couverts par codes/besoins.py
    ("routers/besoins.py", 130),  # L16h1 : str(exc) relais BesoinInvalide - 2 messages couverts par codes/besoins.py
    ("routers/besoins.py", 232),  # L16h1 : str(exc) relais BesoinInvalide - 2 messages couverts par codes/besoins.py
    ("routers/entites.py", 58),  # hierarchie_entites.motif_parent_invalide : corrige en L25d1 (M2) - un retour est f"Entite parente inconnue : {code_parent}" (valeur saisie), donc non entierement prouvable ; pas le "deja couvert" estime par le cadrage precedent
    ("routers/glpi_admin.py", 82),  # glpi.url_problem -> _url_syntax_problem/netguard.probleme_hote : M2 (L25d1) revele que les 3 messages de _url_syntax_problem ne sont pas encore enregistres ; a enregistrer dans un lot L25d2/d3 (aucun code ajoute dans ce lot)
    ("routers/glpi_admin.py", 124),  # str(exc) GlpiError : detail reseau dynamique, admin informatique uniquement
    ("routers/glpi_admin.py", 128),  # str(exc) GlpiError : detail reseau dynamique, admin informatique uniquement
    ("routers/import_data.py", 552),  # str(exc) relayant xlsx_io.XlsxError (codes import_xlsx_* enregistres)
    ("routers/import_data.py", 569),  # concatenation dynamique couverte par MOTIFS (import_colonnes_obligatoires_absentes)
    ("routers/import_data.py", 652),  # concatenation dynamique couverte par MOTIFS (import_annulation_elements_utilises)
    ("routers/integrations.py", 83),  # str(exc) relayant jetons_reseau.ValueError (codes jeton_* enregistres)
    ("routers/integrations.py", 186),  # constante jetons_duree.DUREE_HORS_BORNES enregistree
    ("routers/integrations.py", 189),  # concatenation dynamique couverte par MOTIFS (jeton_droit_inconnu)
    ("routers/lifecycle.py", 168),  # conversion str(SignatureImageError) : contenu de l'erreur de signature, pas un relais pur Refus/HTTPException (M1 ne s'applique pas)
    ("routers/mail_admin.py", 135),  # str(exc) MailError : detail reseau dynamique, admin informatique uniquement
    ("routers/parametres.py", 350),  # L16h3 : conversion str(LogoError) - tous les messages pdf_template.LogoError couverts dans codes/parametres.py
    ("routers/parametres.py", 364),  # L16h3 : conversion str(LogoError) - tous les messages pdf_template.LogoError couverts dans codes/parametres.py
    ("routers/policies.py", 110),  # L16h2 : str(exc) de charte.CharteError (charte.normalize et docx_convert, 20 messages couverts)
    ("routers/postes.py", 110),  # variable non resolue
    ("routers/postes.py", 112),  # variable non resolue
    ("routers/postes.py", 113),  # variable non resolue
    ("routers/postes.py", 239),  # attribut dynamique (ex. exc.motif)
    ("routers/sso.py", 422),  # concatenation partielle (valeur dynamique)
    ("routers/sso.py", 447),  # concatenation partielle (valeur dynamique)
    ("routers/users.py", 55),  # str(exc) PosteInvalide : message peut inclure la valeur saisie (code de poste)
    ("suppressions_api.py", 116),  # L16h2 : variable raison de _raison_refus_salarie (couverte par suppression_salarie_utilise dans rules.py)
    ("suppressions_api.py", 265),  # L16h2 : variable raison de _raison_refus_suppression_materiel (2 messages couverts dans rgpd_suppressions.py)
})

# Fichiers des lots paralleles L24a a L24d (Gemini, en cours) : leurs entrees de MESSAGES_NON_LITTERAUX_EN_ATTENTE
# ne sont pas categorisees dans ce lot (L25d1) pour ne pas toucher leurs lignes et limiter les conflits de
# fusion ; chaque lot qui ferme ses propres entrees y ajoute sa categorie. Fichiers de L16h1 a L16h4, repris par
# Codync pour L24a a L24d.
FICHIERS_LOTS_PARALLELES_L24: frozenset[str] = frozenset({
    "arrivees.py", "besoins_api.py", "routers/besoins.py", "comptes_entites_actions.py", "postes_api.py",
    "remise_api.py", "remise_service.py", "routers/assignments.py", "revues_rgpd_actions.py",
    "routers/policies.py", "suppressions_api.py", "apparence_chartes_api.py", "routers/parametres.py",
    "parametrage_service.py", "exploitation_actions.py", "connecteurs_actions.py", "routers/integrations.py",
    "routers/import_data.py", "webhooks_api.py",
})

# M3 (lot L25d1, #539) : categorie justifiee de chaque entree restante de MESSAGES_NON_LITTERAUX_EN_ATTENTE,
# pour les fichiers hors de FICHIERS_LOTS_PARALLELES_L24. Categories :
# - valeur_saisie : le message peut contenir une valeur tapee par l'utilisateur (jamais enregistrable sans
#   risquer de la faire fuiter dans le code des erreurs).
# - reseau_tiers : detail reseau ou service tiers (hote, erreur de connexion), reserve a l'informatique.
# - parametre_fonction : le message est recu en parametre, propre a chaque route appelante.
# - concatenation_interne : liste de champs ou de motifs internes (jamais saisis), assembles dynamiquement.
# - relais_non_suivi : relais d'une exception/d'un attribut que l'AST ne suit pas encore (dict, meme fichier,
#   ou fonction dont un retour reste dynamique) ; les messages source sont deja enregistres, sauf mention
#   contraire dans le commentaire de l'entree.
CATEGORIES_VALIDES: frozenset[str] = frozenset({
    "valeur_saisie", "reseau_tiers", "parametre_fonction", "concatenation_interne", "relais_non_suivi",
})
CATEGORIES_EN_ATTENTE: dict[tuple[str, int], str] = {
    ("confirmations.py", 863): "relais_non_suivi",
    ("ldap_auth.py", 281): "concatenation_interne",
    ("lecture_minimisee.py", 46): "parametre_fonction",
    ("routers/assets.py", 121): "concatenation_interne",
    ("routers/entites.py", 58): "valeur_saisie",
    ("routers/glpi_admin.py", 82): "relais_non_suivi",
    ("routers/glpi_admin.py", 124): "reseau_tiers",
    ("routers/glpi_admin.py", 128): "reseau_tiers",
    ("routers/lifecycle.py", 168): "relais_non_suivi",
    ("routers/mail_admin.py", 135): "reseau_tiers",
    ("routers/postes.py", 110): "relais_non_suivi",
    ("routers/postes.py", 112): "relais_non_suivi",
    ("routers/postes.py", 113): "relais_non_suivi",
    ("routers/postes.py", 239): "relais_non_suivi",
    ("routers/sso.py", 422): "concatenation_interne",
    ("routers/sso.py", 447): "concatenation_interne",
    ("routers/users.py", 55): "valeur_saisie",
}


def test_format_strict_des_codes_du_registre():
    """Aucun code ne peut contenir d'espace, de majuscule, de parametre ou d'identifiant."""
    assert REGISTRE, "Le registre du socle ne doit pas etre vide"
    for message, code in REGISTRE.items():
        assert isinstance(message, str) and message.strip(), f"Message vide pour {code}"
        assert isinstance(code, str) and FORMAT_CODE.match(code), f"Code invalide : {code!r}"


def test_collision_entre_modules_refusee():
    """Deux modules ne peuvent pas associer deux codes differents au meme message."""
    with pytest.raises(ValueError, match="Conflit"):
        assembler_registres([
            ("module_a", {"Erreur A": "code_a"}),
            ("module_b", {"Erreur A": "code_b"}),
        ])
    # Meme code pour le meme message : autorise (idempotent).
    fusion = assembler_registres([
        ("module_a", {"Erreur A": "code_a"}),
        ("module_b", {"Erreur A": "code_a"}),
    ])
    assert fusion == {"Erreur A": "code_a"}


def test_code_invalide_refuse_a_lassemblage():
    with pytest.raises(ValueError, match="invalide"):
        assembler_registres([("module_x", {"Msg": "Code Invalide!"})])


def test_ast_detecte_http_exception_non_enregistre():
    """Critere 14 : l'analyseur AST repere les HTTPException litteraux positionnels et nommes."""
    source = (
        "from fastapi import HTTPException\n"
        "def f():\n"
        "    raise HTTPException(400, 'Message oublie positionnel')\n"
        "def g():\n"
        "    raise HTTPException(status_code=403, detail='Message oublie nomme')\n"
        "def h(x):\n"
        "    raise HTTPException(400, f'Dynamique {x}')\n"
    )
    trouves = extraire_http_exceptions_code(source)
    messages = [msg for _, msg in trouves]
    assert messages == ["Message oublie positionnel", "Message oublie nomme"]
    manquants = [msg for msg in messages if code_pour_message(msg) is None]
    assert len(manquants) == 2


def test_ast_couverture_http_exceptions_hors_v1():
    """Critere 14 : chaque HTTPException a texte litteral hors /v1 figure dans le registre,
    sauf les fichiers explicitement en attente de L15 a L17."""
    occurrences = extraire_http_exceptions_litterales(DOSSIER_APP)
    manquants = []
    for chemin, ligne, message in occurrences:
        if chemin in FICHIERS_EN_ATTENTE_LOTS:
            continue
        if code_pour_message(message) is None:
            manquants.append(f"{chemin}:{ligne}: {message!r}")
    assert not manquants, "HTTPException hors /v1 absents du registre :\n" + "\n".join(manquants)


def test_ast_suit_refus_jusqu_au_message_et_liste_les_fstrings_non_couvertes():
    """Lot L16b, durci en L16b2 : suit HTTPException(x.code, x.message) jusqu'au message litteral, a la constante
    de module (locale, importee ou via module.CONSTANTE) ou a une concatenation resolvable. Une f-string n'est
    signalee que si aucun de ses echantillons ne correspond a un MOTIFS existant (critere 1). Les messages
    dynamiques LDAP/SSO sont exemptes par squelette de message (critere 3). Les messages non resolus
    statiquement (str(exc), exc.attribut, %, .format, variable) restent visibles via une liste d'attente
    nominative plutot que d'etre ignores silencieusement (critere 2)."""
    occurrences = extraire_appels_a_message_hors_v1(DOSSIER_APP)
    manquants = []
    for occ in occurrences:
        if occ.chemin in FICHIERS_EN_ATTENTE_SUIVI_REFUS:
            continue
        if occ.relais_couvert:
            # M1 (relais structurel) ou M2 (tous les messages candidats deja enregistres) : rien a verifier de plus.
            continue
        if occ.squelette_fstring is not None and occ.squelette_fstring in EXCEPTIONS_LDAP_SSO_DYNAMIQUES:
            continue
        cle = (occ.chemin, occ.ligne)
        if occ.raison_non_resolu is not None:
            if cle not in MESSAGES_NON_LITTERAUX_EN_ATTENTE:
                manquants.append(
                    f"{occ.chemin}:{occ.ligne}: message non resolu statiquement ({occ.raison_non_resolu}), "
                    "a ajouter a la liste d'attente ou a resoudre"
                )
            continue
        if occ.est_fstring_non_couverte:
            manquants.append(f"{occ.chemin}:{occ.ligne}: f-string non couverte par CODES ni par un MOTIFS")
            continue
        if code_pour_message(occ.message) is None and cle not in MESSAGES_NON_LITTERAUX_EN_ATTENTE:
            manquants.append(f"{occ.chemin}:{occ.ligne}: {occ.message!r}")
    assert not manquants, "Messages Refus/HTTPException hors /v1 absents du registre :\n" + "\n".join(manquants)


def test_ast_fstring_couverte_par_motif_nest_plus_signalee(tmp_path):
    """Lot L16b2, critere 1 : une f-string dont un echantillon de valeurs correspond a un MOTIFS existant
    (ex. lifecycle.py, "il reste N materiel(s) affecte(s)") n'est plus un angle mort de la couverture."""
    fichier = tmp_path / "demo.py"
    fichier.write_text(
        "from fastapi import HTTPException\n"
        "def f(n):\n"
        "    raise HTTPException(409, f\"Impossible de cl\xf4turer : il reste {n} mat\xe9riel(s) affect\xe9(s)\")\n",
        encoding="utf-8",
    )
    ligne, message, est_fstring, raison, squelette, relais_couvert = extraire_appels_a_message(
        fichier.read_text(encoding="utf-8"), fichier
    )[0]
    assert est_fstring is False
    assert raison is None
    assert relais_couvert is False
    assert code_pour_message(message) == "depart_cloture_materiel_restant"
    assert squelette == "Impossible de cl\xf4turer : il reste {} mat\xe9riel(s) affect\xe9(s)"


def test_ast_fstring_sans_motif_couvrant_reste_signalee(tmp_path):
    """Une f-string dont aucun MOTIFS ne reconnait un echantillon reste signalee (pas de faux negatif)."""
    fichier = tmp_path / "demo.py"
    fichier.write_text(
        "from fastapi import HTTPException\n"
        "def f(x):\n"
        "    raise HTTPException(400, f'Dynamique totalement inconnu {x}')\n",
        encoding="utf-8",
    )
    _, message, est_fstring, raison, _, relais_couvert = extraire_appels_a_message(
        fichier.read_text(encoding="utf-8"), fichier
    )[0]
    assert message is None
    assert est_fstring is True
    assert raison is None
    assert relais_couvert is False


def test_ast_resout_constante_dun_autre_module_et_concatenation(tmp_path):
    """Lot L16b2, critere 2 : module.CONSTANTE, from module import CONSTANTE et une concatenation de deux valeurs
    resolvables sont suivies jusqu'au message, au lieu d'etre ignorees silencieusement."""
    (tmp_path / "constantes.py").write_text("BASE = 'Valeur hors referentiel : '\n", encoding="utf-8")
    fichier = tmp_path / "demo.py"
    fichier.write_text(
        "from fastapi import HTTPException\n"
        "from . import constantes\n"
        "from .constantes import BASE\n"
        "def f():\n"
        "    raise HTTPException(422, constantes.BASE + 'service')\n"
        "def g():\n"
        "    raise HTTPException(422, BASE + 'code_poste')\n",
        encoding="utf-8",
    )
    resultats = extraire_appels_a_message(fichier.read_text(encoding="utf-8"), fichier)
    assert [m for _, m, _, _, _, _ in resultats] == [
        "Valeur hors referentiel : service",
        "Valeur hors referentiel : code_poste",
    ]


def test_ast_liste_en_attente_les_messages_non_resolus_au_lieu_de_les_ignorer(tmp_path):
    """Lot L16b2, critere 2 : str(exc), exc.attribut, %, .format et variable non resolue restent visibles avec
    une raison, au lieu d'etre ignores sans bruit comme avant ce lot."""
    fichier = tmp_path / "demo.py"
    fichier.write_text(
        "from fastapi import HTTPException\n"
        "def f(exc):\n"
        "    raise HTTPException(400, str(exc))\n"
        "def g(exc):\n"
        "    raise HTTPException(400, exc.motif)\n"
        "def h(x):\n"
        "    raise HTTPException(400, 'Erreur : %s' % x)\n"
        "def i(x):\n"
        "    raise HTTPException(400, 'Erreur : {}'.format(x))\n"
        "def j(x):\n"
        "    raise HTTPException(400, x)\n",
        encoding="utf-8",
    )
    resultats = extraire_appels_a_message(fichier.read_text(encoding="utf-8"), fichier)
    assert [m for _, m, _, _, _, _ in resultats] == [None] * 5
    assert [r for _, _, _, r, _, _ in resultats] == [
        "conversion str(...)",
        "attribut dynamique (ex. exc.motif)",
        "formatage %",
        "methode .format",
        "variable non resolue",
    ]
    assert [c for *_, c in resultats] == [False] * 5


def test_ast_relais_pur_reconnu_par_structure(tmp_path):
    """Lot L25d1, M1 (critere F1) : un relais pur `except Refus as exc: raise HTTPException(exc.code,
    exc.message)` (ou via str(...), ou dans un if/else) est reconnu par sa structure seule : la source est deja
    controlee ailleurs par ce meme test (tout Refus(...) litteral du depot)."""
    fichier = tmp_path / "demo.py"
    fichier.write_text(
        "from fastapi import HTTPException\n"
        "class Refus(Exception):\n"
        "    def __init__(self, code, message):\n"
        "        self.code = code\n"
        "        self.message = message\n"
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except Refus as exc:\n"
        "        raise HTTPException(exc.code, exc.message) from exc\n"
        "def g():\n"
        "    try:\n"
        "        pass\n"
        "    except HTTPException as exc:\n"
        "        raise Refus(exc.status_code, str(exc.detail)) from exc\n"
        "def h():\n"
        "    try:\n"
        "        pass\n"
        "    except Refus as exc:\n"
        "        raise (Refus(422, exc.message) if exc.code == 1 else exc) from exc\n",
        encoding="utf-8",
    )
    resultats = extraire_appels_a_message(fichier.read_text(encoding="utf-8"), fichier)
    assert [r[1] for r in resultats] == [None, None, None]  # aucun message propre : relais pur
    assert [r[3] for r in resultats] == [None, None, None]  # pas de raison_non_resolu
    assert [r[5] for r in resultats] == [True, True, True]  # relais_couvert


def test_ast_relais_pur_nempeche_pas_de_signaler_la_source_non_couverte(tmp_path):
    """Lot L25d1, M1 : le relais ne masque pas une source non enregistree. Le raise Refus(...) d'origine reste
    un message litteral normal, verifie comme n'importe quel autre (critere : echec nomme fichier:ligne)."""
    fichier = tmp_path / "demo.py"
    fichier.write_text(
        "from fastapi import HTTPException\n"
        "class Refus(Exception):\n"
        "    def __init__(self, code, message):\n"
        "        self.code = code\n"
        "        self.message = message\n"
        "def f():\n"
        "    raise Refus(400, 'Message jamais enregistre pour ce test')\n"
        "def g():\n"
        "    try:\n"
        "        f()\n"
        "    except Refus as exc:\n"
        "        raise HTTPException(exc.code, exc.message) from exc\n",
        encoding="utf-8",
    )
    resultats = extraire_appels_a_message(fichier.read_text(encoding="utf-8"), fichier)
    # f() : message litteral normal, non enregistre -> code_pour_message(...) est None (le test principal le
    # signalerait comme manquant s'il n'etait pas dans la liste d'attente).
    source = [r for r in resultats if r[1] == "Message jamais enregistre pour ce test"]
    assert len(source) == 1
    assert code_pour_message(source[0][1]) is None
    # g() : relais pur, rien a verifier directement sur cette ligne.
    relais = [r for r in resultats if r[0] > source[0][0]]
    assert relais and relais[0][5] is True


def test_ast_suit_variable_locale_et_appel_de_fonction_du_depot(tmp_path):
    """Lot L25d1, M2 (critere F2) : une variable locale affectee une seule fois, et un appel a une fonction du
    depot (module.fonction ou fonction importee), sont suivis jusqu'a leurs `return` litteraux."""
    (tmp_path / "regles.py").write_text(
        "MOTIF = 'Motif enregistre'\n"
        "def motif_refus(valeur):\n"
        "    return MOTIF if valeur else None\n",
        encoding="utf-8",
    )
    fichier = tmp_path / "demo.py"
    fichier.write_text(
        "from fastapi import HTTPException\n"
        "from . import regles\n"
        "from .regles import motif_refus\n"
        "def f(valeur):\n"
        "    motif = regles.motif_refus(valeur)\n"
        "    if motif:\n"
        "        raise HTTPException(400, motif)\n"
        "def g(valeur):\n"
        "    motif = motif_refus(valeur)\n"
        "    if motif:\n"
        "        raise HTTPException(400, motif)\n",
        encoding="utf-8",
    )
    resultats = extraire_appels_a_message(fichier.read_text(encoding="utf-8"), fichier)
    # Non enregistre dans le registre REGISTRE/MOTIFS du depot reel : chaque occurrence resout bien la valeur
    # candidate manquante (pas de relais_couvert), ce qui prouve que la variable locale et l'appel sont suivis.
    assert [r[1] for r in resultats] == ["Motif enregistre", "Motif enregistre"]
    assert [r[5] for r in resultats] == [False, False]


def test_categories_en_attente_valides_et_coherentes():
    """Lot L25d1, M3 : chaque categorie de CATEGORIES_EN_ATTENTE est une des categories justifiees, et chaque
    entree categorisee existe bien dans MESSAGES_NON_LITTERAUX_EN_ATTENTE (critere : entree ajoutee sans
    categorie valide -> echec)."""
    for cle, categorie in CATEGORIES_EN_ATTENTE.items():
        assert cle in MESSAGES_NON_LITTERAUX_EN_ATTENTE, f"{cle[0]}:{cle[1]} categorise mais absent de la liste"
        assert categorie in CATEGORIES_VALIDES, f"{cle[0]}:{cle[1]} : categorie invalide {categorie!r}"


def test_categories_en_attente_couvrent_les_fichiers_hors_lots_paralleles():
    """Lot L25d1, M3 : toute entree de MESSAGES_NON_LITTERAUX_EN_ATTENTE hors des fichiers des lots paralleles
    L24a a L24d doit porter une categorie (critere : entree ajoutee sans categorie -> echec)."""
    manquantes = [
        f"{chemin}:{ligne}"
        for chemin, ligne in MESSAGES_NON_LITTERAUX_EN_ATTENTE
        if chemin not in FICHIERS_LOTS_PARALLELES_L24 and (chemin, ligne) not in CATEGORIES_EN_ATTENTE
    ]
    assert not manquantes, "Entrees sans categorie (hors lots paralleles L24a-d) :\n" + "\n".join(manquantes)


def test_liste_en_attente_sans_entree_orpheline():
    """Lot L25d1, M3 : chaque entree de MESSAGES_NON_LITTERAUX_EN_ATTENTE doit correspondre a un site reel
    (HTTPException/Refus/RefusDeRole encore present a ce fichier:ligne) ; sinon, echec nomme (entree orpheline,
    code deja migre ou numero de ligne perime)."""
    if not DOSSIER_APP.is_dir():
        pytest.skip("backend/app absent de ce conteneur (job docker pytest_backend : seul backend/tests est copie)")
    occurrences = extraire_appels_a_message_hors_v1(DOSSIER_APP)
    sites_connus = {(occ.chemin, occ.ligne) for occ in occurrences}
    orphelines = [
        f"{chemin}:{ligne}" for chemin, ligne in MESSAGES_NON_LITTERAUX_EN_ATTENTE if (chemin, ligne) not in sites_connus
    ]
    assert not orphelines, "Entrees orphelines (aucun site correspondant) :\n" + "\n".join(orphelines)


def test_coherence_codes_backend_et_dictionnaires_frontend():
    """Chaque code du registre backend possede sa cle erreurs.code.<code> en fr et en en."""
    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    codes_backend = set(REGISTRE.values())
    for langue in ("fr", "en"):
        fichier = dossier_i18n / langue / "erreurs.js"
        cles_js = set(CLE_CODE_JS.findall(fichier.read_text(encoding="utf-8")))
        absents = sorted(codes_backend - cles_js)
        assert not absents, f"Codes absents de i18n/{langue}/erreurs.js : {absents}"


def _construire_app_test() -> FastAPI:
    """Application minimale utilisant exactement les gestionnaires de app.main."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.main import (
        http_exception_handler,
        integrity_error_handler,
        pool_timeout_handler,
        service_sature_handler,
    )

    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    test_app.add_exception_handler(PoolTimeoutError, pool_timeout_handler)
    test_app.add_exception_handler(ServiceSature, service_sature_handler)
    test_app.add_exception_handler(IntegrityError, integrity_error_handler)

    @test_app.get("/demo/interdit")
    def route_interdit():
        raise HTTPException(403, "Droits insuffisants")

    @test_app.get("/demo/interdit-action")
    def route_interdit_action():
        raise HTTPException(403, "Droits insuffisants pour cette action")

    @test_app.get("/demo/refus-404")
    def route_refus_404():
        raise HTTPException(404, "Not Found")

    @test_app.get("/demo/non-enregistre")
    def route_non_enregistre():
        raise HTTPException(400, "Message temporaire non encore enregistre")

    @test_app.get("/demo/headers")
    def route_headers():
        raise HTTPException(401, "Authentification requise", headers={"WWW-Authenticate": "Bearer"})

    @test_app.get("/demo/surcharge")
    def route_surcharge():
        raise PoolTimeoutError("timeout")

    @test_app.get("/demo/sature")
    def route_sature():
        raise ServiceSature()

    @test_app.get("/v1/demo/interdit")
    def route_v1_interdit():
        raise HTTPException(403, "Droits insuffisants")

    @test_app.get("/v1/demo/sature")
    def route_v1_sature():
        raise ServiceSature()

    @test_app.get("/demo/l17-notes-interdites")
    def route_l17_notes_interdites():
        raise HTTPException(403, "Notes internes r\u00e9serv\u00e9es \u00e0 l'informatique")

    @test_app.get("/demo/l17-ticket-introuvable")
    def route_l17_ticket_introuvable():
        raise HTTPException(404, "Ticket introuvable")

    @test_app.get("/v1/demo/l17-ticket-introuvable")
    def route_v1_l17_ticket_introuvable():
        raise HTTPException(404, "Ticket introuvable")

    return test_app


def _appeler_asgi(app: FastAPI, path: str, method: str = "GET") -> tuple[int, dict[str, str], bytes]:
    """Appelle une application ASGI sans dependre de httpx/TestClient."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    entetes: dict[str, str] = {}
    morceaux: list[bytes] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
            for k, v in message.get("headers", ()):
                entetes[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, entetes, b"".join(morceaux)


def test_handler_ajoute_code_hors_v1_et_preserve_detail_et_entetes():
    """Critere 11 : hors /v1, detail francais inchange + code stable + en-tetes conserves."""
    app_test = _construire_app_test()

    statut, _, corps = _appeler_asgi(app_test, "/demo/interdit")
    assert statut == 403
    assert json.loads(corps) == {"detail": "Droits insuffisants", "code": "droits_insuffisants"}

    statut, hdrs, corps = _appeler_asgi(app_test, "/demo/headers")
    assert statut == 401
    assert hdrs.get("www-authenticate") == "Bearer"
    assert json.loads(corps) == {"detail": "Authentification requise", "code": "authentification_requise"}

    statut, _, corps = _appeler_asgi(app_test, "/demo/surcharge")
    assert statut == 503
    assert json.loads(corps)["code"] == "service_surcharge"

    statut, _, corps = _appeler_asgi(app_test, "/demo/sature")
    assert statut == 503
    assert json.loads(corps) == {"detail": MESSAGE_SATURATION, "code": "service_sature"}


def test_handler_sans_code_si_message_non_enregistre():
    """Un message non enregistre reste fonctionnel : detail seul, sans champ code."""
    app_test = _construire_app_test()
    statut, _, corps = _appeler_asgi(app_test, "/demo/non-enregistre")
    assert statut == 400
    data = json.loads(corps)
    assert data == {"detail": "Message temporaire non encore enregistre"}
    assert "code" not in data


def test_handler_v1_jamais_de_code():
    """Critere 12 : sur /v1 (y compris //v1/...), aucun champ code n'est ajoute."""
    app_test = _construire_app_test()

    for chemin in ("/v1/demo/interdit", "/v1/inconnue", "//v1/inconnue"):
        _, _, corps = _appeler_asgi(app_test, chemin)
        data = json.loads(corps)
        assert "detail" in data
        assert "code" not in data, f"Champ code present sur {chemin} : {data}"

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/sature")
    assert statut == 503
    assert json.loads(corps) == {"detail": MESSAGE_SATURATION}


def test_neutralite_404_et_403_pas_de_fuite_existence():
    """Critere 15 : 404 route inconnue == 404 refus neutre (corps identique) ;
    403 droits insuffisants partage le meme code neutre."""
    app_test = _construire_app_test()

    s_inconnue, _, b_inconnue = _appeler_asgi(app_test, "/route-qui-nexiste-pas")
    s_refus, _, b_refus = _appeler_asgi(app_test, "/demo/refus-404")
    assert s_inconnue == 404
    assert s_refus == 404
    assert b_inconnue == b_refus
    assert json.loads(b_refus) == {"detail": "Not Found", "code": "introuvable"}

    s_403_a, _, b_403_a = _appeler_asgi(app_test, "/demo/interdit")
    s_403_b, _, b_403_b = _appeler_asgi(app_test, "/demo/interdit-action")
    assert s_403_a == 403
    assert s_403_b == 403
    assert json.loads(b_403_a)["code"] == json.loads(b_403_b)["code"] == "droits_insuffisants"


def test_contrat_openapi_v1_inchange():
    """Critere 12 : docs/api/openapi-v1.json reste identique a l'export genere."""
    fichier_ref = RACINE_DEPOT / "docs" / "api" / "openapi-v1.json"
    if not fichier_ref.is_file():
        pytest.skip("docs/api/openapi-v1.json absent dans l'image backend (couvert par le job pytest du runner)")
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.openapi_v1 import texte_v1

    reference = fichier_ref.read_text(encoding="utf-8")
    assert json.loads(texte_v1()) == json.loads(reference)


def test_l17_codes_droits_et_introuvable_hors_v1_vs_v1():
    """Lot L17 : 403/404 L17 enrichis d'un code hors /v1, sans code sur /v1."""
    app_test = _construire_app_test()

    statut, _, corps = _appeler_asgi(app_test, "/demo/l17-notes-interdites")
    assert statut == 403
    assert json.loads(corps) == {
        "detail": "Notes internes r\u00e9serv\u00e9es \u00e0 l'informatique",
        "code": "ticket_notes_internes_informatique",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/l17-ticket-introuvable")
    assert statut == 404
    assert json.loads(corps) == {
        "detail": "Ticket introuvable",
        "code": "ticket_introuvable",
    }

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/l17-ticket-introuvable")
    assert statut == 404
    assert json.loads(corps) == {"detail": "Ticket introuvable"}
