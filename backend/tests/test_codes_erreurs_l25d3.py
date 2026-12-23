# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (MiniMax, MiniMax AI).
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
"""Tests du lot L25d3 (#539) : couverture prouvable des 6 relais de la famille F3 (exception metier relayee).

Verifie :
- les 6 entrees du lot ont quitte MESSAGES_NON_LITTERAUX_EN_ATTENTE et leur site est resolu par l'AST ;
- chaque motif possible de postes.motif_affichable est relaye a l'identique par routers/postes._erreur, avec le
  meme statut HTTP, un code au registre et ses cles fr/en ;
- routers/users._poste ne relaie jamais la valeur saisie (code de poste DEMO-INCONNU) ;
- routers/lifecycle._erreur_signature relaie a l'identique chaque message de SignatureImageError (400).
"""
import ast
import itertools
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")

import app
from app import postes, postes_demandes, signature_image
from app.codes_erreurs import code_pour_message, extraire_appels_a_message_hors_v1
from app.routers import lifecycle
from app.routers import postes as routeur_postes
from app.routers import users as routeur_users
from tests.test_codes_erreurs import MESSAGES_NON_LITTERAUX_EN_ATTENTE

DOSSIER_APP_INSTALLE = Path(app.__file__).resolve().parent
RACINE_DEPOT = DOSSIER_APP_INSTALLE.parent.parent

ENTREES_L25D3 = frozenset({
    ("routers/postes.py", 110),
    ("routers/postes.py", 112),
    ("routers/postes.py", 113),
    ("routers/postes.py", 239),
    ("routers/users.py", 55),
    ("routers/lifecycle.py", 168),
})

FICHIERS_L25D3 = frozenset({"routers/postes.py", "routers/users.py", "routers/lifecycle.py"})

CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')

# Motifs leves par postes.py, postes_demandes.py et le routeur : (classe d'exception, statut HTTP attendu).
NOMS_EXCEPTIONS = {
    "PosteInvalide": (postes.PosteInvalide, 422),
    "PosteConflit": (postes.PosteConflit, 409),
    "DemandeInterdite": (postes_demandes.DemandeInterdite, 403),
    "TropDeDemandes": (postes_demandes.TropDeDemandes, 429),
}
MODULES_SOURCES = {
    "postes.py": postes,
    "postes_demandes.py": postes_demandes,
    "routers/postes.py": routeur_postes,
}

# Valeurs representatives de chaque expression dynamique d'un motif (donnees fictives).
ECHANTILLONS = {
    "MAX_NB_ALIAS": (postes.MAX_NB_ALIAS,),
    "MAX_MOTIF": (postes_demandes.MAX_MOTIF,),
    "IMPORT_MAX_OCTETS": (postes.IMPORT_MAX_OCTETS,),
    "IMPORT_MAX_CARACTERES": (postes.IMPORT_MAX_CARACTERES,),
    "IMPORT_MAX_LIGNES": (postes.IMPORT_MAX_LIGNES,),
    "autre.code": ("DEMO-A",),
    "existant.code": ("DEMO-A",),
    "existant.libelle": ("Poste d\u00e9mo",),
    "sorted(communs)[0]": ("Poste d\u00e9mo",),
    "changement.salaries": (3,),
    "actuels": (3,),
    "exc": ("octets illisibles",),
}
# Champs reellement passes a postes._texte (postes.py) et a postes_demandes.nettoyer_texte_court (postes_demandes.py).
CHAMPS_PAR_MODULE = {
    "postes.py": ("Libell\u00e9", "Code", "Alias"),
    "postes_demandes.py": ("Motif", "Commentaire"),
    "routers/postes.py": (),
}
MAXIMUM_PAR_CHAMP = {
    "Libell\u00e9": postes.MAX_LIBELLE,
    "Code": postes.MAX_CODE,
    "Alias": postes.MAX_ALIAS,
    "Motif": postes_demandes.MAX_MOTIF,
    "Commentaire": postes_demandes.MAX_MOTIF,
}


def _squelette(noeud: ast.JoinedStr) -> str:
    """Squelette d'une f-string : chaque valeur dynamique remplacee par "{}"."""
    morceaux = []
    for valeur in noeud.values:
        morceaux.append(valeur.value if isinstance(valeur, ast.Constant) else "{}")
    return "".join(morceaux)


def _textes(argument: ast.AST, module, relatif: str) -> list[str]:
    """Tous les textes que peut produire l'argument d'un raise (litteral, constante de module, f-string rendue)."""
    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
        return [argument.value]
    if isinstance(argument, ast.Name):
        return [getattr(module, argument.id)]
    assert isinstance(argument, ast.JoinedStr), f"Argument de raise inattendu : {ast.unparse(argument)}"
    expressions = [ast.unparse(v.value) for v in argument.values if isinstance(v, ast.FormattedValue)]
    echantillons = dict(ECHANTILLONS, champ=CHAMPS_PAR_MODULE[relatif])
    sans_echantillon = [e for e in expressions if e not in echantillons and e != "maximum"]
    assert not sans_echantillon, f"Expressions dynamiques sans echantillon : {sans_echantillon}"
    choix = [echantillons[e] if e != "maximum" else ("maximum",) for e in expressions]
    textes = []
    for combinaison in itertools.product(*choix):
        valeurs = dict(zip(expressions, combinaison))
        if "maximum" in valeurs:
            assert "champ" in valeurs, "maximum sans champ : impossible de rendre le motif"
            valeurs["maximum"] = MAXIMUM_PAR_CHAMP[valeurs["champ"]]
        morceaux = []
        indice = 0
        for valeur in argument.values:
            if isinstance(valeur, ast.Constant):
                morceaux.append(valeur.value)
            else:
                morceaux.append(str(valeurs[expressions[indice]]))
                indice += 1
        textes.append("".join(morceaux))
    return textes


def _motifs_sources() -> list[tuple[type, int, str]]:
    """(classe, statut attendu, texte) de chaque motif leve par les modules appeles par _erreur."""
    resultats = []
    for relatif, module in MODULES_SOURCES.items():
        arbre = ast.parse((DOSSIER_APP_INSTALLE / relatif).read_text(encoding="utf-8"))
        for noeud in ast.walk(arbre):
            if not (isinstance(noeud, ast.Raise) and isinstance(noeud.exc, ast.Call)):
                continue
            fonction = noeud.exc.func
            nom = fonction.attr if isinstance(fonction, ast.Attribute) else getattr(fonction, "id", None)
            if nom not in NOMS_EXCEPTIONS:
                continue
            classe, statut = NOMS_EXCEPTIONS[nom]
            for texte in _textes(noeud.exc.args[0], module, relatif):
                resultats.append((classe, statut, texte))
    return resultats


def _squelettes_sources() -> set[str]:
    """Squelettes des f-strings utilisees comme motif par les modules appeles par _erreur."""
    squelettes = set()
    for relatif in MODULES_SOURCES:
        arbre = ast.parse((DOSSIER_APP_INSTALLE / relatif).read_text(encoding="utf-8"))
        for noeud in ast.walk(arbre):
            if not (isinstance(noeud, ast.Raise) and isinstance(noeud.exc, ast.Call)):
                continue
            fonction = noeud.exc.func
            nom = fonction.attr if isinstance(fonction, ast.Attribute) else getattr(fonction, "id", None)
            if nom in NOMS_EXCEPTIONS and isinstance(noeud.exc.args[0], ast.JoinedStr):
                squelettes.add(_squelette(noeud.exc.args[0]))
    return squelettes


def _branches_erreur() -> list[tuple[str, str]]:
    """(genre, valeur) du detail de chaque HTTPException construit par routers/postes._erreur."""
    arbre = ast.parse((DOSSIER_APP_INSTALLE / "routers" / "postes.py").read_text(encoding="utf-8"))
    fonction = next(n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == "_erreur")
    branches = []
    for noeud in ast.walk(fonction):
        if not (isinstance(noeud, ast.Call) and isinstance(noeud.func, ast.Name) and noeud.func.id == "HTTPException"):
            continue
        detail = noeud.args[1]
        if isinstance(detail, ast.Constant):
            branches.append(("litteral", detail.value))
        elif isinstance(detail, ast.JoinedStr):
            branches.append(("fstring", _squelette(detail)))
        elif isinstance(detail, ast.Attribute):
            branches.append(("constante", ast.unparse(detail)))
        else:
            branches.append(("autre", ast.unparse(detail)))
    return branches


def _messages_signature() -> set[str]:
    """Tous les messages litteraux leves par SignatureImageError dans signature_image.py."""
    arbre = ast.parse((DOSSIER_APP_INSTALLE / "signature_image.py").read_text(encoding="utf-8"))
    return {
        noeud.exc.args[0].value
        for noeud in ast.walk(arbre)
        if isinstance(noeud, ast.Raise)
        and isinstance(noeud.exc, ast.Call)
        and getattr(noeud.exc.func, "id", None) == "SignatureImageError"
        and noeud.exc.args
        and isinstance(noeud.exc.args[0], ast.Constant)
        and isinstance(noeud.exc.args[0].value, str)
    }


def test_les_six_entrees_du_lot_quittent_la_liste_dattente():
    """Critere 1 : plus aucune des 6 entrees du lot dans MESSAGES_NON_LITTERAUX_EN_ATTENTE."""
    restantes = sorted(ENTREES_L25D3 & MESSAGES_NON_LITTERAUX_EN_ATTENTE)
    assert not restantes, f"Entrees toujours en attente sur L25d3 : {restantes}"


def test_ast_des_trois_routeurs_sans_trou_hors_liste_dattente():
    """Critere 1 : dans les 3 fichiers du lot, tout site non resolu ou sans code est dans la liste d'attente."""
    trous = []
    for occ in extraire_appels_a_message_hors_v1(DOSSIER_APP_INSTALLE):
        if occ.chemin not in FICHIERS_L25D3:
            continue
        cle = (occ.chemin, occ.ligne)
        if occ.raison_non_resolu is not None:
            if cle not in MESSAGES_NON_LITTERAUX_EN_ATTENTE:
                trous.append(f"{occ.chemin}:{occ.ligne}: non resolu ({occ.raison_non_resolu})")
        elif occ.est_fstring_non_couverte:
            trous.append(f"{occ.chemin}:{occ.ligne}: f-string non couverte par CODES ni MOTIFS")
        elif occ.relais_couvert:
            continue  # relais pur (M1, lot L25d1) : ses sources sont prouvees couvertes par le test de test_codes_erreurs.py
        elif code_pour_message(occ.message) is None and cle not in MESSAGES_NON_LITTERAUX_EN_ATTENTE:
            trous.append(f"{occ.chemin}:{occ.ligne}: absent du registre ({occ.message!r})")
    assert not trous, "\n".join(trous)


def test_chaque_motif_de_postes_est_relaye_a_lidentique_avec_un_code():
    """Critere 2 : chaque motif possible de postes.motif_affichable est relaye tel quel, meme statut, avec un code."""
    motifs = _motifs_sources()
    assert len({texte for _, _, texte in motifs}) >= 40, "Inventaire des motifs suspects : trop peu de motifs"
    for classe, statut, texte in motifs:
        refus = routeur_postes._erreur(classe(texte))
        assert isinstance(refus, HTTPException)
        assert refus.status_code == statut, f"{texte!r} : statut {refus.status_code} au lieu de {statut}"
        assert refus.detail == texte, f"{texte!r} relaye en {refus.detail!r}"
        assert code_pour_message(texte) is not None, f"{texte!r} absent du registre"


def test_exception_inattendue_relayee_par_le_message_neutre():
    """Une exception qui n'est pas un refus prevu reste un 422 au message neutre (detail au journal)."""
    refus = routeur_postes._erreur(ValueError("detail interne"))
    assert refus.status_code == 422
    assert refus.detail == postes.MOTIF_INATTENDU
    assert code_pour_message(refus.detail) == "postes_refus_inattendu"


def test_chaque_branche_de_erreur_correspond_a_un_motif_source():
    """Critere 2 (sens inverse) : aucune branche de _erreur sans motif correspondant dans les sources."""
    textes = {texte for _, _, texte in _motifs_sources()} | {postes.MOTIF_INATTENDU}
    squelettes = _squelettes_sources()
    branches = _branches_erreur()
    assert len(branches) >= 40, "Trop peu de branches dans _erreur"
    for genre, valeur in branches:
        if genre == "litteral":
            assert valeur in textes, f"Branche sans motif source : {valeur!r}"
        elif genre == "fstring":
            assert valeur in squelettes, f"Branche f-string sans motif source : {valeur!r}"
        elif genre == "constante":
            assert valeur == "postes.MOTIF_INATTENDU", f"Constante inattendue : {valeur}"
        else:
            raise AssertionError(f"Branche non tra\u00e7able : {valeur}")


def test_users_ne_relaye_jamais_la_valeur_saisie():
    """Critere 3 : un code de poste fictif inconnu est refuse en 422, sans que la valeur saisie entre dans le code."""
    session = SimpleNamespace(exec=lambda *_a, **_k: SimpleNamespace(all=lambda: []))
    with pytest.raises(HTTPException) as infos:
        routeur_users._poste(session, "DEMO-INCONNU", None)
    refus = infos.value
    assert refus.status_code == 422
    assert refus.detail == postes.MOTIF_POSTE_INCONNU
    assert "DEMO-INCONNU" not in refus.detail
    code = code_pour_message(refus.detail)
    assert code == "poste_inconnu_ou_desactive"
    assert "DEMO-INCONNU" not in code


def test_code_saisi_ne_leve_quun_motif_fixe():
    """Critere 3 : postes.code_saisi ne leve qu'un motif fixe (constante), jamais la valeur saisie."""
    arbre = ast.parse((DOSSIER_APP_INSTALLE / "postes.py").read_text(encoding="utf-8"))
    fonction = next(n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == "code_saisi")
    levees = [n for n in ast.walk(fonction) if isinstance(n, ast.Raise)]
    assert len(levees) == 1
    argument = levees[0].exc.args[0]
    assert isinstance(argument, ast.Name) and argument.id == "MOTIF_POSTE_INCONNU"


def test_signature_image_relayee_a_lidentique_avec_un_code():
    """Critere 4 : chaque message de SignatureImageError est relaye en 400, texte inchange, avec un code."""
    messages = _messages_signature()
    assert len(messages) == 9, f"Nombre de messages SignatureImageError inattendu : {len(messages)}"
    for message in sorted(messages):
        refus = lifecycle._erreur_signature(signature_image.SignatureImageError(message))
        assert refus.status_code == 400
        assert refus.detail == message, f"{message!r} relaye en {refus.detail!r}"
        assert code_pour_message(message) is not None, f"{message!r} absent du registre"


def test_signature_image_inconnue_relayee_par_un_message_neutre():
    """Un message de signature absent de la liste (ajout futur) ne fuit jamais tel quel : message neutre enregistre."""
    refus = lifecycle._erreur_signature(signature_image.SignatureImageError("Message non repertorie"))
    assert refus.status_code == 400
    assert refus.detail == "Image de signature illisible"
    assert code_pour_message(refus.detail) is not None


def test_cles_fr_en_de_chaque_motif_relaye():
    """Critere 2 et 4 : chaque code d'un motif relaye a sa cle erreurs.code.* en fr et en."""
    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    codes = {code_pour_message(texte) for _, _, texte in _motifs_sources()}
    codes.add(code_pour_message(postes.MOTIF_INATTENDU))
    codes.add(code_pour_message(postes.MOTIF_POSTE_INCONNU))
    codes |= {code_pour_message(message) for message in _messages_signature()}
    assert None not in codes, "Un motif relaye n'a pas de code"
    for langue in ("fr", "en"):
        cles = set(CLE_CODE_JS.findall((dossier_i18n / langue / "erreurs.js").read_text(encoding="utf-8")))
        absents = sorted(codes - cles)
        assert not absents, f"Codes absents de i18n/{langue}/erreurs.js : {absents}"
