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

"""Socle i18n du serveur (#539, lot L3) : parite des dictionnaires, repli, parametres, pluriel, langue d'instance.
Sans base de donnees."""
import importlib
import pkgutil
from types import SimpleNamespace
from xml.sax.saxutils import escape

import pytest

from app import i18n, textes
from app.i18n import DICTIONNAIRES, tr, tr_instance, trn
from app.textes import en, fr


def domaines(langue):
    paquet = importlib.import_module(f"app.textes.{langue}")
    return sorted(m.name for m in pkgutil.iter_modules(paquet.__path__))


def parametres(texte):
    return sorted(i18n._PARAMETRE.findall(texte))


def test_une_phrase_se_rend_dans_les_deux_langues():
    assert tr("commun.bonjour", "fr", nom="Ada") == "Bonjour Ada,"
    assert tr("commun.bonjour", "en", nom="Ada") == "Hello Ada,"


def test_fr_et_en_ont_les_memes_domaines():
    assert domaines("fr") == domaines("en")
    assert set(domaines("fr")) >= {"commun", "mails_securite", "mails_exploitation", "pdf_remise", "pdf_revue", "pdf_chartes"}


@pytest.mark.parametrize("domaine", domaines("fr"))
def test_domaine_meme_cles_et_cles_prefixees(domaine):
    texte_fr = importlib.import_module(f"app.textes.fr.{domaine}").TEXTES
    texte_en = importlib.import_module(f"app.textes.en.{domaine}").TEXTES
    assert sorted(texte_en) == sorted(texte_fr)
    assert all(cle.startswith(domaine + ".") for cle in texte_fr), domaine


def test_assemblage_complet_sans_cle_ecrasee():
    for langue, paquet in (("fr", fr), ("en", en)):
        total = sum(len(importlib.import_module(f"app.textes.{langue}.{d}").TEXTES) for d in domaines(langue))
        assert len(paquet.TEXTES) == total, langue


def test_parite_des_cles_des_parametres_et_valeurs_non_vides():
    assert sorted(en.TEXTES) == sorted(fr.TEXTES)
    for cle, texte in fr.TEXTES.items():
        assert parametres(en.TEXTES[cle]) == parametres(texte), cle
    for langue, dico in DICTIONNAIRES.items():
        for cle, texte in dico.items():
            assert isinstance(texte, str) and texte.strip(), f"{langue}.{cle}"


def test_cle_absente_de_l_anglais_donne_le_francais(monkeypatch):
    monkeypatch.setitem(DICTIONNAIRES, "en", {})
    assert tr("commun.cordialement", "en") == "Cordialement,"


def test_valeur_anglaise_vide_traitee_comme_absente(monkeypatch):
    monkeypatch.setitem(DICTIONNAIRES, "en", {"commun.cordialement": ""})
    assert tr("commun.cordialement", "en") == "Cordialement,"


def test_cle_inconnue_renvoie_la_cle():
    assert tr("inconnue.cle", "en") == "inconnue.cle"
    assert tr("__class__", "fr") == "__class__"


@pytest.mark.parametrize("langue", ["de", "", None, "EN", "en-GB", "../etc", 3])
def test_langue_hors_liste_blanche_retombe_sur_le_francais(langue):
    assert tr("commun.cordialement", langue) == "Cordialement,"


def test_parametres_sans_format_python_ni_acces_aux_attributs(monkeypatch):
    monkeypatch.setitem(DICTIONNAIRES, "fr", {"t.a": "{0.__class__} {nom} {absent} {{x}}", "t.b": "{nom}{nom}"})
    assert tr("t.a", "fr", nom="Ada") == "{0.__class__} Ada {absent} {{x}}"
    assert tr("t.b", "fr", nom=1) == "11"


def test_echappement_applique_aux_valeurs_seulement(monkeypatch):
    monkeypatch.setitem(DICTIONNAIRES, "fr", {"t.p": "<b>{nom}</b>"})
    assert tr("t.p", "fr", echappement=escape, nom="A & <i>B</i>") == "<b>A &amp; &lt;i&gt;B&lt;/i&gt;</b>"
    assert tr("t.p", "fr", nom="A & B") == "<b>A & B</b>"


def test_pluriel_francais_0_et_1_au_singulier():
    assert [trn("commun.elements", n, "fr") for n in (0, 1, 2)] == ["0 \u00e9l\u00e9ment", "1 \u00e9l\u00e9ment", "2 \u00e9l\u00e9ments"]


def test_pluriel_anglais_seul_1_au_singulier():
    assert [trn("commun.elements", n, "en") for n in (0, 1, 2)] == ["0 items", "1 item", "2 items"]


class FauxSession:
    def __init__(self, valeur):
        self.valeur = valeur

    def get(self, modele, cle):
        return None if self.valeur is None else SimpleNamespace(value=self.valeur)


@pytest.mark.parametrize("valeur,attendu", [(None, "Cordialement,"), ("fr", "Cordialement,"), ("en", "Kind regards,"),
                                            ("de", "Cordialement,")])
def test_langue_de_l_instance_lue_en_base(valeur, attendu):
    assert tr_instance(FauxSession(valeur), "commun.cordialement") == attendu


def test_module_textes_importable():
    assert textes.__doc__
