# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Propositions EDR sur un ticket de correctif (lot E3a).

Principes de securite :
- Carte d'attaque critique : reserve au role informatique (404 neutre hors droits).
- Portee d'entite appliquee en SQL AVANT tout calcul de total ; les machines hors inventaire
  Kikan et les machines virtuelles (sans entite) ne sont visibles qu'a portee globale.
- Trace scellee obligatoire avant toute reponse (reference du ticket et nombres uniquement,
  jamais de nom de machine ni de CVE), sinon 503 sans donnee.
- Aucun ajout automatique : seules les machines cochees sont reevaluees directement puis
  ajoutees en statut a_faire via correctifs_appareils.ajouter dans le respect d'ordre_verrous.py.
"""
from datetime import datetime, timedelta
import json
import math
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlmodel import Session, col, select

from . import correctifs, correctifs_appareils as appareils, edr_moteur, edr_socle, tickets as svc
from .audit import JournalOccupe, audit_scelle, sceller, trace
from .models import (
    Account,
    Asset,
    AssetStatus,
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    MachineVirtuelle,
    Ticket,
    TicketCorrectif,
    TicketCorrectifAppareil,
    User,
    utcnow,
)
from .scope import Scope

PAR_PAGE_DEFAUT = 50
PAR_PAGE_MAX = 100
_PAQUET_SQL = 900

MENTION_TRONCATURE_PRODUITS = (
    "L'evaluation des logiciels a atteint sa protection technique : "
    "les comptes de propositions produit et de machines sans correspondance sont partiels. "
    "La passe CVE reste complete."
)
MENTION_TRONCATURE_AVIS = (
    "L'avis CERT-FR associe est marque comme tronque : "
    "les comptes de propositions et de machines sans correspondance peuvent etre incomplets."
)


class PropositionEdrOut(BaseModel):
    machine_edr_id: int
    source_id: int
    id_edr: str
    nom: str
    nom_hote: str
    niveau: Literal["concerne_cve", "a_verifier_produit"]
    cves_trouvees: list[str]
    logiciels_trouves: list[str]
    statut_kikan: Literal["rapprochee", "ambiguite", "hors_inventaire"]
    type_objet: Literal["asset", "machine_virtuelle"] | None
    objet_id: int | None
    cle_rapprochement: str | None
    derniere_vue_le: str
    deja_sur_ticket: bool


class PropositionsEdrOut(BaseModel):
    ticket_reference: str
    source_active: bool
    derniere_lecture_le: str | None
    donnees_anciennes: bool
    seuil_alerte_heures: int
    seuil_obsolescence_jours: int
    machines_kikan_total: int
    machines_kikan_couvertes: int
    nb_concerne_cve: int
    nb_a_verifier_produit: int
    total_propositions: int
    nb_sans_correspondance: int
    nb_hors_couverture: int
    tronque: bool
    comptes_exacts: bool
    motif_troncature: str | None
    motifs_troncature: list[str]
    mention_troncature: str | None
    page: int
    par_page: int
    total_pages: int
    propositions: list[PropositionEdrOut]


_IdPositif = Annotated[int, Field(ge=1, le=2_147_483_647)]


class AjoutPropositionsEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    machine_edr_ids: list[_IdPositif] = Field(min_length=1, max_length=appareils.AJOUT_MAX)
    pilote: bool = False


class PropositionIgnoreeOut(BaseModel):
    machine_edr_id: int
    motif: str


class AjoutPropositionsEdrOut(BaseModel):
    ajoutes: int
    deja_presents: int
    lignes: list[int]
    ignores: list[PropositionIgnoreeOut]


def _maintenant() -> datetime:
    return utcnow()


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=None).isoformat() + "Z"


def _verifier_ticket_et_portee(session: Session, ticket_id: int, scope: Scope) -> tuple[Ticket, TicketCorrectif]:
    """Controle l'existence, le suivi correctif actif et la portee d'entite du ticket (404 neutre sinon)."""
    ticket = session.get(Ticket, ticket_id)
    if ticket is None or ticket.anonymise_le is not None:
        raise HTTPException(404, "Not Found")
    if not scope.globale:
        if ticket.entite_id is not None and not scope.allows(ticket.entite_id):
            raise HTTPException(404, "Not Found")
        if ticket.asset_id is not None:
            entite_asset = session.exec(select(Asset.entite_id).where(Asset.id == ticket.asset_id)).first()
            if not scope.allows(entite_asset):
                raise HTTPException(404, "Not Found")
        if ticket.user_id is not None:
            entite_user = session.exec(select(User.entite_id).where(User.id == ticket.user_id)).first()
            if not scope.allows(entite_user):
                raise HTTPException(404, "Not Found")
    cor = session.exec(
        select(TicketCorrectif).where(TicketCorrectif.ticket_id == ticket.id).execution_options(populate_existing=True)
    ).first()
    if cor is None or not cor.actif:
        raise HTTPException(404, "Not Found")
    return ticket, cor


def _extraire_avis(cor: TicketCorrectif) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    if not cor.avis_copie:
        return (), (), False
    try:
        brut = json.loads(cor.avis_copie)
    except (TypeError, ValueError):
        return (), (), False
    return edr_moteur.extraire_avis_copie(brut)


def _charger_candidats_kikan(session: Session, scope: Scope) -> tuple[list[edr_moteur.CandidatKikan], int]:
    """Charge les machines Kikan autorisees par la portee EN SQL avant tout calcul de total."""
    stmt_assets = scope.where(
        select(Asset.id, Asset.identifiant_interne, Asset.numero_serie).where(
            col(Asset.statut) != AssetStatus.reforme
        ),
        Asset.entite_id,
    )
    candidats: list[edr_moteur.CandidatKikan] = []
    for asset_id, ident, serie in session.exec(stmt_assets).all():
        candidats.append(
            edr_moteur.CandidatKikan(
                type_objet="asset",
                objet_id=int(asset_id),
                nom=ident or serie or f"Materiel #{asset_id}",
                numero_serie=serie,
                identifiant_interne=ident,
            )
        )
    if scope.globale:
        stmt_vms = select(MachineVirtuelle.id, MachineVirtuelle.nom, MachineVirtuelle.uuid_materiel).where(
            col(MachineVirtuelle.disparue_le).is_(None)
        )
        for vm_id, nom, uuid_mat in session.exec(stmt_vms).all():
            candidats.append(
                edr_moteur.CandidatKikan(
                    type_objet="machine_virtuelle",
                    objet_id=int(vm_id),
                    nom=nom,
                    uuid_materiel=uuid_mat,
                )
            )
    return candidats, len(candidats)


def _rapprocher_lignes_edr(
    lignes_edr: list[tuple[int, int, str, str, str | None, str | None, datetime]],
    candidats: list[edr_moteur.CandidatKikan],
) -> dict[int, edr_moteur.ResultatRapprochementMachine]:
    """Rapproche les machines EDR (toutes sources) contre l'inventaire Kikan autorise."""
    par_source: dict[int, list[tuple[int, edr_moteur.MachineEdrDonnee]]] = {}
    for mid, sid, id_edr, nom_hote, serie, uuid_mat, _vue in lignes_edr:
        par_source.setdefault(sid, []).append(
            (mid, edr_moteur.MachineEdrDonnee(id_edr=id_edr, nom_hote=nom_hote, numero_serie=serie, uuid_materiel=uuid_mat))
        )

    resultats_par_mid: dict[int, edr_moteur.ResultatRapprochementMachine] = {}
    par_cible: dict[tuple[str, int], list[int]] = {}
    for _sid, groupe in par_source.items():
        res_src = edr_moteur.rapprocher_machines((m for _mid, m in groupe), candidats)
        for mid, m in groupe:
            r = res_src[m.id_edr]
            resultats_par_mid[mid] = r
            if r.statut == edr_moteur.STATUT_RAPPROCHEE and r.candidat is not None:
                par_cible.setdefault((r.candidat.type_objet, r.candidat.objet_id), []).append(mid)

    # Si deux machines EDR de sources differentes pointent vers le meme objet Kikan -> ambiguite
    for mids in par_cible.values():
        if len(mids) > 1:
            for mid in mids:
                ancien = resultats_par_mid[mid]
                resultats_par_mid[mid] = edr_moteur.ResultatRapprochementMachine(
                    edr_moteur.STATUT_AMBIGUITE,
                    None,
                    ancien.cle,
                    (ancien.candidat,) if ancien.candidat else (),
                )
    return resultats_par_mid


def _charger_cves_correspondantes_sql(
    session: Session,
    cves_avis: frozenset[str],
    ids_visibles: set[int],
) -> dict[int, list[str]]:
    """Passe 1 (CVE) directement en SQL via l'index sur edr_machine_cves.cve_id."""
    if not cves_avis or not ids_visibles:
        return {}
    liste_cves = sorted(cves_avis)
    trouvees: dict[int, set[str]] = {}
    for debut in range(0, len(liste_cves), _PAQUET_SQL):
        lot = liste_cves[debut : debut + _PAQUET_SQL]
        rows = session.exec(
            select(EdrMachineCve.machine_id, EdrMachineCve.cve_id).where(col(EdrMachineCve.cve_id).in_(lot))
        ).all()
        for mid, cve_id in rows:
            if mid in ids_visibles:
                trouvees.setdefault(int(mid), set()).add(cve_id)
    return {mid: sorted(cves) for mid, cves in trouvees.items()}


def _charger_logiciels_pour_machines(
    session: Session,
    ids_machines: set[int],
) -> dict[int, list[edr_moteur.LogicielEdrDonnee]]:
    """Charge les logiciels des machines eligibles a la passe 2."""
    if not ids_machines:
        return {}
    par_machine: dict[int, list[edr_moteur.LogicielEdrDonnee]] = {}
    if len(ids_machines) <= _PAQUET_SQL:
        rows = session.exec(
            select(EdrMachineLogiciel.machine_id, EdrMachineLogiciel.produit, EdrMachineLogiciel.version).where(
                col(EdrMachineLogiciel.machine_id).in_(sorted(ids_machines))
            )
        ).all()
        for mid, prod, ver in rows:
            par_machine.setdefault(int(mid), []).append(edr_moteur.LogicielEdrDonnee(produit=prod, version=ver))
        return par_machine

    # Parc volumineux : un seul balayage filtre en memoire pour eviter un IN de 20 000 identifiants.
    rows = session.exec(
        select(EdrMachineLogiciel.machine_id, EdrMachineLogiciel.produit, EdrMachineLogiciel.version)
    ).all()
    for mid, prod, ver in rows:
        if mid in ids_machines:
            par_machine.setdefault(int(mid), []).append(edr_moteur.LogicielEdrDonnee(produit=prod, version=ver))
    return par_machine


def _mention_troncature(motifs: tuple[str, ...]) -> str | None:
    if not motifs:
        return None
    if "avis_certfr_tronque" in motifs:
        return MENTION_TRONCATURE_AVIS
    return MENTION_TRONCATURE_PRODUITS


def _nom_affichage(nom_hote: str, rap: edr_moteur.ResultatRapprochementMachine) -> str:
    if rap.statut == edr_moteur.STATUT_RAPPROCHEE and rap.candidat is not None and rap.candidat.nom:
        return rap.candidat.nom
    return nom_hote


def _est_deja_sur_ticket(
    nom_affichage: str,
    nom_hote: str,
    rap: edr_moteur.ResultatRapprochementMachine,
    assets_ticket: set[int],
    libelles_ticket: set[str],
) -> bool:
    if rap.statut == edr_moteur.STATUT_RAPPROCHEE and rap.candidat is not None and rap.candidat.type_objet == "asset":
        return rap.candidat.objet_id in assets_ticket
    return nom_affichage.lower() in libelles_ticket or nom_hote.lower() in libelles_ticket


def _derniere_lecture(session: Session) -> tuple[datetime | None, bool]:
    """Retourne (derniere_lecture_le_max, a_des_sources)."""
    total_sources = int(session.exec(select(func.count(col(EdrSource.id)))).one() or 0)
    if total_sources == 0:
        return None, False
    derniere = session.exec(select(func.max(EdrSource.derniere_lecture_le))).one()
    return derniere, True


def _sceller_lecture_ou_503(
    session: Session,
    acteur: str,
    ticket_reference: str,
    *,
    ip: str | None,
    detail: str,
) -> None:
    """Trace scellee obligatoire avant toute reponse (fail-closed : 503 sans donnee si echec)."""
    try:
        audit_scelle(
            session,
            acteur,
            "edr_propositions_lecture",
            target=ticket_reference,
            status=200,
            ip=ip,
            detail=detail,
        )
        session.commit()
    except JournalOccupe:
        session.rollback()
        raise
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        raise JournalOccupe() from exc


def lister_propositions(
    session: Session,
    account: Account,
    ticket_id: int,
    *,
    scope: Scope,
    page: int = 1,
    par_page: int = PAR_PAGE_DEFAUT,
    niveau_filtre: Literal["concerne_cve", "a_verifier_produit"] | None = None,
    ip: str | None = None,
) -> PropositionsEdrOut:
    """Calcule et pagine les propositions EDR d'un ticket de correctif avec trace scellee obligatoire."""
    ticket, cor = _verifier_ticket_et_portee(session, ticket_id, scope)
    maintenant = _maintenant()
    reglages = edr_socle.lire_reglages(session)
    actif = bool(reglages["actif"])
    seuil_obsolescence = int(reglages["seuil_obsolescence_jours"])
    seuil_alerte = int(reglages["seuil_alerte_heures"])
    derniere_lec, a_sources = _derniere_lecture(session)
    donnees_anciennes = bool(
        actif
        and a_sources
        and (derniere_lec is None or (maintenant - derniere_lec) > timedelta(hours=seuil_alerte))
    )

    candidats, machines_kikan_total = _charger_candidats_kikan(session, scope)

    if not actif:
        detail = f"actif=non cve=0 produit=0 sans=0 hors_couverture={machines_kikan_total} tronque=non"
        _sceller_lecture_ou_503(session, svc.audit_actor(account), ticket.reference, ip=ip, detail=detail)
        return PropositionsEdrOut(
            ticket_reference=ticket.reference,
            source_active=False,
            derniere_lecture_le=_iso_utc(derniere_lec),
            donnees_anciennes=False,
            seuil_alerte_heures=seuil_alerte,
            seuil_obsolescence_jours=seuil_obsolescence,
            machines_kikan_total=machines_kikan_total,
            machines_kikan_couvertes=0,
            nb_concerne_cve=0,
            nb_a_verifier_produit=0,
            total_propositions=0,
            nb_sans_correspondance=0,
            nb_hors_couverture=machines_kikan_total,
            tronque=False,
            comptes_exacts=True,
            motif_troncature=None,
            motifs_troncature=[],
            mention_troncature=None,
            page=page,
            par_page=par_page,
            total_pages=0,
            propositions=[],
        )

    limite_obs = maintenant - timedelta(days=seuil_obsolescence)
    lignes_edr = list(
        session.exec(
            select(
                EdrMachine.id,
                EdrMachine.source_id,
                EdrMachine.id_edr,
                EdrMachine.nom_hote,
                EdrMachine.numero_serie,
                EdrMachine.uuid_materiel,
                EdrMachine.derniere_vue_le,
            ).where(
                col(EdrMachine.disparue_le).is_(None),
                col(EdrMachine.derniere_vue_le) >= limite_obs,
            )
        ).all()
    )

    rapprochements = _rapprocher_lignes_edr(lignes_edr, candidats)

    # Cloisonnement par portee : hors portee globale, seuls les Assets du scope sont visibles.
    lignes_visibles = []
    objets_kikan_couverts: set[tuple[str, int]] = set()
    for row in lignes_edr:
        mid = int(row[0])
        rap = rapprochements[mid]
        est_kikan = rap.statut == edr_moteur.STATUT_RAPPROCHEE and rap.candidat is not None
        if not scope.globale and not (est_kikan and rap.candidat is not None and rap.candidat.type_objet == "asset"):
            continue
        lignes_visibles.append(row)
        if est_kikan and rap.candidat is not None:
            objets_kikan_couverts.add((rap.candidat.type_objet, rap.candidat.objet_id))

    machines_kikan_couvertes = len(objets_kikan_couverts)
    nb_hors_couverture = max(0, machines_kikan_total - machines_kikan_couvertes)

    cves_brut, prods_brut, avis_tronque = _extraire_avis(cor)
    avis = edr_moteur.preparer_avis(cves_brut, prods_brut, avis_tronque=avis_tronque)

    ids_visibles = {int(row[0]) for row in lignes_visibles}
    cves_par_machine = _charger_cves_correspondantes_sql(session, avis.cves, ids_visibles)

    # Passe 2 uniquement sur les machines visibles non retenues en passe 1
    ids_passe2 = ids_visibles - set(cves_par_machine.keys())
    logiciels_par_machine = (
        _charger_logiciels_pour_machines(session, ids_passe2) if (avis.produits and ids_passe2) else {}
    )

    machines_donnee = [
        edr_moteur.MachineEdrDonnee(
            id_edr=str(row[0]),  # cle unique intra-lot = machine_edr_id
            nom_hote=row[3],
            cves=tuple(cves_par_machine.get(int(row[0]), ())),
            logiciels=tuple(logiciels_par_machine.get(int(row[0]), ())),
        )
        for row in lignes_visibles
    ]
    evaluation = edr_moteur.evaluer_machines_avis(machines_donnee, avis)

    # Appareils deja presents sur le ticket (pour marquer deja_sur_ticket)
    existantes = session.exec(
        select(TicketCorrectifAppareil.asset_id, TicketCorrectifAppareil.libelle).where(
            TicketCorrectifAppareil.ticket_id == ticket.id
        )
    ).all()
    assets_ticket = {int(aid) for aid, _lib in existantes if aid is not None}
    libelles_ticket = {lib.lower() for _aid, lib in existantes if lib}

    propositions_toutes: list[PropositionEdrOut] = []
    nb_cve = 0
    nb_produit = 0
    objets_kikan_proposes: set[tuple[str, int]] = set()

    for row, res in zip(lignes_visibles, evaluation.resultats):
        mid, sid, id_edr, nom_hote, _serie, _uuid, vue_le = row
        mid_int = int(mid)
        rap = rapprochements[mid_int]
        if res.niveau == edr_moteur.NIVEAU_SANS:
            continue
        if res.niveau == edr_moteur.NIVEAU_CVE:
            nb_cve += 1
        else:
            nb_produit += 1
        if rap.statut == edr_moteur.STATUT_RAPPROCHEE and rap.candidat is not None:
            objets_kikan_proposes.add((rap.candidat.type_objet, rap.candidat.objet_id))
        nom_aff = _nom_affichage(nom_hote, rap)
        propositions_toutes.append(
            PropositionEdrOut(
                machine_edr_id=mid_int,
                source_id=int(sid),
                id_edr=id_edr,
                nom=nom_aff,
                nom_hote=nom_hote,
                niveau=res.niveau,
                cves_trouvees=list(res.cves_trouvees),
                logiciels_trouves=list(res.logiciels_trouves),
                statut_kikan=rap.statut,
                type_objet=rap.candidat.type_objet if rap.candidat is not None else None,
                objet_id=rap.candidat.objet_id if rap.candidat is not None else None,
                cle_rapprochement=rap.cle,
                derniere_vue_le=_iso_utc(vue_le) or "",
                deja_sur_ticket=_est_deja_sur_ticket(nom_aff, nom_hote, rap, assets_ticket, libelles_ticket),
            )
        )

    # Sans correspondance : machines couvertes de l'inventaire Kikan non proposees (jamais hors inventaire)
    nb_sans_correspondance = max(0, machines_kikan_couvertes - len(objets_kikan_proposes))

    # Tri deterministe : CVE d'abord, puis produit, puis nom (insensible a la casse), puis id_edr, puis id
    propositions_toutes.sort(
        key=lambda p: (0 if p.niveau == edr_moteur.NIVEAU_CVE else 1, p.nom.lower(), p.id_edr.lower(), p.machine_edr_id)
    )

    filtrees = (
        [p for p in propositions_toutes if p.niveau == niveau_filtre]
        if niveau_filtre is not None
        else propositions_toutes
    )
    total_filtrees = len(filtrees)
    total_pages = math.ceil(total_filtrees / par_page) if total_filtrees > 0 else 0
    debut = (page - 1) * par_page
    page_items = filtrees[debut : debut + par_page]

    motifs = evaluation.motifs_troncature
    tronque = evaluation.tronque
    detail_audit = (
        f"cve={nb_cve} produit={nb_produit} sans={nb_sans_correspondance} "
        f"hors_couverture={nb_hors_couverture} tronque={'oui' if tronque else 'non'}"
    )
    _sceller_lecture_ou_503(session, svc.audit_actor(account), ticket.reference, ip=ip, detail=detail_audit)

    return PropositionsEdrOut(
        ticket_reference=ticket.reference,
        source_active=True,
        derniere_lecture_le=_iso_utc(derniere_lec),
        donnees_anciennes=donnees_anciennes,
        seuil_alerte_heures=seuil_alerte,
        seuil_obsolescence_jours=seuil_obsolescence,
        machines_kikan_total=machines_kikan_total,
        machines_kikan_couvertes=machines_kikan_couvertes,
        nb_concerne_cve=nb_cve,
        nb_a_verifier_produit=nb_produit,
        total_propositions=nb_cve + nb_produit,
        nb_sans_correspondance=nb_sans_correspondance,
        nb_hors_couverture=nb_hors_couverture,
        tronque=tronque,
        comptes_exacts=not tronque,
        motif_troncature=motifs[0] if motifs else None,
        motifs_troncature=list(motifs),
        mention_troncature=_mention_troncature(motifs),
        page=page,
        par_page=par_page,
        total_pages=total_pages,
        propositions=page_items,
    )


def ajouter_propositions(
    session: Session,
    account: Account,
    ticket_id: int,
    *,
    scope: Scope,
    machine_edr_ids: list[int],
    pilote: bool = False,
    ip: str | None = None,
) -> AjoutPropositionsEdrOut:
    """Reevalue directement les machines cochees et ajoute celles valides en statut a_faire.

    Ne depend ni d'une liste tronquee ni de la page affichee. Respecte ordre_verrous.py :
    lectures sans verrou, puis correctifs_appareils.ajouter (Asset FOR KEY SHARE puis Ticket FOR UPDATE),
    puis audit_scelle (rang 8) dans la meme transaction (503 si journal occupe, rollback complet).
    """
    ticket, cor = _verifier_ticket_et_portee(session, ticket_id, scope)
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, "Un ticket fermé ou annulé ne peut plus être modifié")
    if not edr_socle.source_active(session):
        raise HTTPException(409, "Source EDR désactivée")

    ids_demandes = list(dict.fromkeys(int(i) for i in machine_edr_ids))
    maintenant = _maintenant()
    seuil_obsolescence = int(edr_socle.lire_reglages(session)["seuil_obsolescence_jours"])
    limite_obs = maintenant - timedelta(days=seuil_obsolescence)

    # Lecture directe des seules machines demandees
    lignes_trouvees = {
        int(row[0]): row
        for row in session.exec(
            select(
                EdrMachine.id,
                EdrMachine.source_id,
                EdrMachine.id_edr,
                EdrMachine.nom_hote,
                EdrMachine.numero_serie,
                EdrMachine.uuid_materiel,
                EdrMachine.derniere_vue_le,
                EdrMachine.disparue_le,
            ).where(col(EdrMachine.id).in_(ids_demandes))
        ).all()
    }

    candidats, _ = _charger_candidats_kikan(session, scope)
    cves_brut, prods_brut, _avis_tronque = _extraire_avis(cor)
    avis = edr_moteur.preparer_avis(cves_brut, prods_brut)

    # Filtrer les machines actives et fraiches avant rapprochement et reevaluation
    eligibles_rows = []
    ignores: list[PropositionIgnoreeOut] = []
    for mid in ids_demandes:
        row = lignes_trouvees.get(mid)
        if row is None or row[7] is not None or row[6] < limite_obs:
            ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="introuvable_ou_perimee"))
            continue
        eligibles_rows.append(row[:7])

    rapprochements = _rapprocher_lignes_edr(eligibles_rows, candidats) if eligibles_rows else {}

    # Controle de portee d'entite avant reevaluation
    autorisees_rows = []
    for row in eligibles_rows:
        mid = int(row[0])
        rap = rapprochements[mid]
        est_asset_scope = (
            rap.statut == edr_moteur.STATUT_RAPPROCHEE
            and rap.candidat is not None
            and rap.candidat.type_objet == "asset"
        )
        if not scope.globale and not est_asset_scope:
            ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="hors_portee"))
            continue
        autorisees_rows.append(row)

    ids_autorisees = {int(row[0]) for row in autorisees_rows}
    cves_par_machine = _charger_cves_correspondantes_sql(session, avis.cves, ids_autorisees)
    ids_p2 = ids_autorisees - set(cves_par_machine.keys())
    logiciels_par_machine = _charger_logiciels_pour_machines(session, ids_p2) if (avis.produits and ids_p2) else {}

    machines_eval = [
        edr_moteur.MachineEdrDonnee(
            id_edr=str(row[0]),
            nom_hote=row[3],
            cves=tuple(cves_par_machine.get(int(row[0]), ())),
            logiciels=tuple(logiciels_par_machine.get(int(row[0]), ())),
        )
        for row in autorisees_rows
    ]
    evaluation = edr_moteur.evaluer_machines_avis(machines_eval, avis)

    # Separer asset_ids et libelles libres (VM, hors inventaire, ambiguite)
    existantes = session.exec(
        select(TicketCorrectifAppareil.asset_id, TicketCorrectifAppareil.libelle).where(
            TicketCorrectifAppareil.ticket_id == ticket.id
        )
    ).all()
    assets_deja = {int(aid) for aid, _lib in existantes if aid is not None}
    libelles_deja = {lib.lower() for _aid, lib in existantes if lib}

    asset_ids_a_ajouter: list[int] = []
    libelles_a_ajouter: list[str] = []
    deja_presents_pre = 0

    for row, res in zip(autorisees_rows, evaluation.resultats):
        mid = int(row[0])
        nom_hote = row[3]
        rap = rapprochements[mid]
        if res.niveau == edr_moteur.NIVEAU_SANS:
            ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="non_proposee"))
            continue
        if rap.statut == edr_moteur.STATUT_RAPPROCHEE and rap.candidat is not None and rap.candidat.type_objet == "asset":
            aid = rap.candidat.objet_id
            if aid in assets_deja:
                deja_presents_pre += 1
                ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="deja_sur_ticket"))
            elif aid not in asset_ids_a_ajouter:
                asset_ids_a_ajouter.append(aid)
        else:
            lib = _nom_affichage(nom_hote, rap)
            if lib.lower() in libelles_deja:
                deja_presents_pre += 1
                ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="deja_sur_ticket"))
            elif lib.lower() not in {x.lower() for x in libelles_a_ajouter}:
                libelles_a_ajouter.append(lib)

    acteur = svc.audit_actor(account)
    if not asset_ids_a_ajouter and not libelles_a_ajouter:
        # Meme sans ecriture d'appareil, sceller la trace de tentative (fail-closed 503)
        try:
            audit_scelle(
                session,
                acteur,
                "edr_propositions_ajout",
                target=ticket.reference,
                status=200,
                ip=ip,
                detail=f"ajoutes=0 deja_presents={deja_presents_pre} ignores={len(ignores)}",
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        return AjoutPropositionsEdrOut(ajoutes=0, deja_presents=deja_presents_pre, lignes=[], ignores=ignores)

    try:
        res_ajout, traces_appareils = appareils.ajouter(
            session,
            account,
            ticket.id,
            scope=scope,
            asset_ids=asset_ids_a_ajouter or None,
            libelles=libelles_a_ajouter or None,
            pilote=pilote,
        )
        total_deja = deja_presents_pre + int(res_ajout["deja_presents"])
        traces_a_sceller = [
            trace(acteur, action, target=ref, ip=ip, detail=det)
            for action, ref, det in traces_appareils
        ]
        traces_a_sceller.append(
            trace(
                acteur,
                "edr_propositions_ajout",
                target=ticket.reference,
                status=200,
                ip=ip,
                detail=f"ajoutes={res_ajout['ajoutes']} deja_presents={total_deja} ignores={len(ignores)}",
            )
        )
        sceller(session, traces_a_sceller)
        session.commit()
    except Exception:
        session.rollback()
        raise

    return AjoutPropositionsEdrOut(
        ajoutes=int(res_ajout["ajoutes"]),
        deja_presents=total_deja,
        lignes=list(res_ajout["lignes"]),
        ignores=ignores,
    )
