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

"""Schémas publics des lectures complémentaires de Kikan."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .models import AssetStatus, EmployeeStatus, HorodatageUTC


class MaterielRechercheOut(BaseModel):
    id: int
    type: str | None
    marque: str | None
    modele: str | None
    numero_serie: str | None
    identifiant_interne: str | None
    statut: AssetStatus


class FicheMaterielOut(MaterielRechercheOut):
    entite_id: int | None
    date_achat: date | None = None
    fin_garantie: date | None = None
    echeance_renouvellement: date | None = None


class RetourStockOut(BaseModel):
    asset_id: int
    retour_le: HorodatageUTC | None = None


class RenouvellementOut(MaterielRechercheOut):
    entite: str | None
    echeance: date
    jours: int
    situation: Literal["en_retard", "ce_mois", "a_venir"]


class FiltreEntiteOut(BaseModel):
    entite_id: int | None


class RenouvellementsOut(BaseModel):
    date: date
    horizon_mois: int
    filtres: FiltreEntiteOut
    totaux: dict[str, int]
    items: list[RenouvellementOut]


class CompteursTicketsOut(BaseModel):
    nouveaux: int
    en_cours: int
    en_attente: int
    resolus: int
    ouverts: int
    securite_a_qualifier: int
    securite_campagnes: int = Field(description="Parmi securite_a_qualifier, tickets qui regroupent plusieurs mails d'une campagne")
    securite_campagnes_mails: int = Field(description="Total des mails regroupes dans ces tickets (nb_mails)")
    hors_delai: int


class EntiteOut(FiltreEntiteOut):
    entite: str | None


class PeriodeOut(BaseModel):
    du: date
    au: date


class FiltresStatsOut(EntiteOut):
    du: date | None
    au: date | None


class TotalOut(BaseModel):
    count: int


class TotalPeriodeOut(TotalOut, PeriodeOut):
    pass


class EntiteTotalOut(TotalOut):
    entite: str


class ServiceTotalOut(TotalOut):
    service: str


class ModeleTotalOut(TotalOut):
    type: str
    marque: str
    modele: str


class TauxEquipementOut(BaseModel):
    salaries_actifs: int
    equipes: int
    pourcentage: int


class TotauxMouvementsOut(BaseModel):
    remis: int
    restitues: int
    achetes: int


class MouvementsMoisOut(TotauxMouvementsOut):
    mois: str


class MouvementsOut(TotauxMouvementsOut):
    par_mois: list[MouvementsMoisOut]


class StatistiquesParcOut(BaseModel):
    filtres: FiltresStatsOut
    besoins_a_traiter: int | None
    actifs_total: int
    actifs_par_statut: dict[str, int]
    top_modeles: list[ModeleTotalOut]
    par_entite: list[EntiteTotalOut]
    par_service: list[ServiceTotalOut] | None = None
    renouvellements_12m: TotalOut
    renouvellements: TotalPeriodeOut
    age_moyen_annees: float | None
    taux_equipement: TauxEquipementOut
    mouvements: MouvementsOut | None = None


class FiltresStatsTicketsOut(FiltresStatsOut):
    nature: str | None
    criticite: str | None


class StockTicketsOut(BaseModel):
    total: int
    par_criticite: dict[str, int]
    par_anciennete: dict[str, int]


class EvolutionTicketsOut(BaseModel):
    mois: str
    crees: int
    resolus: int


class CanalTotalOut(TotalOut):
    canal: str


class ActiviteTicketsOut(BaseModel):
    crees: int
    resolus: int
    fermes: int
    annules: int
    stock_ouvert: StockTicketsOut
    evolution_mensuelle: list[EvolutionTicketsOut]
    par_canal: list[CanalTotalOut]


class DelaisTicketsOut(BaseModel):
    mediane: float | None
    moyenne: float | None
    echantillon: int


class ReouverturesTicketsOut(BaseModel):
    tickets_reouverts: int
    tickets_resolus: int
    taux_pourcent: float


class ReactiviteTicketsOut(BaseModel):
    mtta_heures: DelaisTicketsOut
    mttr_heures: DelaisTicketsOut
    reouvertures: ReouverturesTicketsOut


class NatureTotalOut(TotalOut):
    code: str
    libelle: str


class ModeleFiabiliteOut(BaseModel):
    type: str
    marque: str
    modele: str
    incidents: int
    parc: int
    taux_pourcent: float | None


class FiabiliteParcOut(BaseModel):
    par_nature: list[NatureTotalOut]
    top_materiels: list[ModeleFiabiliteOut]


class SousCategorieTotalOut(TotalOut):
    sous_categorie: str


class SecuriteTicketsOut(BaseModel):
    signales_total: int
    par_origine: dict[str, int]
    escalades_incident: int
    classes_sans_suite: int
    taux_sans_suite_pourcent: float
    retrogradations: int
    par_sous_categorie: list[SousCategorieTotalOut]
    qualification_moyenne_heures: float | None
    violations_potentielles: int


class StatistiquesTicketsOut(BaseModel):
    filtres: FiltresStatsTicketsOut
    activite: ActiviteTicketsOut
    reactivite: ReactiviteTicketsOut
    fiabilite_parc: FiabiliteParcOut
    securite: SecuriteTicketsOut


class BudgetOut(BaseModel):
    nombre: int
    montant: float
    sans_estimation: int


class BudgetMoisOut(BudgetOut):
    mois: str


class BudgetAnneeOut(BudgetOut):
    annee: int


class BudgetTypeOut(BudgetOut):
    type: str


class BudgetEntiteOut(BudgetOut):
    entite: str


class PrevisionsOut(BaseModel):
    filtres: EntiteOut
    periode: PeriodeOut
    devise: Literal["EUR"]
    total: BudgetOut
    en_retard: BudgetOut
    par_mois: list[BudgetMoisOut]
    par_annee: list[BudgetAnneeOut]
    par_type: list[BudgetTypeOut]
    par_entite: list[BudgetEntiteOut]


class DetentionOut(BaseModel):
    entite: str
    nom: str
    prenom: str
    type: str
    marque: str
    modele: str
    numero_serie: str
    identifiant_interne: str


class DetentionsOut(BaseModel):
    count: int
    rows: list[DetentionOut]


class RechercheV1In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    q: str = Field(min_length=2, max_length=80)
    limit: int = Field(default=5, ge=1, le=10)


class SalarieRechercheOut(BaseModel):
    id: int
    nom: str
    prenom: str
    statut: EmployeeStatus


class TicketRechercheOut(BaseModel):
    id: int
    reference: str
    titre: str | None
    statut: str
    criticite: str
    niveau_securite: str


class RechercheV1Out(BaseModel):
    materiel: list[MaterielRechercheOut]
    utilisateurs: list[SalarieRechercheOut]
    total_materiel: int
    total_utilisateurs: int
    tickets: list[TicketRechercheOut] | None = None
    total_tickets: int | None = None
