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

"""Retention RGPD : duree et delai de grace parametrables, previsualisation, purge, quarantaine des PDF et liste pour la GED.

Reserve au role informatique. Le deroulement est decrit dans app/purge.py.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlmodel import Session, func, select

from .. import appsettings, postes_demandes, purge, revue_acces, tickets as tickets_svc, vm_service
from ..audit import audit_scelle
from ..auth import require_roles, require_roles_or_404
from ..db import get_session
from ..docname import heure_locale, jour_local
from ..models import Account, PurgeDocument

router = APIRouter(
    prefix="/rgpd", tags=["rgpd"],
    dependencies=[Depends(require_roles("informatique"))],
)
router_etat = APIRouter(prefix="/rgpd", tags=["rgpd"])


CLES_RGPD = tuple(sorted((
    purge.RETENTION_KEY,
    purge.GRACE_KEY,
    tickets_svc.RETENTION_TICKETS_CLOS_KEY,
    tickets_svc.RETENTION_VIOLATIONS_KEY,
    tickets_svc.RETENTION_STATS_TICKETS_KEY,
    purge.AUDIT_RETENTION_KEY,
    purge.REPRISE_RETENTION_KEY,
    purge.PLANIFICATION_KEY,
    purge.HEURE_PURGE_KEY,
    vm_service.RETENTION_KEY,
    postes_demandes.RETENTION_KEY,
)))


class RetentionSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mois: int | None = Field(default=None, ge=0, le=purge.RETENTION_MAX)
    delai_grace_jours: int | None = Field(default=None, ge=0, le=purge.GRACE_MAX)
    retention_tickets_clos_mois: int | None = Field(default=None, ge=0, le=tickets_svc.RETENTION_TICKETS_CLOS_MAX)
    retention_violations_mois: int | None = Field(
        default=None, ge=tickets_svc.RETENTION_VIOLATIONS_MIN, le=tickets_svc.RETENTION_VIOLATIONS_MAX,
    )
    retention_stats_tickets_mois: int | None = Field(
        default=None, ge=tickets_svc.RETENTION_STATS_TICKETS_MIN, le=tickets_svc.RETENTION_STATS_TICKETS_MAX,
    )
    retention_audit_mois: int | None = None
    retention_audit_mois_actuelle: int | None = None
    retention_reprise_audit_mois: int | None = Field(default=None, ge=purge.REPRISE_RETENTION_MIN, le=purge.REPRISE_RETENTION_MAX)
    retention_reprise_audit_mois_actuelle: int | None = Field(default=None, ge=purge.REPRISE_RETENTION_MIN, le=purge.REPRISE_RETENTION_MAX)
    purge_audit_planifiee: bool | None = None
    purge_audit_heure: int | None = Field(default=None, ge=purge.HEURE_PURGE_MIN, le=purge.HEURE_PURGE_MAX)
    retention_vm_disparues_mois: int | None = Field(default=None, ge=1, le=vm_service.RETENTION_MAX)
    retention_vm_disparues_mois_actuelle: int | None = Field(default=None, ge=1, le=vm_service.RETENTION_MAX)
    retention_demandes_poste_mois: int | None = Field(
        default=None, ge=postes_demandes.RETENTION_MIN_MOIS, le=postes_demandes.RETENTION_MAX_MOIS,
    )
    retention_demandes_poste_mois_actuelle: int | None = Field(
        default=None, ge=postes_demandes.RETENTION_MIN_MOIS, le=postes_demandes.RETENTION_MAX_MOIS,
    )

    @field_validator(
        "mois", "delai_grace_jours", "retention_tickets_clos_mois", "retention_violations_mois",
        "retention_stats_tickets_mois", "retention_audit_mois", "retention_audit_mois_actuelle",
        "retention_reprise_audit_mois", "retention_reprise_audit_mois_actuelle",
        "purge_audit_heure", "retention_vm_disparues_mois", "retention_vm_disparues_mois_actuelle",
        "retention_demandes_poste_mois", "retention_demandes_poste_mois_actuelle",
        mode="before",
    )
    @classmethod
    def _valider_entier_strict(cls, v):
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("entier attendu")
        return v

    @field_validator("retention_audit_mois", "retention_audit_mois_actuelle")
    @classmethod
    def _valider_audit_mois(cls, v: int | None) -> int | None:
        if v is None:
            return None
        if v == 0 or (purge.AUDIT_RETENTION_MIN <= v <= purge.AUDIT_RETENTION_MAX):
            return v
        raise ValueError(
            f"retention_audit_mois doit être 0 (illimitée) ou entre {purge.AUDIT_RETENTION_MIN} et {purge.AUDIT_RETENTION_MAX} mois"
        )


class PurgeRequest(BaseModel):
    ids: list[int] | None = None  # None : tous les salaries eligibles ; liste : seulement ceux de la previsualisation


class IdsRequest(BaseModel):
    ids: list[int] | None = None


def reglages(session: Session) -> dict:
    """Durees de conservation : ecran RGPD et /v1."""
    return {
        "mois": purge.retention_mois(session),
        "delai_grace_jours": purge.delai_grace(session),
        "retention_tickets_clos_mois": tickets_svc.retention_tickets_clos_mois(session),
        "retention_violations_mois": tickets_svc.retention_violations_mois(session),
        "retention_stats_tickets_mois": tickets_svc.retention_stats_tickets_mois(session),
        "retention_audit_mois": purge.retention_audit_mois(session),
        "retention_reprise_audit_mois": purge.retention_reprise_audit_mois(session),
        "retention_reprise_audit_appliquee_mois": purge.retention_reprise_appliquee_mois(session),
        "purge_audit_planifiee": purge.planification_active(session),
        "purge_audit_heure": purge.heure_purge_audit(session),
        "retention_vm_disparues_mois": vm_service.retention_mois(session),
        "retention_demandes_poste_mois": postes_demandes.retention_mois(session),
    }


@router.get("/retention")
def get_retention(
    apercu_demandes_poste_mois: int | None = Query(
        default=None, ge=postes_demandes.RETENTION_MIN_MOIS, le=postes_demandes.RETENTION_MAX_MOIS,
    ),
    session: Session = Depends(get_session),
):
    vue = reglages(session)
    if apercu_demandes_poste_mois is not None:
        detail = postes_demandes.compter_a_purger_detail(session, apercu_demandes_poste_mois)
        vue["demandes_poste_a_purger"] = detail["total"]
        vue["demandes_poste_en_attente_a_purger"] = detail["en_attente"]
    return vue


def appliquer_retention(session: Session, data: RetentionSetting) -> tuple[dict, dict]:
    """Controle et enregistre les durees de conservation (sans commit ni trace) : ecran et /v1. Retourne avant et apres."""
    appsettings.verrouiller(session, CLES_RGPD)
    before = reglages(session)
    if (
        data.retention_vm_disparues_mois is not None
        and data.retention_vm_disparues_mois < before["retention_vm_disparues_mois"]
        and data.retention_vm_disparues_mois_actuelle != before["retention_vm_disparues_mois"]
    ):
        raise HTTPException(409, appsettings.BAISSE_CONSERVATION_CONFIRMATION)
    if (
        data.retention_demandes_poste_mois is not None
        and data.retention_demandes_poste_mois < before["retention_demandes_poste_mois"]
        and data.retention_demandes_poste_mois_actuelle != before["retention_demandes_poste_mois"]
    ):
        raise HTTPException(409, appsettings.BAISSE_CONSERVATION_CONFIRMATION)
    planifiee_avant = bool(before["purge_audit_planifiee"])
    planifiee_apres = (
        bool(data.purge_audit_planifiee)
        if data.purge_audit_planifiee is not None
        else planifiee_avant
    )
    audit_avant = before["retention_audit_mois"]
    audit_apres = (
        data.retention_audit_mois
        if data.retention_audit_mois is not None
        else audit_avant
    )
    reprise_avant = before["retention_reprise_audit_mois"]
    reprise_apres = (
        data.retention_reprise_audit_mois
        if data.retention_reprise_audit_mois is not None
        else reprise_avant
    )
    journal_eff_avant, reprise_eff_avant = purge.durees_purge_audit_appliquees(
        planifiee_avant, audit_avant, reprise_avant,
    )
    journal_eff_apres, reprise_eff_apres = purge.durees_purge_audit_appliquees(
        planifiee_apres, audit_apres, reprise_apres,
    )
    baisse_journal = purge.est_baisse_duree_appliquee(journal_eff_avant, journal_eff_apres)
    baisse_reprise = purge.est_baisse_duree_appliquee(reprise_eff_avant, reprise_eff_apres)
    if baisse_journal and data.retention_audit_mois_actuelle != audit_avant:
        raise HTTPException(409, appsettings.BAISSE_CONSERVATION_CONFIRMATION)
    if baisse_reprise and (
        data.retention_audit_mois_actuelle != audit_avant
        or data.retention_reprise_audit_mois_actuelle != reprise_avant
    ):
        raise HTTPException(409, appsettings.BAISSE_CONSERVATION_CONFIRMATION)
    eff_clos = data.retention_tickets_clos_mois if data.retention_tickets_clos_mois is not None else before["retention_tickets_clos_mois"]
    eff_stats = data.retention_stats_tickets_mois if data.retention_stats_tickets_mois is not None else before["retention_stats_tickets_mois"]
    if eff_stats < eff_clos:
        raise HTTPException(
            422,
            "La durée de conservation des statistiques de tickets ne peut pas être inférieure à celle des tickets clos",
        )
    if data.mois is not None:
        appsettings.put(session, purge.RETENTION_KEY, str(data.mois))
    if data.delai_grace_jours is not None:
        appsettings.put(session, purge.GRACE_KEY, str(data.delai_grace_jours))
    if data.retention_tickets_clos_mois is not None:
        appsettings.put(session, tickets_svc.RETENTION_TICKETS_CLOS_KEY, str(data.retention_tickets_clos_mois))
    if data.retention_violations_mois is not None:
        appsettings.put(session, tickets_svc.RETENTION_VIOLATIONS_KEY, str(data.retention_violations_mois))
    if data.retention_stats_tickets_mois is not None:
        appsettings.put(session, tickets_svc.RETENTION_STATS_TICKETS_KEY, str(data.retention_stats_tickets_mois))
    if data.retention_audit_mois is not None:
        appsettings.put(session, purge.AUDIT_RETENTION_KEY, str(data.retention_audit_mois))
    if data.retention_reprise_audit_mois is not None:
        appsettings.put(session, purge.REPRISE_RETENTION_KEY, str(data.retention_reprise_audit_mois))
    if data.retention_vm_disparues_mois is not None:
        appsettings.put(session, vm_service.RETENTION_KEY, str(data.retention_vm_disparues_mois))
    if data.retention_demandes_poste_mois is not None:
        appsettings.put(session, postes_demandes.RETENTION_KEY, str(data.retention_demandes_poste_mois))
    if data.purge_audit_planifiee is not None:
        purge.regler_planification(session, bool(data.purge_audit_planifiee))
    if data.purge_audit_heure is not None:
        appsettings.put(session, purge.HEURE_PURGE_KEY, str(data.purge_audit_heure))
    session.flush()
    return before, reglages(session)


def detail_retention(before: dict, after: dict) -> str:
    """Trace d'un changement de durees : valeurs avant et apres, sans autre donnee."""
    detail = (
        f"conservation {before['mois']} -> {after['mois']} mois, "
        f"grace {before['delai_grace_jours']} -> {after['delai_grace_jours']} jours, "
        f"tickets clos {before['retention_tickets_clos_mois']} -> {after['retention_tickets_clos_mois']} mois, "
        f"violations {before['retention_violations_mois']} -> {after['retention_violations_mois']} mois, "
        f"stats tickets {before['retention_stats_tickets_mois']} -> {after['retention_stats_tickets_mois']} mois, "
        f"audit {before['retention_audit_mois']} -> {after['retention_audit_mois']} mois, "
        f"VM disparues {before['retention_vm_disparues_mois']} -> {after['retention_vm_disparues_mois']} mois"
    )
    if before.get("retention_demandes_poste_mois") != after.get("retention_demandes_poste_mois"):
        detail += (
            f", demandes poste {before.get('retention_demandes_poste_mois')} -> "
            f"{after.get('retention_demandes_poste_mois')} mois"
        )
    if before.get("retention_reprise_audit_mois") != after.get("retention_reprise_audit_mois"):
        detail += f", trace de reprise {before.get('retention_reprise_audit_mois')} -> {after.get('retention_reprise_audit_mois')} mois"
    if before.get("purge_audit_planifiee") != after.get("purge_audit_planifiee"):
        detail += f", purge audit planifiee {before.get('purge_audit_planifiee')} -> {after.get('purge_audit_planifiee')}"
    if before.get("purge_audit_heure") != after.get("purge_audit_heure"):
        detail += f", heure purge audit {before.get('purge_audit_heure')} -> {after.get('purge_audit_heure')} h"
    return detail


@router.put("/retention")
def set_retention(data: RetentionSetting, session: Session = Depends(get_session),
                  admin: Account = Depends(require_roles("informatique"))):
    before, after = appliquer_retention(session, data)
    if after != before:
        try:
            audit_scelle(session, admin.username, "rgpd_retention", target="parametres/retention",
                         detail=detail_retention(before, after))
        except Exception:
            session.rollback()
            raise
    session.commit()
    return after


def etat_purge(session: Session) -> dict:
    """Reglages et compteurs de la purge : ecran RGPD et /v1."""
    return {**reglages(session), **purge.etat(session)}


def etat_purge_audit(session: Session) -> dict:
    return purge.etat_purge_audit(session)


@router_etat.get("/purge-audit/etat")
def get_etat_purge_audit(session: Session = Depends(get_session),
                         admin: Account = Depends(require_roles_or_404("informatique"))):
    """Derniere execution et prochaine echeance de la purge du journal d'audit (informatique, 404 hors droits)."""
    return etat_purge_audit(session)


@router.get("/etat")
def etat(session: Session = Depends(get_session)):
    return etat_purge(session)


@router.get("/purge-preview")
def purge_preview(session: Session = Depends(get_session)):
    return apercu_purge(session)


def apercu_purge(session: Session) -> dict:
    """Previsualisation de la purge, sans aucune ecriture : ecran RGPD et /v1 (qui n'en garde que les comptes)."""
    retention = purge.retention_mois(session)
    retention_tkt = tickets_svc.retention_tickets_clos_mois(session)
    retention_stats = tickets_svc.retention_stats_tickets_mois(session)
    retention_audit = purge.retention_audit_mois(session)
    candidats = purge.candidats(session)
    tickets_clos = tickets_svc.candidats_tickets_clos(session)
    tickets_stats = tickets_svc.candidats_stats_tickets(session)
    audit_count, audit_limite = purge.candidats_audit_count(session)
    return {
        "retention_mois": retention,
        "delai_grace_jours": purge.delai_grace(session),
        "retention_tickets_clos_mois": retention_tkt,
        "retention_stats_tickets_mois": retention_stats,
        "retention_audit_mois": retention_audit,
        "audit_count": audit_count,
        "audit_date_limite": audit_limite.isoformat() if audit_limite else None,
        "count": len(candidats),
        "lignes_revue_orphelines_count": revue_acces.compter_lignes_orphelines(session),
        "candidats": [
            {"id": u.id, "matricule": u.matricule, "nom": u.nom, "prenom": u.prenom,
             "date_sortie": str(u.date_sortie),
             "suppression_prevue": str(purge.add_months(u.date_sortie, retention))}
            for u in candidats
        ],
        "tickets_clos_count": len(tickets_clos),
        "tickets_clos": [
            {"id": t.id, "reference": t.reference, "statut": t.statut,
             "ferme_le": str(heure_locale(t.ferme_le).date()) if t.ferme_le else None,
             "suppression_prevue": str(purge.add_months(heure_locale(t.ferme_le).date(), retention_tkt)) if t.ferme_le else None}
            for t in tickets_clos
        ],
        "tickets_stats_count": len(tickets_stats),
        "tickets_stats": [
            {"id": t.id, "reference": t.reference,
             "cree_le": str(heure_locale(t.cree_le).date()) if t.cree_le else None,
             "suppression_prevue": str(echeance)}
            for t, echeance in tickets_stats
        ],
    }


@router.post("/purge")
def run_purge(data: PurgeRequest | None = None, session: Session = Depends(get_session),
              admin: Account = Depends(require_roles("informatique"))):
    """Purge la base ; les PDF du partage vont en quarantaine (A_PURGER), ceux de la GED sont listes pour l'equipe de la GED.

    Corps {"ids": []} : ne purge personne mais reessaie les deplacements restes en attente."""
    r = purge.purger(session, admin.username, (data.ids if data else None))
    return {"supprimes": [], **r}


@router.post("/purge-tickets")
def run_purge_tickets(data: IdsRequest | None = None, session: Session = Depends(get_session),
                      admin: Account = Depends(require_roles("informatique"))):
    """Anonymise les tickets clos dont la duree de conservation est depassee."""
    n = tickets_svc.purger_tickets_clos(session, admin.username, (data.ids if data else None))
    return {"anonymises": n}


@router.post("/purge-stats-tickets")
def run_purge_stats_tickets(data: IdsRequest | None = None, session: Session = Depends(get_session),
                            admin: Account = Depends(require_roles("informatique"))):
    """Supprime definitivement les lignes de tickets anonymisees dont la conservation statistique est echue."""
    n = tickets_svc.purger_stats_tickets(session, admin.username, (data.ids if data else None))
    return {"supprimes": n}


@router.post("/purge-audit")
def run_purge_audit(session: Session = Depends(get_session),
                    admin: Account = Depends(require_roles("informatique"))):
    """Supprime definitivement les entrees du journal d'audit anterieures a la duree de conservation configuree."""
    return purge.lancer_purge_audit(session, admin.username)


@router.get("/documents")
def documents(session: Session = Depends(get_session)):
    vue = lister_documents(session)
    return {"aujourdhui": vue["aujourdhui"], "documents": vue["documents"]}


def lister_documents(session: Session, *, limit: int | None = None, offset: int = 0) -> dict:
    """Documents des salaries purges a supprimer ou en quarantaine : ecran RGPD et /v1 (pagination SQL optionnelle)."""
    if offset < 0:
        raise ValueError("offset doit etre positif ou nul")
    if limit is not None and limit < 1:
        raise ValueError("limit doit etre au moins 1")
    today = jour_local()
    stmt = select(PurgeDocument).order_by(PurgeDocument.echeance, PurgeDocument.id)
    if limit is None and offset == 0:
        rows = session.exec(stmt).all()
        total = len(rows)
    else:
        total = int(session.exec(select(func.count(PurgeDocument.id))).one())
        if offset:
            stmt = stmt.offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = session.exec(stmt).all()
    return {
        "aujourdhui": str(today),
        "total": total,
        "documents": [
            {"id": d.id, "statut": d.statut, "type_doc": d.type_doc, "moteur": d.moteur, "reference": d.reference, "echeance": str(d.echeance),
             "echu": d.echeance <= today, "empreinte": d.empreinte}
            for d in rows
        ],
    }


@router.post("/quarantaine/supprimer")
def supprimer_quarantaine(data: IdsRequest | None = None, session: Session = Depends(get_session),
                          admin: Account = Depends(require_roles("informatique"))):
    """Supprime definitivement les PDF de la quarantaine dont le delai de grace est ecoule (ceux qui ne le sont pas sont ignores)."""
    return purge.supprimer_echus(session, admin.username, data.ids if data else None)


@router.post("/quarantaine/restaurer")
def restaurer_quarantaine(data: IdsRequest, session: Session = Depends(get_session),
                          admin: Account = Depends(require_roles("informatique"))):
    return purge.restaurer(session, admin.username, data.ids or [])


@router.post("/ged/confirmer")
def confirmer_ged(data: IdsRequest, session: Session = Depends(get_session),
                  admin: Account = Depends(require_roles("informatique"))):
    """A appeler une fois les documents supprimes par l'equipe de la GED (SharePoint, DocuWare)."""
    return purge.confirmer_ged(session, admin.username, data.ids or [])
