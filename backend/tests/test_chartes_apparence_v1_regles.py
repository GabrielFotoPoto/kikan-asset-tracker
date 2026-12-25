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

"""Tests unitaires des regles de confirmation pour l'apparence, le modele PDF et les chartes (lot 1a, partie 3).

Sans base de donnees : verifie les droits par role, les 7 routes confirmables, le decoupage des espaces de cibles,
le contenu montre sur les cartes (sans base64 brut) et le calcul des empreintes.
"""
from app import charte, confirmation_regles as r


def test_nom_fichier_propre_windows_et_controles():
    assert charte.nom_fichier_propre(r"C:\Users\jdupont\Documents\charte.md") == "charte.md"
    assert charte.nom_fichier_propre("/tmp/perso/charte.pdf") == "charte.pdf"
    assert charte.nom_fichier_propre("C:\\Users\\jdupont\\") == ""
    assert charte.nom_fichier_propre("a\x00b\n/charte.docx") == "charte.docx"
    assert len(charte.nom_fichier_propre("a" * 250 + ".md")) == 200
    assert r.MAX_CHARTES_EN_ATTENTE == 3


def test_nettoyer_refs_stockees(monkeypatch):
    from types import SimpleNamespace
    from app import confirmations, filestore

    supprimes = []
    monkeypatch.setattr(confirmations, "delete_document", lambda ref: supprimes.append(ref))
    monkeypatch.setattr(filestore, "refs_charte_en_base", lambda _s, _r: set())
    fausse_session = SimpleNamespace(info={"refs_stockees_confirmation": ["local:chartes/1/charte.pdf", "local:chartes/1/origine.md"]})
    confirmations._nettoyer_refs_stockees(fausse_session)
    assert supprimes == ["local:chartes/1/charte.pdf", "local:chartes/1/origine.md"]
    assert "refs_stockees_confirmation" not in fausse_session.info


def test_droits_chartes_par_role():
    droits = "chartes_lecture,chartes_ecriture,parametrage_lecture,parametrage_ecriture,parametrage_suppression"
    assert r.droits_effectifs(droits, "informatique", "informatique") == {
        "chartes_lecture", "chartes_ecriture", "parametrage_lecture", "parametrage_ecriture", "parametrage_suppression"
    }
    assert r.droits_effectifs(droits, "rh", "rh") == {"chartes_lecture"}
    assert r.droits_effectifs(droits, "lecture", "rh,lecture") == frozenset()


def test_huit_routes_confirmables_et_droits_associes():
    attendus = {
        ("PUT", "/v1/parametres/icone"): ("icone_modification", "parametrage_ecriture"),
        ("PUT", "/v1/parametres/langue"): ("langue_modification", "parametrage_ecriture"),
        ("DELETE", "/v1/parametres/icone"): ("icone_suppression", "parametrage_suppression"),
        ("PUT", "/v1/parametres/pdf"): ("pdf_modele", "parametrage_ecriture"),
        ("POST", "/v1/parametres/pdf/logo"): ("pdf_logo_modification", "parametrage_ecriture"),
        ("DELETE", "/v1/parametres/pdf/logo"): ("pdf_logo_suppression", "parametrage_suppression"),
        ("POST", "/v1/chartes"): ("charte_depot", "chartes_ecriture"),
        ("POST", "/v1/chartes/{policy_id}/archiver"): ("charte_archivage", "chartes_ecriture"),
    }
    for cle, (genre, droit) in attendus.items():
        assert r.CONFIRMABLES[cle] == genre
        assert r.DROIT_ECRITURE[genre] == droit
        assert genre in r.GENRES_APPARENCE_CHARTES
        assert genre in r.GENRES_PARAMETRAGE


def test_operations_cibles_espaces_et_actions_audit():
    assert r.operation_de("icone_modification", "modifie") == "icone_modification.modifier"
    assert r.operation_de("icone_suppression", "supprime") == "icone_suppression.supprimer"
    assert r.operation_de("langue_modification", "modifie") == "langue_modification.modifier"
    assert r.operation_de("pdf_modele", "modifie") == "pdf_modele.modifier"
    assert r.operation_de("pdf_logo_modification", "modifie") == "pdf_logo_modification.modifier"
    assert r.operation_de("pdf_logo_suppression", "supprime") == "pdf_logo_suppression.supprimer"
    assert r.operation_de("charte_depot", "cree") == "charte_depot.deposer"
    assert r.operation_de("charte_archivage", "modifie") == "charte_archivage.archiver"

    assert r.cible_de("icone_modification", {}) == "parametres/icone"
    assert r.cible_de("icone_suppression", {}) == "parametres/icone"
    assert r.cible_de("langue_modification", {}) == "parametres/langue"
    assert r.cible_de("pdf_modele", {}) == "parametres/pdf"
    assert r.cible_de("pdf_logo_modification", {}) == "parametres/pdf/logo"
    assert r.cible_de("pdf_logo_suppression", {}) == "parametres/pdf/logo"
    assert r.cible_de("charte_depot", {"entite_code": None}) == "chartes/depot/global"
    assert r.cible_de("charte_depot", {"entite_code": "NORD"}) == "chartes/depot/nord"
    assert r.cible_de("charte_archivage", {"policy_id": 42}) == "chartes/42"

    # Modification et suppression d'une meme image se remplacent, mais ne touchent pas le modele PDF ni les chartes.
    assert r.meme_espace("icone_modification", "icone_suppression")
    assert r.meme_espace("pdf_logo_modification", "pdf_logo_suppression")
    assert not r.meme_espace("icone_modification", "pdf_logo_modification")
    assert not r.meme_espace("langue_modification", "icone_modification")
    assert [l["champ"] for l in r.recapitulatif("langue_modification.modifier", {"langue": "en"})] == ["langue"]
    assert not r.meme_espace("pdf_modele", "pdf_logo_modification")
    assert not r.meme_espace("charte_depot", "charte_archivage")

    for genre in r.GENRES_APPARENCE_CHARTES:
        assert r.action_clic(genre).startswith("api_")


def test_cartes_masquent_le_binaire_mais_l_empreinte_le_couvre():
    contenu_icone = {"largeur": 64, "hauteur": 64, "octets": 120, "sha256": "a" * 64, "image": "data:image/png;base64,AAAA"}
    lignes_icone = r.recapitulatif("icone_modification.modifier", contenu_icone)
    assert [l["champ"] for l in lignes_icone] == ["largeur", "hauteur", "octets", "sha256"]
    assert all(l["champ"] != "image" for l in lignes_icone)

    e1 = r.empreinte("icone_modification.modifier", "parametres/icone", contenu_icone, "1.15.0")
    e2 = r.empreinte("icone_modification.modifier", "parametres/icone", {**contenu_icone, "image": "data:image/png;base64,BBBB"},
                     "1.15.0")
    assert e1 != e2

    contenu_charte = {
        "titre": "Charte IT", "entite_code": None, "portee": "Globale (toutes les entites)", "version": "v1",
        "nom_fichier": "charte.md", "format_source": "md", "nb_pages": 1, "sha256": "b" * 64,
        "contenu_base64": "IyBDaGFydGU=",
    }
    lignes_charte = r.recapitulatif("charte_depot.deposer", contenu_charte)
    champs_charte = [l["champ"] for l in lignes_charte]
    assert champs_charte == ["titre", "portee", "version", "nom_fichier", "format_source", "nb_pages", "sha256"]
    assert "contenu_base64" not in champs_charte

    c1 = r.empreinte("charte_depot.deposer", "chartes/globale", contenu_charte, "1.15.0")
    c2 = r.empreinte("charte_depot.deposer", "chartes/globale", {**contenu_charte, "contenu_base64": "IyBBdXRyZQ=="}, "1.15.0")
    assert c1 != c2
