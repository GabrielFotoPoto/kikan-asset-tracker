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

"""Tests unitaires du role lecture minimise, PR 2 (app/lecture_minimisee.py et ses usages purs) : regle de role en refus par
defaut, 404 indiscernable, statistiques par service avec seuil, textes du parcours de depart sans date ni nombre de jours,
colonnes des rapports et de la revue des acces. Les routes sont couvertes par tests/lecture_routes_check.py."""
from datetime import date

import pytest
from fastapi import HTTPException

from app.lecture_minimisee import (AUTRES_SERVICES, SEUIL_SERVICE, refuser_sans_detail, regrouper_petits_services,
                                   sans_champs, voit_service_et_dates)
from app.models import EmployeeStatus, Role, User
from app.routers.parcours import EtatDepart, _etapes_depart
from app.routers.reports import COLUMNS, COLUMNS_LECTURE, _csv
from app.routers.revues import COLONNES, COLONNES_LECTURE


@pytest.mark.parametrize("role", [Role.informatique, Role.rh, "informatique", "rh"])
def test_roles_detailles(role):
    assert voit_service_et_dates(role) is True


@pytest.mark.parametrize("role", [Role.lecture, "lecture", "demandeur", "", None, "RH"])
def test_refus_par_defaut(role):
    assert voit_service_et_dates(role) is False


def test_404_avec_le_message_de_la_route_pour_la_lecture():
    with pytest.raises(HTTPException) as exc:
        refuser_sans_detail("lecture", "Utilisateur introuvable")
    assert exc.value.status_code == 404 and exc.value.detail == "Utilisateur introuvable"
    refuser_sans_detail("rh", "Utilisateur introuvable")
    refuser_sans_detail("informatique", "Affectation introuvable")


def test_sans_champs_retire_les_cles_sans_toucher_l_original():
    d = {"a": 1, "service": "ZZ", "date_sortie": None}
    assert sans_champs(d, "service", "date_sortie") == {"a": 1}
    assert "service" in d


def _detenteurs_par_ligne(lignes, materiels, detenteurs):
    """Nombre de detenteurs de chaque ligne publiee (la ligne Autres reunit les services non nommes)."""
    nommes = {x["service"] for x in lignes} - {AUTRES_SERVICES}
    autres = set().union(*(detenteurs.get(s, set()) for s in materiels if s not in nommes))
    return {x["service"]: (len(autres) if x["service"] == AUTRES_SERVICES else len(detenteurs[x["service"]])) for x in lignes}


def test_seuil_des_services():
    materiels = {"ZZ Logistique": 22, "ZZ Compta": 14, "ZZ Paie": 2, "ZZ Achats": 1, "(non renseign\u00e9)": 3}
    detenteurs = {"ZZ Logistique": set(range(9)), "ZZ Compta": set(range(10, 15)), "ZZ Paie": {20, 21},
                  "ZZ Achats": {22, 23}, "(non renseign\u00e9)": {24}}
    assert regrouper_petits_services(materiels, detenteurs) == [
        {"service": "ZZ Logistique", "count": 22}, {"service": "ZZ Compta", "count": 14},
        {"service": AUTRES_SERVICES, "count": 6},
    ]


def test_seuil_exactement_cinq_detenteurs_garde_le_service():
    assert SEUIL_SERVICE == 5
    lignes = regrouper_petits_services({"ZZ A": 7, "ZZ B": 4, "ZZ C": 3},
                                       {"ZZ A": set(range(5)), "ZZ B": {10, 11, 12}, "ZZ C": {13, 14}})
    assert lignes == [{"service": "ZZ A", "count": 7}, {"service": AUTRES_SERVICES, "count": 7}]


def test_autres_avec_un_seul_petit_service_absorbe_le_plus_petit_service_garde():
    """Un regroupement de moins de 5 detenteurs (ici un seul petit service) n'est jamais publie : le plus petit service garde
    le rejoint, et la somme des lignes reste le total (rien a deduire par soustraction)."""
    materiels = {"ZZ Grand": 30, "ZZ Moyen": 6, "ZZ Seul": 2}
    detenteurs = {"ZZ Grand": set(range(12)), "ZZ Moyen": set(range(20, 25)), "ZZ Seul": {30}}
    lignes = regrouper_petits_services(materiels, detenteurs)
    assert lignes == [{"service": "ZZ Grand", "count": 30}, {"service": AUTRES_SERVICES, "count": 8}]
    assert sum(x["count"] for x in lignes) == sum(materiels.values())


def test_moins_de_cinq_detenteurs_en_tout_aucune_ligne():
    assert regrouper_petits_services({"ZZ A": 9, "ZZ B": 1}, {"ZZ A": {1, 2, 3}, "ZZ B": {4}}) == []
    assert regrouper_petits_services({"(non renseign\u00e9)": 4}, {}) == []


@pytest.mark.parametrize("graine", range(40))
def test_aucune_ligne_publiee_sous_le_seuil(graine):
    """Propriete, sur des repartitions tirees au hasard : chaque ligne publiee compte au moins 5 detenteurs, et la somme
    des lignes publiees est le total du materiel (ou rien n'est publie)."""
    import random
    hasard = random.Random(graine)
    materiels, detenteurs, prochain = {}, {}, 0
    for k in range(hasard.randint(1, 8)):
        n = hasard.randint(0, 9)
        detenteurs[f"ZZ S{k}"] = set(range(prochain, prochain + n))
        prochain += n
        materiels[f"ZZ S{k}"] = n + hasard.randint(0, 5) or 1
    lignes = regrouper_petits_services(materiels, detenteurs)
    assert all(n >= SEUIL_SERVICE for n in _detenteurs_par_ligne(lignes, materiels, detenteurs).values())
    assert sum(x["count"] for x in lignes) in (0, sum(materiels.values()))
    assert [x["service"] for x in lignes].count(AUTRES_SERVICES) <= 1


def test_seuil_sans_petit_service_pas_de_ligne_autres():
    assert regrouper_petits_services({"ZZ A": 7}, {"ZZ A": set(range(6))}) == [{"service": "ZZ A", "count": 7}]
    assert regrouper_petits_services({}, {}) == []


def test_seuil_tri_par_nombre_puis_nom():
    tous = {s: set(range(i * 10, i * 10 + 5)) for i, s in enumerate(("ZZ B", "ZZ A", "ZZ C"))}
    lignes = regrouper_petits_services({"ZZ B": 3, "ZZ A": 3, "ZZ C": 9}, tous)
    assert [x["service"] for x in lignes] == ["ZZ C", "ZZ A", "ZZ B"]


def _partant(sortie):
    return User(id=5, nom="ZZFictif", prenom="Alex", statut=EmployeeStatus.en_depart, date_sortie=sortie)


def _etat(today, nb_restants=2):
    return EtatDepart(statut_val=EmployeeStatus.en_depart.value, depart_declare=True, est_sorti=False, nb_restants=nb_restants,
                      a_eu_restitution=False, a_eu_non_restitue=False, nb_acces=1, today=today)


def test_parcours_rh_inchange_date_et_jours_de_retard():
    etapes = {e["cle"]: e for e in _etapes_depart(_partant(date(2026, 12, 15)), _etat(date(2026, 12, 18)), True)}
    assert etapes["depart"]["detail"] == "Sortie le 15/12/2026"
    assert etapes["restitution"]["retard_jours"] == 3
    assert "en retard de 3 jour(s)" in etapes["restitution"]["detail"]
    assert "en_retard" not in etapes["restitution"]


def test_parcours_lecture_sans_date_ni_nombre_de_jours():
    etapes = _etapes_depart(_partant(date(2026, 12, 15)), _etat(date(2026, 12, 18)), False)
    par_cle = {e["cle"]: e for e in etapes}
    assert par_cle["depart"]["detail"] == "D\u00e9part d\u00e9clar\u00e9"
    assert par_cle["restitution"]["en_retard"] is True
    assert "retard_jours" not in par_cle["restitution"]
    assert par_cle["restitution"]["detail"] == "2 mat\u00e9riel(s) restant(s) - en retard"
    texte = repr(etapes)
    for fuite in ("15/12/2026", "2026-12-15", "3 jour"):
        assert fuite not in texte, fuite


def test_parcours_lecture_sans_retard_ni_drapeau():
    par_cle = {e["cle"]: e for e in _etapes_depart(_partant(date(2026, 12, 15)), _etat(date(2026, 12, 1)), False)}
    assert "en_retard" not in par_cle["restitution"] and "retard_jours" not in par_cle["restitution"]
    assert par_cle["restitution"]["detail"] == "2 mat\u00e9riel(s) restant(s)"


def test_parcours_valeur_par_defaut_detaillee():
    """Sans argument, le parcours reste detaille : seul l'ecran le minimise selon le role."""
    par_cle = {e["cle"]: e for e in _etapes_depart(_partant(date(2026, 12, 15)), _etat(date(2026, 12, 18)))}
    assert par_cle["depart"]["detail"] == "Sortie le 15/12/2026"


def test_colonnes_rapport_lecture_sans_service():
    assert [k for k, _ in COLUMNS_LECTURE] == [k for k, _ in COLUMNS if k != "service"]
    ligne = {k: "ZZ" for k, _ in COLUMNS_LECTURE}
    entete = _csv([ligne], COLUMNS_LECTURE).decode("utf-8-sig").splitlines()[0]
    assert "Service" not in entete and "Entit\u00e9" in entete


def test_colonnes_revue_lecture_sans_service():
    assert [k for k, _ in COLONNES_LECTURE] == [k for k, _ in COLONNES if k != "service"]
    assert "date_maj" in [k for k, _ in COLONNES_LECTURE]


@pytest.mark.parametrize("colonnes, avec_service", [(COLUMNS, True), (COLUMNS_LECTURE, False)])
def test_pdf_rapport_colonnes_selon_le_role(monkeypatch, colonnes, avec_service):
    """Le tableau du PDF reprend exactement les colonnes passees : sans Service ni sa valeur pour le role lecture."""
    from app.routers import reports
    vu = {}
    vrai_tableau = reports.tableau_ajuste

    def espion(entetes, lignes, *args, **kwargs):
        vu["entetes"], vu["lignes"] = entetes, lignes
        return vrai_tableau(entetes, lignes, *args, **kwargs)

    monkeypatch.setattr(reports, "tableau_ajuste", espion)
    ligne = {k: "ZZ" for k, _ in COLUMNS} | {"service": "ZZ Tresorerie"}
    if not avec_service:
        ligne = sans_champs(ligne, "service")
    assert reports._pdf([ligne], "2026-11-30", None, colonnes)[:4] == b"%PDF"
    assert ("Service" in vu["entetes"]) is avec_service
    assert ("ZZ Tresorerie" in vu["lignes"][0]) is avec_service


@pytest.mark.parametrize("colonnes", [COLUMNS, COLUMNS_LECTURE])
def test_pdf_rapport_valeurs_historiques_tres_longues(colonnes):
    """Valeurs historiques hors bornes (304 caracteres, mot sans espace, balises) : le PDF se construit (pas de LayoutError)."""
    from app.routers import reports
    long_mot = "ZZ" + "W" * 302
    lignes = [{k: long_mot for k, _ in COLUMNS}, {k: "<b>ZZ & </i>" + "x " * 200 for k, _ in COLUMNS}]
    lignes = [{k: v for k, v in l.items() if k in dict(colonnes)} for l in lignes]
    assert reports._pdf(lignes * 30, "2026-11-30", None, colonnes)[:4] == b"%PDF"


def test_pdf_statistiques_valeurs_historiques_tres_longues():
    from app.routers import stats
    long_mot = "ZZ" + "W" * 302
    s = {"filtres": {"entite": None, "du": None, "au": None}, "actifs_total": 1,
         "taux_equipement": {"salaries_actifs": 1, "equipes": 1, "pourcentage": 100.0}, "age_moyen_annees": None,
         "besoins_a_traiter": 0, "actifs_par_statut": {"affecte": 1},
         "top_modeles": [{"type": long_mot, "marque": long_mot, "modele": long_mot, "count": 1}] * 10,
         "par_entite": [{"entite": long_mot, "count": 1}], "par_service": [{"service": long_mot, "count": 1}],
         "renouvellements": {"du": "2026-01-01", "au": "2026-12-31", "count": 1,
                             "items": [{"identifiant_interne": long_mot, "type": long_mot, "marque": "ZZ", "modele": "<i>",
                                        "echeance": "2026-06-01"}]}}
    assert stats._pdf(s, "2026-11-30", None)[:4] == b"%PDF"


def test_cellule_pdf_tronquee_au_dela_de_la_limite():
    from app.polices_pdf import CELLULE_MAX, _cellule
    from reportlab.lib.styles import ParagraphStyle
    p = _cellule("Z" * (CELLULE_MAX + 50), ParagraphStyle("t"))
    assert p.getPlainText().endswith("[...]") and len(p.getPlainText()) == CELLULE_MAX + 5
