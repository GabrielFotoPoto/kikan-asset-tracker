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

"""Schemas publics des lectures /v1 du journal d'audit et des revues d'acces (lot 1f, partie 1)."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from .models import HorodatageUTC

Etat = Literal["a_jour", "bientot_due", "en_retard", "aucune", "en_cours"]


class EntreeJournalOut(BaseModel):
    id: int
    ts: HorodatageUTC
    actor: str = Field(description="Acteur de l'entree ; tout pseudonyme dem-<id> de compte demandeur est masque en 'demandeur'")
    action: str
    target: str | None = Field(description="Cible technique ; tout pseudonyme dem-<id> de compte demandeur est masque en 'demandeur'")
    status: int | None
    confirme_par: str | None
    chaine_seq: int | None = Field(description="Rang de l'entree dans la chaine ; absent (null) avant l'activation de la chaine")
    chaine_empreinte: str | None = Field(description="Empreinte HMAC-SHA-256 de l'entree dans la chaine (non reversible)")


class JournalOut(BaseModel):
    total: int = Field(description="Nombre d'entrees correspondant a la requete (avec apres_seq : entrees restantes apres ce rang)")
    entrees: list[EntreeJournalOut]
    dernier_seq: int | None = Field(None, description="Avec apres_seq : rang de la derniere entree rendue, a redonner dans "
                                                     "apres_seq pour continuer ; null sans apres_seq ou si la page est vide")
    a_suite: bool | None = Field(None, description="Avec apres_seq : vrai s'il reste des entrees apres cette page ; "
                                                   "null sans apres_seq")


class EtatSiemOut(BaseModel):
    actif: bool
    protocole: Literal["udp", "tcp", "tls"] | None = None
    envoyes: int
    abandonnes: int
    echecs: int
    dernier_envoi_reussi: str | None = Field(None, description="Horodatage UTC (ISO 8601) du dernier envoi reussi")
    curseur: int | None = Field(None, description="Dernier rang chaine_seq acquitte par l'export SIEM")
    retard: int | None = Field(None, description="Nombre d'entrees de chaine non encore exportees (tete - curseur)")
    categorie_erreur: str | None = Field(None, description="Categorie non sensible de la derniere erreur d'export")
    alerte_retard: bool = Field(False, description="Vrai si l'export actif est en retard sans envoi reussi depuis le seuil")
    seuil_retard_sec: int = Field(900, description="Seuil d'alerte de retard en secondes")


class AttenteAuditOut(BaseModel):
    en_attente: int = Field(description="Entrees pas encore versees au journal (journal occupe ou en echec)")
    plus_ancienne: str | None = Field(None, description="Horodatage UTC (ISO 8601) de la plus ancienne entree en attente")
    perdues: int = Field(description="Entrees perdues depuis le demarrage de cette instance (base indisponible)")
    derniere_perte: str | None = Field(None, description="Horodatage UTC (ISO 8601) de la derniere perte")
    alterees: int = Field(description="Entrees en attente modifiees en base, non versees")


class IntegriteAuditOut(BaseModel):
    statut: Literal["ok", "rupture", "non_chaine"]
    total: int
    chainees: int
    non_chainees_avant: int
    premier_id_chaine: int | None = None
    dernier_id_chaine: int | None = None
    dernier_seq: int | None = None
    ancres_purge: int
    premiere_rupture_id: int | None = None
    motif_rupture: str | None = None
    reprises: int = Field(0, description="Nombre de reprises declarees apres une rupture ; au-dela de 0, le statut reste rupture")
    derniere_reprise_id: int | None = None
    siem: EtatSiemOut
    attente: AttenteAuditOut


class CompteursRevueOut(BaseModel):
    total: int
    a_traiter: int
    maintenu: int
    a_retirer: int
    anomalies: int


class RevueResumeOut(CompteursRevueOut):
    id: int
    titre: str
    statut: Literal["en_cours", "cloturee"]
    cree_le: HorodatageUTC
    echeance: date | None
    cloture_le: HorodatageUTC | None
    rapport: bool
    complete: bool
    perimetre_libelle: str


class PerimetreRevueOut(BaseModel):
    entites: list[int] = []
    applications: list[int] = []
    sans_entite: bool = False   # revue de retrait direct ne touchant que des salaries sans entite (entites vide ne veut pas dire "toutes")


class RevueDetailOut(CompteursRevueOut):
    id: int
    titre: str
    statut: Literal["en_cours", "cloturee"]
    cree_le: HorodatageUTC
    echeance: date | None
    cloture_le: HorodatageUTC | None
    perimetre: PerimetreRevueOut | None
    rapport: bool
    empreinte: str | None


class LigneRevueOut(BaseModel):
    id: int
    matricule: str | None
    salarie: str | None
    application: str
    anomalie: str | None
    decision: Literal["a_traiter", "maintenu", "a_retirer"]
    decide_le: HorodatageUTC | None
    retrait: Literal["a_faire", "fait"] | None


class LignesRevueOut(BaseModel):
    total: int
    lignes: list[LigneRevueOut]


class AccesRevueOut(BaseModel):
    matricule: str
    salarie: str
    entite: str
    service: str | None = None
    statut_salarie: str
    application: str
    acces: Literal["oui", "non"]
    date_maj: str
    anomalie: str


class RapportAccesOut(BaseModel):
    date: date
    count: int
    rows: list[AccesRevueOut]


class AnomalieOut(BaseModel):
    user_id: int
    matricule: str | None
    salarie: str
    entite: str | None
    application: str
    anomalie: str
    acces_id: int


class AnomaliesOut(BaseModel):
    count: int
    anomalies: list[AnomalieOut]


class RetraitOut(BaseModel):
    id: int
    revue_id: int
    revue: str
    cloture_le: HorodatageUTC | None
    matricule: str | None
    salarie: str | None
    application: str


class RevueRefOut(BaseModel):
    id: int
    titre: str
    cloture_le: HorodatageUTC | None


class EtatOut(BaseModel):
    etat: Etat
    jours_restants: int | None


class EcheanceApplicationOut(EtatOut):
    application_id: int
    nom: str
    periode_mois: int
    acces_actifs: bool
    derniere_revue: RevueRefOut | None
    echeance: date | None


class RevueEnCoursOut(BaseModel):
    id: int
    titre: str
    echeance: date | None
    complete: bool
    echeance_si_cloturee_aujourdhui: date | None


class SituationPeriodiqueOut(EtatOut):
    periode_mois: int
    periode_defaut: int
    preavis_jours: int
    derniere_complete: RevueRefOut | None
    echeance: date | None
    revue_en_cours: RevueEnCoursOut | None
    date_limite_proposee: date
    applications: list[EcheanceApplicationOut]


class ApercuPeriodeOut(EtatOut):
    echeance: date | None


class HistoriquePeriodeOut(BaseModel):
    le: HorodatageUTC
    ancienne: int | None
    nouvelle: int | None
    reference: str | None


class ReglageRevueOut(BaseModel):
    periodes: list[int]
    reference_max: int
    preavis_jours: int
    preavis_applique_jours: int
    retrait_delai_jours: int
    delai_date_limite_jours: int
    allongement_signale_jours: int
    rapport_alerte_heures: int
    situation: SituationPeriodiqueOut
    apercu: dict[str, ApercuPeriodeOut]
    historique: list[HistoriquePeriodeOut]


class ApercuPeriodeApplicationOut(ApercuPeriodeOut):
    periode_mois: int


class ReglageApplicationOut(BaseModel):
    application_id: int
    nom: str
    periode_mois: int | None
    periode_globale: int
    periodes: list[int]
    reference_max: int
    derniere_revue: RevueRefOut | None
    apercu: dict[str, ApercuPeriodeApplicationOut]


# --- Lot 1f, partie 2 : rapport de revue et lectures RGPD ---

class LigneRapportOut(BaseModel):
    matricule: str | None
    application: str
    entite_id: int | None
    anomalie: str | None
    decision: Literal["a_traiter", "maintenu", "a_retirer"]
    decide_le: HorodatageUTC | None


class RapportRevueOut(BaseModel):
    id: int
    titre: str
    cloture_le: HorodatageUTC | None
    empreinte: str
    integrite: Literal["verifiee"]
    total: int
    lignes: list[LigneRapportOut]


class ConservationOut(BaseModel):
    mois: int
    delai_grace_jours: int
    retention_tickets_clos_mois: int
    retention_violations_mois: int
    retention_stats_tickets_mois: int
    retention_audit_mois: int
    retention_reprise_audit_mois: int
    retention_reprise_audit_appliquee_mois: int = Field(
        description="Duree appliquee a la trace d'une reprise : la plus longue de sa duree reglee et de celle du journal ; "
                    "0 : illimitee, comme le journal")
    retention_vm_disparues_mois: int
    retention_demandes_poste_mois: int
    purge_audit_heure: int


class EtatRgpdOut(ConservationOut):
    candidats: int
    a_deplacer: int
    quarantaine: int
    quarantaine_echus: int
    ged: int
    ged_echus: int
    tickets_clos: int
    tickets_stats: int
    audit: int


class DerniereExecutionPurgeAuditOut(BaseModel):
    date: str
    mode: Literal["manuelle", "planifiee"]
    lignes_purgees: int
    issue: Literal["ok", "limitee", "suspendue", "refusee", "illimitee"]
    motif: str | None


class EtatPurgeAuditOut(BaseModel):
    planification_active: bool
    retention_audit_mois: int
    purge_audit_heure: int
    derniere_execution: DerniereExecutionPurgeAuditOut | None
    prochaine_execution: str | None


class ApercuPurgeOut(BaseModel):
    retention_mois: int
    delai_grace_jours: int
    retention_tickets_clos_mois: int
    retention_stats_tickets_mois: int
    retention_audit_mois: int
    audit_count: int
    audit_date_limite: date | None
    count: int
    tickets_clos_count: int
    tickets_stats_count: int


class DocumentPurgeOut(BaseModel):
    id: int
    statut: Literal["a_deplacer", "quarantaine", "ged_a_supprimer"]
    type_doc: str
    moteur: str
    echeance: date
    echu: bool
    empreinte: str | None


class DocumentsPurgeOut(BaseModel):
    aujourdhui: date
    total: int
    documents: list[DocumentPurgeOut]
