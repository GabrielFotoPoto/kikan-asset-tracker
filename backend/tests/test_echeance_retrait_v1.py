# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Essais unitaires du retrait d'echeance de renouvellement par un assistant (/v1, issue #758 ligne 5)."""
from datetime import date

import pytest
from pydantic import ValidationError

from app import confirmation_regles as regles
from app import echeance_api, echeance_regles
from app.arrivees import Refus
from app.routers import api_v1
from app.scope import GLOBAL


def test_retrait_echeance_accepte_null_avec_motif():
    """Critere 1 : echeance null avec un motif valide est accepte par le schema d'entree."""
    entree = api_v1.ReportEcheanceIn(echeance=None, motif="Hors cycle de renouvellement")
    assert entree.echeance is None
    assert entree.motif == "Hors cycle de renouvellement"

    sortie = api_v1.RetraitEcheanceSimuleOut(
        simulation=True,
        resultat="modifie",
        id=12,
        id_externe="ZZ-TEST-099",
        echeance_precedente=date(2026, 12, 31),
        confirmation=api_v1.ConfirmationProposeeOut(
            id="zz-test-conf-1",
            statut="en_attente",
            operation="echeances.reporter",
            empreinte="0" * 64,
            expire_le="2026-12-28T01:35:00+00:00",
            recapitulatif=[],
        ),
    )
    assert sortie.simulation is True
    assert sortie.resultat == "modifie"
    assert sortie.echeance_precedente == date(2026, 12, 31)
    assert "echeance" not in sortie.model_dump()


def test_report_echeance_out_echeance_non_nullable():
    """Compatibilite 1.85.0 : ReportEcheanceOut.echeance reste non nullable (date)."""
    sortie = api_v1.ReportEcheanceOut(
        simulation=True,
        resultat="modifie",
        id=12,
        id_externe="ZZ-TEST-099",
        echeance_precedente=date(2026, 12, 31),
        echeance=date(2027, 12, 31),
    )
    assert sortie.echeance == date(2027, 12, 31)
    with pytest.raises(ValidationError):
        api_v1.ReportEcheanceOut(
            simulation=True,
            resultat="modifie",
            id=12,
            id_externe="ZZ-TEST-099",
            echeance_precedente=date(2026, 12, 31),
            echeance=None,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("motif", [None, "", "   "])
def test_retrait_echeance_refuse_motif_absent_ou_vide(motif):
    """Critere 2a : echeance null sans motif ou avec motif vide est refuse en validation."""
    with pytest.raises(ValidationError):
        api_v1.ReportEcheanceIn(echeance=None, motif=motif)


def test_retrait_echeance_refuse_champ_echeance_absent():
    """Critere 2b : champ echeance omis est refuse (un oubli ne doit jamais retirer une echeance)."""
    with pytest.raises(ValidationError):
        api_v1.ReportEcheanceIn(motif="Oubli de date")


def test_carte_retrait_echeance_affiche_ancienne_date_motif_et_mention():
    """Critere 1 (carte) : la carte affiche l'ancienne date, le motif et 'Plus de suivi de renouvellement'."""
    contenu = {
        "id_externe": "ZZ-TEST-099",
        "echeance_precedente": "2026-12-31",
        "echeance": None,
        "motif": "Hors cycle de renouvellement",
    }
    lignes = regles.recapitulatif("echeances.reporter", contenu, contexte={"materiel": "12 : portable"})
    valeurs = {l["champ"]: l["valeur"] for l in lignes}
    assert valeurs["materiel"] == "12 : portable"
    assert valeurs["echeance_precedente"] == "2026-12-31"
    assert valeurs["echeance"] == "Plus de suivi de renouvellement"
    assert valeurs["motif"] == "Hors cycle de renouvellement"


def test_carte_report_classique_garde_la_nouvelle_date():
    """Non-regression : un report vers une nouvelle date affiche toujours cette date."""
    contenu = {
        "id_externe": "ZZ-TEST-100",
        "echeance_precedente": "2026-12-31",
        "echeance": "2027-12-31",
        "motif": None,
    }
    lignes = regles.recapitulatif("echeances.reporter", contenu, contexte={"materiel": "13 : ecran"})
    valeurs = {l["champ"]: l["valeur"] for l in lignes}
    assert valeurs["echeance"] == "2027-12-31"


def test_retrait_echeance_jeton_outil_refuse_403():
    """Critere 4 : un jeton outil est refuse 403 avant toute recherche en base."""
    with pytest.raises(Refus) as exc:
        echeance_api.reporter(
            None,  # type: ignore[arg-type]
            "sys",
            GLOBAL,
            "ZZ-TEST-099",
            {"echeance": None, "motif": "Hors cycle"},
            profil=echeance_regles.PROFIL_OUTIL,
            acteur="api:outil",
        )
    assert exc.value.code == 403
    assert exc.value.message == echeance_regles.REPORT_HUMAIN


def test_retrait_echeance_reproposition_date_valide():
    """Critere 6 : apres retrait (ancienne=None), reproposer une date est permis."""
    assert echeance_regles.refus_report("stock", None, date(2028, 1, 15), date(2026, 12, 27), "informatique") is None
