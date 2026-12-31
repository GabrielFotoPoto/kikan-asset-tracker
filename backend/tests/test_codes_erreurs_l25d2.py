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

"""Tests du lot L25d2 (#539) : preuve AST des entrees F1 et F2 restantes (M1/M2) et neutralite des refus.

Verifie :
- M2 resout un dictionnaire de module a valeurs litterales (DICT.get(...) et `or`) sans faux negatif ;
- M2 resout une f-string couverte par MOTIFS dans un `return` de fonction, et refuse une f-string non couverte ;
- les entrees F1 et F2 prouvables ne sont plus dans MESSAGES_NON_LITTERAUX_EN_ATTENTE ni CATEGORIES_EN_ATTENTE ;
- neutralite (critere 15 de #539) : meme statut et meme corps/code entre refus hors perimetre et ressource
  inexistante ; regles_materiel.message_refus conserve ses 3 messages exacts.
"""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")

import app
from app import confirmations, lecture_minimisee, regles_materiel, scope
from app.codes_erreurs import (
    code_pour_message,
    extraire_appels_a_message,
    extraire_appels_a_message_hors_v1,
)
from app.models import AssetBase, Role
from tests.test_codes_erreurs import CATEGORIES_EN_ATTENTE, MESSAGES_NON_LITTERAUX_EN_ATTENTE

DOSSIER_APP = Path(app.__file__).resolve().parent

ENTREES_F1_F2_PROUVEES = frozenset({
    # F1 (deja retirees par L25d1 #602)
    ("routers/renouvellements.py", 127),
    ("routers/user_apps.py", 87),
    ("routers/user_apps.py", 100),
    ("echeance_api.py", 53),
    ("tickets_securite_api.py", 160),
    ("tickets_securite_api.py", 224),
    # F2 (entites:93 et scope:149 deja retirees par L25d1 ; les 3 autres retirees par L25d2)
    ("routers/entites.py", 94),
    ("scope.py", 161),
    ("confirmations.py", 940),
    ("routers/assets.py", 122),
    ("routers/entites.py", 59),
})


def test_ast_m2_resout_dict_de_module_et_or_sans_faux_negatif(tmp_path):
    """M2 suit DICT.get(...) et `a or b` quand toutes les valeurs sont enregistrees, et signale un oubli."""
    fichier_ok = tmp_path / "ok.py"
    fichier_ok.write_text(
        "from fastapi import HTTPException\n"
        "DEFAUT = 'Actif introuvable'\n"
        "MESSAGES = {404: 'Ticket introuvable', 'droit': 'Droits insuffisants'}\n"
        "def f(motif, code):\n"
        "    msg = MESSAGES.get(motif) or MESSAGES.get(code, DEFAUT)\n"
        "    raise HTTPException(code, msg)\n",
        encoding="utf-8",
    )
    res_ok = extraire_appels_a_message(fichier_ok.read_text(encoding="utf-8"), fichier_ok)
    assert len(res_ok) == 1
    assert res_ok[0][3] is None
    assert res_ok[0][5] is True

    fichier_manquant = tmp_path / "manquant.py"
    fichier_manquant.write_text(
        "from fastapi import HTTPException\n"
        "MESSAGES = {404: 'Ticket introuvable', 'inconnu': 'Message absent du registre'}\n"
        "def f(code):\n"
        "    msg = MESSAGES.get(code, 'Actif introuvable')\n"
        "    raise HTTPException(code, msg)\n",
        encoding="utf-8",
    )
    res_ko = extraire_appels_a_message(fichier_manquant.read_text(encoding="utf-8"), fichier_manquant)
    assert len(res_ko) == 1
    assert res_ko[0][1] == "Message absent du registre"
    assert res_ko[0][5] is False


def test_ast_m2_refuse_cas_negatifs_dict_or_et_return(tmp_path):
    """M2 refuse : dernier terme d'un or absent, dict a valeur dynamique, defaut/terme dynamique, return mixte."""
    # (a) dernier terme d'un `or` absent du registre
    f_or = tmp_path / "or_manquant.py"
    f_or.write_text(
        "from fastapi import HTTPException\n"
        "MESSAGES = {404: 'Ticket introuvable'}\n"
        "def f(k):\n"
        "    raise HTTPException(400, MESSAGES.get(k) or 'Message absent du registre')\n",
        encoding="utf-8",
    )
    res_or = extraire_appels_a_message(f_or.read_text(encoding="utf-8"), f_or)
    assert len(res_or) == 1
    assert res_or[0][1] == "Message absent du registre"
    assert res_or[0][5] is False

    # (b) dict de module avec une valeur dynamique (appel de fonction)
    f_dyn_dict = tmp_path / "dict_dynamique.py"
    f_dyn_dict.write_text(
        "from fastapi import HTTPException\n"
        "def calcul(x):\n"
        "    return str(x)\n"
        "MESSAGES = {404: 'Ticket introuvable', 500: calcul(1)}\n"
        "def f(k):\n"
        "    raise HTTPException(400, MESSAGES.get(k, 'Actif introuvable'))\n",
        encoding="utf-8",
    )
    res_dyn_dict = extraire_appels_a_message(f_dyn_dict.read_text(encoding="utf-8"), f_dyn_dict)
    assert len(res_dyn_dict) == 1
    assert res_dyn_dict[0][3] is not None
    assert res_dyn_dict[0][5] is False

    # (c) .get(k, d) avec un defaut dynamique
    f_get_def = tmp_path / "get_defaut_dynamique.py"
    f_get_def.write_text(
        "from fastapi import HTTPException\n"
        "MESSAGES = {404: 'Ticket introuvable'}\n"
        "def f(k, d):\n"
        "    raise HTTPException(400, MESSAGES.get(k, d))\n",
        encoding="utf-8",
    )
    res_get_def = extraire_appels_a_message(f_get_def.read_text(encoding="utf-8"), f_get_def)
    assert len(res_get_def) == 1
    assert res_get_def[0][3] is not None
    assert res_get_def[0][5] is False

    # (d) .get(k) or d avec un terme dynamique
    f_or_dyn = tmp_path / "or_terme_dynamique.py"
    f_or_dyn.write_text(
        "from fastapi import HTTPException\n"
        "MESSAGES = {404: 'Ticket introuvable'}\n"
        "def f(k, d):\n"
        "    raise HTTPException(400, MESSAGES.get(k) or d)\n",
        encoding="utf-8",
    )
    res_or_dyn = extraire_appels_a_message(f_or_dyn.read_text(encoding="utf-8"), f_or_dyn)
    assert len(res_or_dyn) == 1
    assert res_or_dyn[0][3] is not None
    assert res_or_dyn[0][5] is False

    # (e) return mixte, un couvert et un non
    (tmp_path / "regles_mixte.py").write_text(
        "def motif(x):\n"
        "    if x:\n"
        "        return 'Actif introuvable'\n"
        "    return 'Message absent du registre'\n",
        encoding="utf-8",
    )
    f_mixte = tmp_path / "appel_mixte.py"
    f_mixte.write_text(
        "from fastapi import HTTPException\n"
        "from . import regles_mixte\n"
        "def f(v):\n"
        "    m = regles_mixte.motif(v)\n"
        "    raise HTTPException(400, m)\n",
        encoding="utf-8",
    )
    res_mixte = extraire_appels_a_message(f_mixte.read_text(encoding="utf-8"), f_mixte)
    assert len(res_mixte) == 1
    assert res_mixte[0][1] == "Message absent du registre"
    assert res_mixte[0][5] is False


def test_ast_m2_refuse_dict_masque_par_parametre_ou_locale(tmp_path):
    """(f) Un parametre ou une variable locale homonyme d'un dict de module ne doit pas etre prouve."""
    fichier = tmp_path / "homonyme.py"
    fichier.write_text(
        "from fastapi import HTTPException\n"
        "MESSAGES = {404: 'Ticket introuvable'}\n"
        "def f(k, MESSAGES):\n"
        "    raise HTTPException(400, MESSAGES.get(k))\n"
        "def g(k, autre):\n"
        "    MESSAGES = autre\n"
        "    raise HTTPException(400, MESSAGES.get(k))\n",
        encoding="utf-8",
    )
    res = extraire_appels_a_message(fichier.read_text(encoding="utf-8"), fichier)
    assert len(res) == 2
    for occ in res:
        assert occ[3] is not None
        assert occ[5] is False


def test_ast_m2_resout_fstring_couverte_par_motif_dans_return_fonction(tmp_path):
    """M2 accepte un return f-string couvert par un MOTIFS existant et refuse une f-string non couverte."""
    (tmp_path / "regles_ok.py").write_text(
        "def motif(code_parent):\n"
        "    if not code_parent:\n"
        "        return None\n"
        "    return f'Entit\\xe9 parente inconnue : {code_parent}'\n",
        encoding="utf-8",
    )
    (tmp_path / "regles_ko.py").write_text(
        "def motif(x):\n"
        "    return f'Message dynamique inconnu : {x}'\n",
        encoding="utf-8",
    )
    appelant = tmp_path / "demo.py"
    appelant.write_text(
        "from fastapi import HTTPException\n"
        "from . import regles_ok, regles_ko\n"
        "def f(v):\n"
        "    m = regles_ok.motif(v)\n"
        "    if m:\n"
        "        raise HTTPException(400, m)\n"
        "def g(v):\n"
        "    m = regles_ko.motif(v)\n"
        "    if m:\n"
        "        raise HTTPException(400, m)\n",
        encoding="utf-8",
    )
    res = extraire_appels_a_message(appelant.read_text(encoding="utf-8"), appelant)
    assert len(res) == 2
    assert res[0][3] is None and res[0][5] is True
    assert res[1][3] is not None and res[1][5] is False


def test_entrees_f1_f2_prouvables_absentes_des_listes_et_prouvees_par_ast():
    """Critere 1 : plus aucune entree F1/F2 prouvable en liste ; lecture_minimisee:46 reste en M3."""
    restantes = ENTREES_F1_F2_PROUVEES & MESSAGES_NON_LITTERAUX_EN_ATTENTE
    assert not restantes, f"Entrees F1/F2 encore en attente : {sorted(restantes)}"
    restantes_cat = ENTREES_F1_F2_PROUVEES & set(CATEGORIES_EN_ATTENTE)
    assert not restantes_cat, f"Entrees F1/F2 encore categorisees : {sorted(restantes_cat)}"
    assert CATEGORIES_EN_ATTENTE.get(("lecture_minimisee.py", 46)) == "parametre_fonction"

    par_site = {(o.chemin, o.ligne): o for o in extraire_appels_a_message_hors_v1(DOSSIER_APP)}
    for site in (("confirmations.py", 1007), ("routers/assets.py", 122), ("routers/entites.py", 59)):
        occ = par_site[site]
        assert occ.raison_non_resolu is None, f"{site} non resolu : {occ.raison_non_resolu}"
        assert occ.relais_couvert is True, f"{site} non prouve par M2 : {occ}"


def test_neutralite_refus_hors_perimetre_et_regles_materiel():
    """Critere 2 : refus hors perimetre neutre (meme statut et corps que inexistant) et 3 refus materiel."""
    # lecture_minimisee : 404 identique a "Utilisateur introuvable"
    with pytest.raises(HTTPException) as exc_lecture:
        lecture_minimisee.refuser_sans_detail(Role.lecture, "Utilisateur introuvable")
    assert exc_lecture.value.status_code == 404
    assert exc_lecture.value.detail == "Utilisateur introuvable"
    assert code_pour_message(exc_lecture.value.detail) == "utilisateur_introuvable"

    # scope : refus hors perimetre neutre (403)
    portee_limitee = scope.Scope(globale=False, ids=frozenset({1}))
    with pytest.raises(HTTPException) as exc_scope:
        scope.require_in_scope(portee_limitee, 999)
    assert exc_scope.value.status_code == 403
    assert code_pour_message(exc_scope.value.detail) == "entite_hors_perimetre"

    # confirmations : verdict 404 sans motif connu -> meme corps que INTROUVABLE
    verdict_404 = SimpleNamespace(statut=None, motif="inexistant", code=404)
    with pytest.raises(HTTPException) as exc_conf:
        confirmations._refuser(None, None, verdict_404)
    assert exc_conf.value.status_code == 404
    assert exc_conf.value.detail == confirmations.INTROUVABLE
    assert code_pour_message(exc_conf.value.detail) == "confirmation_introuvable"

    # regles_materiel : les 3 messages de refus inchanges et enregistres
    cas = [
        (AssetBase(), "Champs obligatoires manquants : type ; num\u00e9ro de s\u00e9rie ou identifiant interne"),
        (AssetBase(numero_serie="ZZ-SN-1"), "Champs obligatoires manquants : type"),
        (AssetBase(type="PC"), "Champs obligatoires manquants : num\u00e9ro de s\u00e9rie ou identifiant interne"),
    ]
    for saisie, attendu in cas:
        msg = regles_materiel.message_refus(saisie)
        assert msg == attendu
        assert code_pour_message(msg) is not None
    assert regles_materiel.message_refus(AssetBase(type="PC", numero_serie="ZZ-SN-1")) is None
