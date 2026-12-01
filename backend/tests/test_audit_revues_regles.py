# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

"""Droits et minimisation des lectures /v1 du journal d'audit et des revues d'acces (lot 1f, partie 1)."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from app import audit_revues_regles as regles
from app.apitoken import DROITS
from app.confirmation_regles import CONFIRMABLES, LECTURES_PAR_POST, droits_effectifs


@pytest.mark.parametrize(("role", "attendus"), [
    ("informatique", regles.DROITS),
    ("rh", regles.DROITS_COMMUNS),
    ("lecture", regles.DROITS_COMMUNS),
    ("demandeur", frozenset()),
])
def test_droits_selon_le_role_delegant(role, attendus):
    assert droits_effectifs(regles.DROITS, role, role) == attendus


@pytest.mark.parametrize("droit", sorted(regles.DROITS_INFORMATIQUE))
def test_journal_retraits_et_periode_jamais_pour_rh_ni_lecture(droit):
    for role in ("rh", "lecture"):
        assert droits_effectifs({droit}, role, role) == frozenset()


def test_droits_declares_cote_jeton():
    assert regles.DROITS <= set(DROITS)


def test_recherche_des_lignes_est_une_lecture_et_pas_une_ecriture_confirmable():
    cle = ("POST", regles.RECHERCHE_LIGNES_V1)
    assert cle in LECTURES_PAR_POST and cle not in CONFIRMABLES


def test_entree_du_journal_sans_ip_ni_detail():
    ligne = SimpleNamespace(id=1, ts=datetime(2026, 1, 1), actor="api:outil", action="api_x", target=None, status=200,
                            ip="10.0.0.1", detail="pour fictif, delegation 3", confirme_par=None)
    sortie = regles.entree_journal(ligne)
    assert set(sortie) == set(regles.CHAMPS_JOURNAL)
    assert "ip" not in sortie and "detail" not in sortie


def test_revue_sans_comptes_operateurs():
    sortie = regles.revue({"id": 1, "titre": "T", "cree_par": "fictif", "cloture_par": "fictif2", "total": 3})
    assert sortie == {"id": 1, "titre": "T", "total": 3}


def test_ligne_de_revue_sans_texte_libre_ni_reviseur():
    ligne = SimpleNamespace(id=4, matricule="M1", application="ERP", anomalie=None, decision="maintenu",
                            decide_le=None, retrait=None, note="precision libre", commentaire="libre", decide_par="fictif")
    sortie = regles.ligne_revue(ligne, "Prenom Nom")
    assert list(sortie) == list(regles.CHAMPS_LIGNE)
    assert sortie["salarie"] == "Prenom Nom"
    assert not {"note", "commentaire", "decide_par"} & sortie.keys()


def test_acces_et_retrait_sans_texte_libre_ni_compte():
    assert regles.acces({"salarie": "A", "note": "libre", "attribue_par": "fictif", "service": "S"}) == {
        "salarie": "A", "service": "S"}
    assert regles.retrait({"id": 1, "commentaire": "libre"}) == {"id": 1}


def test_reglage_historique_sans_compte():
    vue = {"periodes": [1], "historique": [{"le": 1, "compte": "fictif", "ancienne": 6, "nouvelle": 3, "reference": None}]}
    sortie = regles.reglage(vue)
    assert sortie["historique"] == [{"le": 1, "ancienne": 6, "nouvelle": 3, "reference": None}]
    assert vue["historique"][0]["compte"] == "fictif"


# --- Lot 1f, partie 2 : rapport de revue et lectures RGPD ---

def test_rgpd_et_rapport_reserves_a_informatique():
    assert {"rgpd_lecture", "revues_rapport_lecture"} <= regles.DROITS_INFORMATIQUE
    for role in ("rh", "lecture"):
        assert droits_effectifs({"rgpd_lecture", "revues_rapport_lecture"}, role, role) == frozenset()
    assert droits_effectifs({"rgpd_lecture"}, "informatique", "informatique") == {"rgpd_lecture"}


def test_ligne_de_rapport_par_matricule_sans_nom_ni_commentaire():
    ligne = SimpleNamespace(matricule="M1", application="ERP", entite_id=2, anomalie=None, decision="maintenu",
                            decide_le=None, commentaire="libre", decide_par="fictif", user_id=9, note="libre")
    assert regles.ligne_rapport(ligne) == {"matricule": "M1", "application": "ERP", "entite_id": 2, "anomalie": None,
                                           "decision": "maintenu", "decide_le": None}


def test_apercu_de_purge_sans_aucune_liste():
    apercu = {c: 1 for c in regles.CHAMPS_APERCU_PURGE}
    apercu.update({"candidats": [{"nom": "Fictif", "matricule": "M1"}], "tickets_clos": [{"reference": "TKT"}],
                   "tickets_stats": [{"reference": "TKT"}]})
    sortie = regles.apercu_purge(apercu)
    assert set(sortie) == set(regles.CHAMPS_APERCU_PURGE)
    assert not any(isinstance(v, (list, dict)) for v in sortie.values())


def test_document_sans_reference_de_stockage():
    doc = {"id": 1, "statut": "quarantaine", "type_doc": "pdf_scelle", "moteur": "local", "echeance": "2026-01-01",
           "echu": True, "empreinte": "ab", "reference": "local:2026/2026_01_01_FICTIF_NOM_ABC_001.pdf"}
    sortie = regles.document(doc)
    assert "reference" not in sortie and set(sortie) == set(regles.CHAMPS_DOCUMENT)
