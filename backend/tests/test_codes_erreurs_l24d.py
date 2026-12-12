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

"""Tests du lot L24d (#539) : couverture prouvable des relais dans
connecteurs_actions.py, routers/import_data.py, routers/integrations.py et routers/webhooks_api.py."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app
from app import arrivees, connecteurs_actions, jetons_duree, jetons_reseau, xlsx_io
from app.codes_erreurs import code_pour_message, extraire_appels_a_message_hors_v1
from app.routers import import_data, integrations
from tests.test_codes_erreurs import MESSAGES_NON_LITTERAUX_EN_ATTENTE

DOSSIER_APP_INSTALLE = Path(app.__file__).resolve().parent

FICHIERS_PERIMETRE_L24D = frozenset({
    "connecteurs_actions.py",
    "routers/import_data.py",
    "routers/integrations.py",
    "routers/webhooks_api.py",
})


def test_aucune_entree_en_attente_sur_perimetre_l24d():
    """Critere 1 : plus aucune entree en attente pour les 4 fichiers du perimetre L24d."""
    restantes = sorted(
        (fichier, ligne)
        for fichier, ligne in MESSAGES_NON_LITTERAUX_EN_ATTENTE
        if fichier in FICHIERS_PERIMETRE_L24D
    )
    assert not restantes, f"Entrees toujours en attente sur L24d : {restantes}"


def test_ast_perimetre_l24d_integralement_resolu():
    """Critere 1 : chaque HTTPException/Refus/RefusDeRole des 4 fichiers est resolu et au registre."""
    erreurs = []
    for occ in extraire_appels_a_message_hors_v1(DOSSIER_APP_INSTALLE):
        if occ.chemin not in FICHIERS_PERIMETRE_L24D:
            continue
        if occ.raison_non_resolu is not None:
            erreurs.append(f"{occ.chemin}:{occ.ligne}: non resolu ({occ.raison_non_resolu})")
        elif occ.est_fstring_non_couverte:
            erreurs.append(f"{occ.chemin}:{occ.ligne}: f-string non couverte")
        elif code_pour_message(occ.message) is None:
            erreurs.append(f"{occ.chemin}:{occ.ligne}: absent du registre ({occ.message!r})")
    assert not erreurs, "\n".join(erreurs)


def test_connecteurs_actions_refus_ecran_statuts_et_messages(monkeypatch):
    """Critere 2 : _importer et lire_glpi conservent statuts (413/422/409/502) et textes neutres."""
    kind_valide = next(iter(import_data.HANDLERS))
    for code_src, code_att in ((400, 422), (409, 409), (503, 502)):
        monkeypatch.setattr(
            import_data,
            "_importer",
            lambda *a, _c=code_src, **kw: (_ for _ in ()).throw(HTTPException(_c, "detail interne")),
        )
        with pytest.raises(arrivees.Refus) as exc_info:
            connecteurs_actions._importer(
                None,
                {"kind": kind_valide, "fichier": "YWI="},
                SimpleNamespace(globale=True),
                SimpleNamespace(username="admin"),
                simulation=True,
                acteur="admin",
            )
        assert exc_info.value.code == code_att
        assert exc_info.value.message == connecteurs_actions.FICHIER_REFUSE
        assert code_pour_message(exc_info.value.message) == "connecteur_fichier_refuse"

    monkeypatch.setattr(
        import_data,
        "_importer",
        lambda *a, **kw: (_ for _ in ()).throw(
            HTTPException(413, f"Trop de lignes (maximum {import_data.MAX_IMPORT_ROWS})")
        ),
    )
    with pytest.raises(arrivees.Refus) as exc_info:
        connecteurs_actions._importer(
            None,
            {"kind": kind_valide, "fichier": "YWI="},
            SimpleNamespace(globale=True),
            SimpleNamespace(username="admin"),
            simulation=True,
            acteur="admin",
        )
    assert exc_info.value.code == 413
    assert exc_info.value.message == f"Trop de lignes (maximum {import_data.MAX_IMPORT_ROWS})"
    assert code_pour_message(exc_info.value.message) == "import_trop_de_lignes"

    for code_src, code_att in ((400, 422), (409, 409), (500, 502)):
        monkeypatch.setattr(
            connecteurs_actions.glpi_admin,
            "lire_glpi",
            lambda *a, _c=code_src, **kw: (_ for _ in ()).throw(HTTPException(_c, "hote https://glpi.interne")),
        )
        with pytest.raises(arrivees.Refus) as exc_info:
            connecteurs_actions.lire_glpi(None)
        assert exc_info.value.code == code_att
        assert exc_info.value.message == connecteurs_actions.GLPI_INJOIGNABLE
        assert code_pour_message(exc_info.value.message) == "connecteur_glpi_injoignable"


def test_connecteurs_actions_appliquer_reglages_glpi_exhaustif(monkeypatch):
    """Tous les refus possibles de glpi_admin.appliquer_config(verifier_url=False) sont relayes a l'identique."""
    glpi_admin_path = DOSSIER_APP_INSTALLE / "routers" / "glpi_admin.py"
    arbre = ast.parse(glpi_admin_path.read_text(encoding="utf-8"))
    fn = next(
        n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == "appliquer_config"
    )
    messages_glpi = [
        n.args[1].value
        for n in ast.walk(fn)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "HTTPException"
        and len(n.args) >= 2
        and isinstance(n.args[1], ast.Constant)
        and isinstance(n.args[1].value, str)
    ]
    assert len(messages_glpi) == 5

    config = {
        "url": "https://glpi.exemple.test",
        "verifier_cert": True,
        "actif": False,
        "types_computer": [],
        "types_phone": [],
        "entites": {},
        "entite_kikan": None,
        "entite_glpi": 0,
        "profil": "",
        "champs": {},
    }
    for msg in messages_glpi:
        monkeypatch.setattr(
            connecteurs_actions.glpi_admin,
            "appliquer_config",
            lambda *a, _m=msg, **kw: (_ for _ in ()).throw(HTTPException(400, _m)),
        )
        with pytest.raises(arrivees.Refus) as exc_info:
            connecteurs_actions._appliquer_reglages_glpi(None, config, {})
        assert exc_info.value.code == 409
        assert exc_info.value.message == msg
        assert code_pour_message(exc_info.value.message) is not None


def test_import_data_xlsx_error_exhaustif(monkeypatch):
    """Tous les messages XlsxError de xlsx_io.py sont relayes en 400 a l'identique et au registre."""
    xlsx_path = DOSSIER_APP_INSTALLE / "xlsx_io.py"
    arbre = ast.parse(xlsx_path.read_text(encoding="utf-8"))
    messages_xlsx = {
        n.args[0].value
        for n in ast.walk(arbre)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "XlsxError"
        and n.args
        and isinstance(n.args[0], ast.Constant)
        and isinstance(n.args[0].value, str)
    }
    assert len(messages_xlsx) >= 9

    monkeypatch.setattr(import_data.xlsx_io, "is_xlsx", lambda raw: True)
    for msg in sorted(messages_xlsx):
        monkeypatch.setattr(
            import_data.xlsx_io,
            "read_xlsx",
            lambda *a, _m=msg, **kw: (_ for _ in ()).throw(xlsx_io.XlsxError(_m)),
        )
        with pytest.raises(HTTPException) as exc_info:
            import_data._importer(
                "actifs",
                b"PK\x03\x04",
                True,
                False,
                None,
                None,
                SimpleNamespace(username="admin"),
                SimpleNamespace(globale=True),
            )
        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == msg
        assert code_pour_message(exc_info.value.detail) is not None


def test_integrations_reseaux_et_duree_exhaustif():
    """Tous les refus ValueError de jetons_reseau et DUREE_HORS_BORNES sont relayes en 422 au registre."""
    cas_reseaux = [
        ("externe", ["pas-une-ip"], jetons_reseau.RESEAU_INVALIDE, "jeton_reseau_invalide"),
        ("externe", ["10.0.0.0/8"], jetons_reseau.RESEAU_TROP_LARGE, "jeton_reseau_trop_large"),
        (
            "externe",
            [f"10.0.0.{i}/32" for i in range(jetons_reseau.MAX_RESEAUX + 1)],
            jetons_reseau.TROP_DE_RESEAUX,
            "jeton_trop_de_reseaux",
        ),
        ("local", [], jetons_reseau.LOCAL_SANS_IP, "jeton_local_sans_ip"),
        ("inconnu", [], "H\u00e9bergement inconnu", "jeton_hebergement_inconnu"),
    ]
    for hebergement, entrees, msg_attendu, code_attendu in cas_reseaux:
        with pytest.raises(HTTPException) as exc_info:
            integrations._reseaux(hebergement, entrees)
        assert exc_info.value.status_code == 422
        assert exc_info.value.detail == msg_attendu
        assert code_pour_message(exc_info.value.detail) == code_attendu

    assert jetons_duree.DUREE_HORS_BORNES == "Dur\u00e9e de validit\u00e9 : 1 \u00e0 365 jours"
    assert code_pour_message(jetons_duree.DUREE_HORS_BORNES) == "jeton_duree_hors_bornes"
