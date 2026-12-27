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

"""Tests unitaires (sans base) des regles /v1 d'administration des postes (lot 1a, partie 2).

Verifie les droits dedies (postes_validation, postes_code_ecriture), le refus du role RH, la table CONFIRMABLES,
les operations, les champs de recapitulatif et la preparation du CSV d'import.
"""
import base64

import pytest

from app import arrivees, confirmation_regles as cr, postes, postes_api


def test_droits_postes_reserves_a_informatique():
    assert {"postes_validation", "postes_code_ecriture"} <= cr.ROLE_DROITS["informatique"]
    assert "postes_validation" not in cr.ROLE_DROITS["rh"]
    assert "postes_code_ecriture" not in cr.ROLE_DROITS["rh"]


def test_genres_postes_dans_parametrage_et_confirmables():
    attendus = {
        "poste_demande_acceptation": ("postes_validation", "poste_demande_acceptation.accepter"),
        "poste_demande_refus": ("postes_validation", "poste_demande_refus.refuser"),
        "poste_creation": ("parametrage_ecriture", "poste_creation.creer"),
        "poste_modification": ("parametrage_ecriture", "poste_modification.modifier"),
        "poste_code": ("postes_code_ecriture", "poste_code.changer"),
        "postes_import": ("parametrage_ecriture", "postes_import.importer"),
    }
    for genre, (droit, op) in attendus.items():
        assert genre in cr.GENRES_POSTES
        assert genre in cr.GENRES_PARAMETRAGE
        assert cr.DROIT_ECRITURE[genre] == droit
        assert op in cr.OPERATIONS
        assert genre in cr.CHAMPS
        assert genre in cr.ESPACE_CIBLE
        assert genre in cr.ACTION_CLIC


def test_recapitulatif_poste_code_montre_le_nombre_de_salaries():
    lignes = cr.recapitulatif("poste_code.changer", {"poste_id": 7, "ancien": "ZZ_OLD", "nouveau": "ZZ_NEW", "salaries": 12})
    par_champ = {l["champ"]: l for l in lignes}
    assert par_champ["ancien"]["valeur"] == "ZZ_OLD"
    assert par_champ["nouveau"]["valeur"] == "ZZ_NEW"
    assert par_champ["salaries"]["valeur"] == "12"


def test_recapitulatif_postes_import_montre_creations_refus_et_plafond():
    creations = [{"code": f"ZZ-{i}", "libelle": f"Poste {i}"} for i in range(cr.IMPORT_APERCU_MAX + 4)]
    refus = [{"ligne": 50 + i, "code": f"BAD-{i}", "libelle": "Invalide", "message": "motif"} for i in range(2)]
    lignes = cr.recapitulatif("postes_import.importer", {
        "empreinte": "a" * 64, "a_creer": len(creations), "ignores": 1, "refuses": len(refus),
        "creations": creations, "refus_details": refus,
    })
    par_champ = {l["champ"]: l["valeur"] for l in lignes}
    assert par_champ["creations.0"] == "ZZ-0 : Poste 0"
    assert f"creations.{cr.IMPORT_APERCU_MAX - 1}" in par_champ
    assert f"creations.{cr.IMPORT_APERCU_MAX}" not in par_champ
    assert par_champ["creations.suite"] == "+ 4 autres"
    assert par_champ["refus.0"] == "BAD-0 : Invalide (motif)"
    assert par_champ["refus.1"] == "BAD-1 : Invalide (motif)"


def test_preparer_csv_import_exige_une_source_unique():
    with pytest.raises(arrivees.Refus) as e1:
        postes_api.preparer_csv_import(None, None)
    assert e1.value.code == 422

    with pytest.raises(arrivees.Refus) as e2:
        postes_api.preparer_csv_import("Y29kZTtsaWJlbGxlCg==", "code;libelle\n")
    assert e2.value.code == 422


def test_preparer_csv_import_accepte_texte_ou_base64_bom_win1252():
    texte, meta = postes_api.preparer_csv_import(None, "code;libelle\nZZ_A;Poste A\n")
    assert "ZZ_A" in texte and meta == {}

    bom = ("\ufeffcode;libelle;alias\nZZ_BOM;Poste BOM;\n").encode("utf-8")
    texte_bom, meta_bom = postes_api.preparer_csv_import(base64.b64encode(bom).decode("ascii"), None)
    assert "ZZ_BOM" in texte_bom and meta_bom.get("encodage")

    win = ("code;libelle;alias\nZZ_WIN;Op" + chr(0xE9) + "rateur;\n").encode("cp1252")
    texte_win, meta_win = postes_api.preparer_csv_import(base64.b64encode(win).decode("ascii"), None)
    assert "ZZ_WIN" in texte_win and meta_win.get("encodage")


def test_preparer_csv_import_refuse_caracteres_invisibles_et_controle():
    for bad in ("code;libelle;alias\nZZ-1;Agent\u200bde silo;\n",
                "code;libelle;alias\nZZ-1;Agent\u202ede silo;\n",
                "code;libelle;alias\nZZ-1;Agent\x07de silo;\n"):
        with pytest.raises(arrivees.Refus) as exc:
            postes_api.preparer_csv_import(None, bad)
        assert exc.value.code == 422

    assert postes.a_controle("Agent\u200bde silo") is True
    assert postes.a_controle("Agent\u202ede silo") is True
    assert postes.a_controle("Agent de silo") is False


@pytest.mark.parametrize("car", ["\u115F", "\u2800", "\u034F", "\u17B4", "\uFE00", "\U000E0100"])
def test_preparer_csv_import_refuse_nouveaux_invisibles(car):
    csv_bad = f"code;libelle;alias\nZZ-1;Agent{car}de silo;\n"
    with pytest.raises(arrivees.Refus) as exc:
        postes_api.preparer_csv_import(None, csv_bad)
    assert exc.value.code == 422


def test_preparer_csv_import_accepte_texte_ordinaire_et_espaces_typographiques():
    csv_ok = "code;libelle;alias\nZZ-1;Agent\u00A0de\u202Fsilo\u2009\u26A0\uFE0F;\n"
    texte, meta = postes_api.preparer_csv_import(None, csv_ok)
    assert "ZZ-1" in texte and meta == {}


def test_preparer_csv_import_reduit_u2028_et_u2029_en_espace():
    for sep in ("\u2028", "\u2029"):
        texte, _ = postes_api.preparer_csv_import(None, f"code;libelle;alias\nZZ-1;Agent{sep}silo;\n")
        lignes = postes.lire_csv(texte)
        assert len(lignes) == 1 and postes.nettoyer_libelle(lignes[0].libelle) == "Agent silo"


def test_preparer_csv_import_refuse_trop_gros_et_base64_invalide():
    with pytest.raises(arrivees.Refus) as exc1:
        postes_api.preparer_csv_import("!!!non-base64!!!", None)
    assert exc1.value.code == 422

    trop_gros = base64.b64encode(b"a" * (postes.IMPORT_MAX_OCTETS + 1)).decode("ascii")
    with pytest.raises(arrivees.Refus) as exc2:
        postes_api.preparer_csv_import(trop_gros, None)
    assert exc2.value.code == 422


CRLF = chr(13) + chr(10)
ACCENT_AIGU_COMBINANT = chr(0x301)


def _refus_csv(texte: str) -> str:
    with pytest.raises(arrivees.Refus) as exc:
        postes_api.preparer_csv_import(None, texte)
    assert exc.value.code == 422
    return exc.value.message


def test_refus_de_caractere_invisible_donne_la_ligne_et_le_code():
    tiret_conditionnel = chr(0xAD)   # octet 0xAD d'un CSV Windows-1252, invisible a l'ecran
    motif = _refus_csv(CRLF.join(["code;libelle;alias", "ZZ-1;Agent de silo;", "ZZ-2;Agent" + tiret_conditionnel + "silo;", ""]))
    assert postes_api.CSV_CARACTERES_INTERDITS in motif
    assert "ligne 3" in motif and "U+00AD" in motif

    motif_lf = _refus_csv("code;libelle;alias" + chr(10) + "ZZ-1;Agent" + chr(0x200B) + "de silo;" + chr(10))
    assert "ligne 2" in motif_lf and "U+200B" in motif_lf


def test_import_csv_accepte_les_fins_de_ligne_windows():
    texte_crlf = CRLF.join(["code;libelle;alias", "ZZ-1;Agent de silo;Silo", "ZZ-2;Cariste;", ""])
    fichier = base64.b64encode(texte_crlf.encode("utf-8")).decode("ascii")
    texte, _ = postes_api.preparer_csv_import(fichier, None)
    lignes = postes.lire_csv(texte)
    assert [(l.numero, l.code, l.libelle, l.alias) for l in lignes] == [
        (2, "ZZ-1", "Agent de silo", ["Silo"]), (3, "ZZ-2", "Cariste", [])]


def test_import_csv_accepte_les_accents_decomposes_et_les_compare_aux_composes():
    compose = "Op" + chr(0xE9) + "rateur"
    decompose = "Ope" + ACCENT_AIGU_COMBINANT + "rateur"
    texte, _ = postes_api.preparer_csv_import(None, "code;libelle;alias" + chr(10) + ";" + decompose + ";" + chr(10))
    assert postes.lire_csv(texte)[0].libelle == decompose
    assert postes.cle(decompose) == postes.cle(compose)
    assert postes.proposer_code(decompose) == postes.proposer_code(compose) == "OPERATEUR"


def test_refus_csv_apres_u2028_et_u2029_garde_le_bon_numero_de_ligne():
    for separateur in (chr(0x2028), chr(0x2029)):
        csv_invalide = "\n".join([
            "code;libelle;alias",
            "ZZ-1;Agent" + separateur + "silo;",
            "ZZ-2;Cariste" + chr(0x200B) + ";",
        ])
        motif = _refus_csv(csv_invalide)
        assert "ligne 3" in motif and "U+200B" in motif

        csv_valide = "\n".join([
            "code;libelle;alias",
            "ZZ-1;Agent" + separateur + "silo;",
            "ZZ-2;Cariste;",
        ])
        lignes = postes.lire_csv(csv_valide)
        assert [(l.numero, l.code) for l in lignes] == [(2, "ZZ-1"), (3, "ZZ-2")]


def test_compte_createur_utilise_cree_par_account_id_sans_repli_cree_par():
    from types import SimpleNamespace
    from app import postes_demandes

    compte = SimpleNamespace(id=42, username="alice")

    class FausseSession:
        def get(self, model, pk):
            return compte if pk == 42 else None

        def exec(self, *args, **kwargs):
            raise AssertionError("Ne doit pas rechercher par username cree_par")

    ses = FausseSession()
    jeton_lie = SimpleNamespace(cree_par="alice", cree_par_account_id=42)
    jeton_compte_supprime = SimpleNamespace(cree_par="alice", cree_par_account_id=None)

    assert postes_demandes.compte_createur(ses, jeton_lie) is compte
    assert postes_demandes.compte_createur(ses, jeton_compte_supprime) is None

