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

"""Contrat des resultats d'ecriture /v1 (app/resultats.py) : chaque valeur qu'un service peut renvoyer vient de la definition
unique, et seules les valeurs ECRITS ouvrent une confirmation ; le contrat /v1 (ConfirmationStatutOut.resultat et effet) derive
ses enumerations de la meme definition. Lecture statique du code (sans base de donnees) : un service qui ecrirait "resultat": "constate" en dur, ou une
route qui proposerait une confirmation hors de ECRITS, fait echouer la CI. La relecture de bout en bout de chaque type de
confirmation est dans les suites tests/*_v1_check.py et tests/confirmation_check.py."""
import ast
from pathlib import Path

import pytest

import app
from app import confirmation_regles, resultats

RACINE = Path(app.__file__).resolve().parent
# Modules qui produisent un resultat d'ecriture /v1 (definition et relecture, services ecrits a l'ecran et par /v1, clic d'une
# confirmation, routes).
PRODUCTEURS = ("resultats.py", "arrivees.py", "besoins_api.py", "depart_api.py", "depart_service.py", "remise_api.py",
               "acces_regles.py", "acces_api.py", "echeance_api.py", "parametrage_api.py", "postes_api.py",
               "apparence_chartes_api.py", "tickets_securite_api.py", "tickets_suivi_api.py", "correctifs_appareils_api.py", "correctifs.py", "exploitation_actions.py", "connecteurs_actions.py", "revues_rgpd_actions.py",
               "comptes_entites_actions.py", "suppressions_api.py", "materiel_correction_api.py",
               "integration.py", "confirmations.py", "preparations_api.py",
               "routers/api_v1.py", "routers/api_v1_correctifs_appareils.py")
# Rapports propres, hors du contrat d'ecriture /v1 : synchronisation GLPI (ignore, erreur), import des postes (a_creer),
# essai d'envoi d'un e-mail (ecran Parametrage) et envoi d'un evenement de test des webhooks (ecran Parametrage).
# Depot d'une proposition de l'IA (propositions_ia) : "enregistree" ne dit rien d'une ecriture du ticket, jamais confirmee.
HORS_CONTRAT = ("glpi.py", "postes.py", "propositions_ia.py", "routers/mail_admin.py", "routers/webhooks_api.py")
# Fonctions dont la valeur de retour est un resultat (lu ensuite par une cle "resultat").
FONCTIONS_RESULTAT = {"depart_service.py": "declarer", "acces_regles.py": "resultat_attribution"}
CONSTANTES = {nom: getattr(resultats, nom) for nom in dir(resultats) if nom.isupper() and isinstance(getattr(resultats, nom), str)}


def _arbre(nom):
    return ast.parse((RACINE / nom).read_text(encoding="utf-8"))


def _positions(nom, arbre):
    """Expressions qui donnent un resultat : valeur de la cle "resultat", second argument de integration._result, variable
    status d'integration, retour des fonctions de FONCTIONS_RESULTAT."""
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Dict):
            yield from (v for k, v in zip(noeud.keys, noeud.values) if isinstance(k, ast.Constant) and k.value == "resultat")
        elif isinstance(noeud, ast.Call) and getattr(noeud.func, "id", None) == "_result" and len(noeud.args) > 1:
            yield noeud.args[1]
        elif nom == "integration.py" and isinstance(noeud, ast.Assign) and \
                any(getattr(c, "id", None) == "status" for c in noeud.targets):
            yield noeud.value
        elif isinstance(noeud, ast.FunctionDef) and noeud.name == FONCTIONS_RESULTAT.get(nom):
            yield from (r.value for r in ast.walk(noeud) if isinstance(r, ast.Return) and r.value is not None)


def _valeurs(expr):
    """(constantes de resultats designees, litteraux en dur) d'une expression ; une autre expression transmet un resultat
    deja produit ailleurs (resultat["resultat"], ecrit.resultat...)."""
    if isinstance(expr, ast.IfExp):
        a, b = _valeurs(expr.body), _valeurs(expr.orelse)
        return a[0] | b[0], a[1] | b[1]
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return set(), {expr.value}
    nom = expr.id if isinstance(expr, ast.Name) else (
        expr.attr if isinstance(expr, ast.Attribute) and getattr(expr.value, "id", None) == "resultats" else None)
    if nom in CONSTANTES:
        return {CONSTANTES[nom]}, set()
    return set(), set()


@pytest.mark.parametrize("nom", PRODUCTEURS)
def test_aucun_resultat_en_dur_hors_de_la_definition_unique(nom):
    arbre = _arbre(nom)
    designes, en_dur = set(), set()
    for expr in _positions(nom, arbre):
        d, l = _valeurs(expr)
        designes |= d
        en_dur |= l
    assert en_dur == set(), f"{nom} : resultat ecrit en dur, a prendre dans app/resultats.py : {sorted(en_dur)}"
    assert designes <= set(resultats.TOUS)


def test_tout_module_qui_produit_un_resultat_est_controle():
    for chemin in RACINE.rglob("*.py"):
        nom = chemin.relative_to(RACINE).as_posix()
        if nom in PRODUCTEURS or nom in HORS_CONTRAT:
            continue
        assert not list(_positions(nom, ast.parse(chemin.read_text(encoding="utf-8")))), \
            f"{nom} produit un resultat : l'ajouter a PRODUCTEURS (ou a HORS_CONTRAT avec sa raison)"


def test_chaque_confirmation_proposee_est_un_resultat_du_contrat():
    """Le resultat valide au clic est celui de la simulation (verdict_execution) : il suffit que chaque proposition soit dans
    ECRITS. Arguments constants : verifies ici ; arguments lus a l'execution : filtres par RESULTATS_ECRITS ou par inchange."""
    constants, dynamiques = set(), []
    for noeud in ast.walk(_arbre("routers/api_v1.py")):
        if isinstance(noeud, ast.Call) and getattr(noeud.func, "id", None) == "_proposer":
            d, l = _valeurs(noeud.args[4])
            assert not l, "_proposer avec un resultat en dur"
            constants |= d
            if not d:
                dynamiques.append(ast.unparse(noeud.args[4]))
    assert resultats.SUPPRIME in constants   # retrait d'un acces : la relecture repondait 500 avant le correctif
    assert constants <= set(resultats.ECRITS)
    assert dynamiques == ["resultat['resultat']", "resultat['resultat']", "resultat['resultat']",
                          "prep['resultat']", "prep['resultat']", "prep['resultat']", "prep['resultat']"]


def _annotation(champ_nom):
    classe = next(n for n in ast.walk(_arbre("routers/api_v1.py"))
                  if isinstance(n, ast.ClassDef) and n.name == "ConfirmationStatutOut")
    champ = next(n for n in classe.body if isinstance(n, ast.AnnAssign) and n.target.id == champ_nom)
    return ast.unparse(champ.annotation), champ.value


def test_le_contrat_v1_derive_resultat_et_effet_de_la_definition_unique():
    assert confirmation_regles.RESULTATS_ECRITS is resultats.ECRITS
    assert _annotation("resultat")[0] == "Literal[resultats.RESULTATS_RELUS] | None"
    annotation, defaut = _annotation("effet")
    assert annotation == "Literal[resultats.EFFETS] | None"
    assert "default=None" in ast.unparse(defaut)   # champ facultatif : ajout sans rupture du contrat


def test_enumeration_publiee_de_resultat_figee():
    # Contrat 1.5.0 : une valeur ajoutee ici serait une rupture (oasdiff) ; un effet nouveau va dans EFFETS.
    assert resultats.RESULTATS_RELUS == ("cree", "modifie", "lie")
    assert set(resultats.RESULTATS_RELUS) <= set(resultats.EFFETS)


def test_effet_couvre_chaque_ecriture_qui_ouvre_une_confirmation():
    assert set(resultats.EFFETS) == set(resultats.ECRITS)


@pytest.mark.parametrize("ecrit", resultats.ECRITS)
def test_relecture_d_une_confirmation_validee(ecrit):
    vue = resultats.relu(ecrit)
    assert vue["effet"] == ecrit
    assert vue["resultat"] == (ecrit if ecrit in resultats.RESULTATS_RELUS else None)


def test_relecture_d_un_retrait_resultat_null_effet_supprime():
    assert resultats.relu(resultats.SUPPRIME) == {"resultat": None, "effet": "supprime"}
    assert resultats.relu(None) == {"resultat": None, "effet": None}


def test_valeurs_distinctes_et_ensembles_disjoints():
    assert len(set(resultats.TOUS)) == len(resultats.TOUS)
    assert not set(resultats.ECRITS) & set(resultats.SANS_ECRITURE)
