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
- Rapprochement toujours calcule sur l'inventaire complet et toutes les machines EDR actives,
  puis filtrage par portee d'entite du compte AVANT tout total, trace ou reponse ; les machines
  hors inventaire Kikan, ambigues et machines virtuelles (sans entite) ne sont visibles qu'a portee globale.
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
from sqlmodel import Session, col, select

from . import correctifs_appareils as appareils, edr_moteur, edr_socle, edr_sync, tickets as svc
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
    utcnow,
)
from .scope import Scope

PAR_PAGE_DEFAUT = 50
PAR_PAGE_MAX = 100
_PAQUET_SQL = 900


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
    avis_importe: bool
    couverture_configuree: bool
    derniere_lecture_le: str | None
    donnees_anciennes: bool
    sources_anciennes: list[str]
    seuil_alerte_heures: int
    seuil_obsolescence_jours: int
    etat_cves: Literal["lue", "non_lue"] | None = None
    etat_logiciels: Literal["lue", "non_lue"] | None = None
    machines_kikan_total: int | None
    machines_kikan_couvertes: int | None
    nb_concerne_cve: int
    nb_a_verifier_produit: int
    total_propositions: int
    nb_sans_correspondance: int
    nb_hors_couverture: int | None
    tronque: bool
    comptes_exacts: bool
    motif_troncature: str | None
    motifs_troncature: list[str]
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


def _verifier_ticket_correctif(session: Session, ticket_id: int) -> tuple[Ticket, TicketCorrectif]:
    """Reutilise _exiger_ticket (tickets.py) et verifie le suivi correctif actif (404 neutre sinon)."""
    from .routers.tickets import _exiger_ticket

    ticket = _exiger_ticket(ticket_id, session)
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
        return (), (), True
    if not isinstance(brut, dict):
        return (), (), True
    return edr_moteur.extraire_avis_copie(brut)


def _charger_candidats_kikan_complet(
    session: Session,
    scope: Scope,
    types_suivis_noms: set[str] | None = None,
) -> tuple[list[edr_moteur.CandidatKikan], dict[int, int | None], set[tuple[str, int]]]:
    """Charge l'inventaire Kikan complet (toutes entites, tous actifs non reformes + VM actives)
    pour garantir un rapprochement sans fuite entre entites, et determine l'ensemble des objets
    suivis dans la portee (actifs dont le type est suivi + VM actives a portee globale)."""
    stmt_assets = select(Asset.id, Asset.identifiant_interne, Asset.numero_serie, Asset.entite_id, Asset.type).where(
        col(Asset.statut) != AssetStatus.reforme
    )
    candidats: list[edr_moteur.CandidatKikan] = []
    entites_par_asset: dict[int, int | None] = {}
    objets_suivis_scope: set[tuple[str, int]] = set()
    suivi_actif = bool(types_suivis_noms)
    for asset_id, ident, serie, entite_id, asset_type in session.exec(stmt_assets).all():
        aid = int(asset_id)
        entites_par_asset[aid] = entite_id
        if suivi_actif and (scope.globale or scope.allows(entite_id)):
            if asset_type and asset_type.strip().lower() in types_suivis_noms:
                objets_suivis_scope.add(("asset", aid))
        candidats.append(
            edr_moteur.CandidatKikan(
                type_objet="asset",
                objet_id=aid,
                nom=ident or serie or f"Materiel #{aid}",
                numero_serie=serie,
                identifiant_interne=ident,
            )
        )
    stmt_vms = select(MachineVirtuelle.id, MachineVirtuelle.nom, MachineVirtuelle.uuid_materiel).where(
        col(MachineVirtuelle.disparue_le).is_(None)
    )
    for vm_id, nom, uuid_mat in session.exec(stmt_vms).all():
        vid = int(vm_id)
        if suivi_actif and scope.globale:
            objets_suivis_scope.add(("machine_virtuelle", vid))
        candidats.append(
            edr_moteur.CandidatKikan(
                type_objet="machine_virtuelle",
                objet_id=vid,
                nom=nom,
                uuid_materiel=uuid_mat,
            )
        )
    return candidats, entites_par_asset, objets_suivis_scope


def _charger_lignes_edr_actives(
    session: Session,
    limite_obs: datetime,
    mode_actif: str,
) -> list[tuple[int, int, str, str, str | None, str | None, datetime]]:
    """Charge les machines EDR actives et fraiches des sources du mode actif uniquement."""
    return list(
        session.exec(
            select(
                EdrMachine.id,
                EdrMachine.source_id,
                EdrMachine.id_edr,
                EdrMachine.nom_hote,
                EdrMachine.numero_serie,
                EdrMachine.uuid_materiel,
                EdrMachine.derniere_vue_le,
            )
            .join(EdrSource, EdrSource.id == EdrMachine.source_id)
            .where(
                EdrSource.mode == mode_actif,
                col(EdrMachine.disparue_le).is_(None),
                col(EdrMachine.derniere_vue_le) >= limite_obs,
            )
        ).all()
    )


def _est_visible_pour_scope(
    rap: edr_moteur.ResultatRapprochementMachine,
    scope: Scope,
    entites_par_asset: dict[int, int | None],
) -> bool:
    """Filtre un resultat de rapprochement par portee d'entite du compte."""
    if scope.globale:
        return True
    return (
        rap.statut == edr_moteur.STATUT_RAPPROCHEE
        and rap.candidat is not None
        and rap.candidat.type_objet == "asset"
        and scope.allows(entites_par_asset.get(rap.candidat.objet_id))
    )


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


def _etat_sources(
    session: Session,
    maintenant: datetime,
    seuil_alerte_heures: int,
    actif: bool,
    mode_actif: str,
) -> tuple[datetime | None, list[str]]:
    """Retourne (derniere_lecture_le_max, noms_sources_anciennes) pour les sources du mode actif."""
    sources = list(
        session.exec(
            select(EdrSource.nom, EdrSource.derniere_lecture_le).where(EdrSource.mode == mode_actif)
        ).all()
    )
    if not sources:
        return None, []
    lectures = [lec for _nom, lec in sources if lec is not None]
    derniere = max(lectures) if lectures else None
    if not actif:
        return derniere, []
    limite = timedelta(hours=seuil_alerte_heures)
    anciennes = sorted(
        nom for nom, lec in sources if lec is None or (maintenant - lec) > limite
    )
    return derniere, anciennes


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
    ticket, cor = _verifier_ticket_correctif(session, ticket_id)
    maintenant = _maintenant()
    reglages = edr_socle.lire_reglages(session)
    actif = bool(reglages["actif"])
    mode_actif = str(reglages["mode"])
    seuil_obsolescence = int(reglages["seuil_obsolescence_jours"])
    seuil_alerte = int(reglages["seuil_alerte_heures"])
    derniere_lec, sources_anciennes = _etat_sources(session, maintenant, seuil_alerte, actif, mode_actif)
    donnees_anciennes = bool(sources_anciennes)
    if mode_actif == "api":
        etat_cves, etat_logiciels = edr_sync.lire_etats_parties_api(session, reglages=reglages)
    else:
        etat_cves, etat_logiciels = None, None

    types_suivis_noms = edr_socle.types_materiel_suivis_noms(session)
    couverture_configuree = bool(types_suivis_noms)
    candidats, entites_par_asset, objets_suivis_scope = _charger_candidats_kikan_complet(
        session, scope, types_suivis_noms
    )

    avis_importe = bool(cor.avis_copie)
    if not actif:
        total_kikan = len(objets_suivis_scope) if couverture_configuree else None
        detail = (
            f"actif=non cve=0 produit=0 sans=0 "
            f"hors_couverture={total_kikan if couverture_configuree else 'non_configure'} tronque=non"
        )
        _sceller_lecture_ou_503(session, svc.audit_actor(account), ticket.reference, ip=ip, detail=detail)
        return PropositionsEdrOut(
            ticket_reference=ticket.reference,
            source_active=False,
            avis_importe=avis_importe,
            couverture_configuree=couverture_configuree,
            derniere_lecture_le=_iso_utc(derniere_lec),
            donnees_anciennes=False,
            sources_anciennes=[],
            seuil_alerte_heures=seuil_alerte,
            seuil_obsolescence_jours=seuil_obsolescence,
            etat_cves=etat_cves,
            etat_logiciels=etat_logiciels,
            machines_kikan_total=total_kikan,
            machines_kikan_couvertes=0 if couverture_configuree else None,
            nb_concerne_cve=0,
            nb_a_verifier_produit=0,
            total_propositions=0,
            nb_sans_correspondance=0,
            nb_hors_couverture=total_kikan,
            tronque=False,
            comptes_exacts=True,
            motif_troncature=None,
            motifs_troncature=[],
            page=page,
            par_page=par_page,
            total_pages=0,
            propositions=[],
        )

    limite_obs = maintenant - timedelta(days=seuil_obsolescence)
    lignes_edr = _charger_lignes_edr_actives(session, limite_obs, mode_actif)

    rapprochements = _rapprocher_lignes_edr(lignes_edr, candidats)

    # Filtrage par portee d'entite APRES rapprochement sur l'inventaire complet et AVANT tout total.
    lignes_visibles = []
    objets_kikan_couverts_tous: set[tuple[str, int]] = set()
    for row in lignes_edr:
        mid = int(row[0])
        rap = rapprochements[mid]
        if not _est_visible_pour_scope(rap, scope, entites_par_asset):
            continue
        lignes_visibles.append(row)
        if rap.statut == edr_moteur.STATUT_RAPPROCHEE and rap.candidat is not None:
            objets_kikan_couverts_tous.add((rap.candidat.type_objet, rap.candidat.objet_id))

    if couverture_configuree:
        objets_kikan_suivis_couverts = objets_kikan_couverts_tous & objets_suivis_scope
        machines_kikan_total: int | None = len(objets_suivis_scope)
        machines_kikan_couvertes: int | None = len(objets_kikan_suivis_couverts)
        nb_hors_couverture: int | None = max(0, machines_kikan_total - machines_kikan_couvertes)
    else:
        objets_kikan_suivis_couverts = set()
        machines_kikan_total = None
        machines_kikan_couvertes = None
        nb_hors_couverture = None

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
    if couverture_configuree:
        nb_sans_correspondance = max(
            0, len(objets_kikan_suivis_couverts) - len(objets_kikan_proposes & objets_kikan_suivis_couverts)
        )
    else:
        nb_sans_correspondance = max(0, len(objets_kikan_couverts_tous) - len(objets_kikan_proposes))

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
        f"hors_couverture={nb_hors_couverture if couverture_configuree else 'non_configure'} "
        f"tronque={'oui' if tronque else 'non'}"
    )
    _sceller_lecture_ou_503(session, svc.audit_actor(account), ticket.reference, ip=ip, detail=detail_audit)

    return PropositionsEdrOut(
        ticket_reference=ticket.reference,
        source_active=True,
        avis_importe=avis_importe,
        couverture_configuree=couverture_configuree,
        derniere_lecture_le=_iso_utc(derniere_lec),
        donnees_anciennes=donnees_anciennes,
        sources_anciennes=sources_anciennes,
        seuil_alerte_heures=seuil_alerte,
        seuil_obsolescence_jours=seuil_obsolescence,
        etat_cves=etat_cves,
        etat_logiciels=etat_logiciels,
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

    Calcule le rapprochement avec l'inventaire Kikan complet et toutes les machines EDR actives
    (exactement comme la liste), puis applique la portee d'entite avant reevaluation. Respecte
    ordre_verrous.py : lectures sans verrou, puis correctifs_appareils.ajouter (Asset FOR KEY SHARE
    puis Ticket FOR UPDATE), puis audit_scelle (rang 8) dans la meme transaction (503 si journal occupe).
    """
    ticket, cor = _verifier_ticket_correctif(session, ticket_id)
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, "Un ticket fermé ou annulé ne peut plus être modifié")
    if not edr_socle.source_active(session):
        raise HTTPException(409, "Source EDR désactivée")

    ids_demandes = list(dict.fromkeys(int(i) for i in machine_edr_ids))
    maintenant = _maintenant()
    reglages = edr_socle.lire_reglages(session)
    mode_actif = str(reglages["mode"])
    seuil_obsolescence = int(reglages["seuil_obsolescence_jours"])
    limite_obs = maintenant - timedelta(days=seuil_obsolescence)

    # Meme calcul de rapprochement que la liste : inventaire complet + machines EDR actives du mode actif.
    toutes_lignes_edr = _charger_lignes_edr_actives(session, limite_obs, mode_actif)
    lignes_actives_par_id = {int(row[0]): row for row in toutes_lignes_edr}
    candidats, entites_par_asset, _ = _charger_candidats_kikan_complet(session, scope)
    rapprochements = _rapprocher_lignes_edr(toutes_lignes_edr, candidats) if toutes_lignes_edr else {}

    cves_brut, prods_brut, _avis_tronque = _extraire_avis(cor)
    avis = edr_moteur.preparer_avis(cves_brut, prods_brut)

    # Filtrage uniforme (introuvable / perimee / hors portee -> non_disponible ; ambiguite visible -> ambiguite).
    autorisees_rows = []
    ignores: list[PropositionIgnoreeOut] = []
    for mid in ids_demandes:
        row = lignes_actives_par_id.get(mid)
        if row is None:
            ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="non_disponible"))
            continue
        rap = rapprochements[mid]
        if not _est_visible_pour_scope(rap, scope, entites_par_asset):
            ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="non_disponible"))
            continue
        if rap.statut == edr_moteur.STATUT_AMBIGUITE:
            ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="ambiguite"))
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

    # Separer asset_ids et libelles libres (VM, hors inventaire)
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
            motif = "non_evaluee" if res.non_evaluee else "non_disponible"
            ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif=motif))
            continue
        nom_aff = _nom_affichage(nom_hote, rap)
        if _est_deja_sur_ticket(nom_aff, nom_hote, rap, assets_deja, libelles_deja):
            deja_presents_pre += 1
            ignores.append(PropositionIgnoreeOut(machine_edr_id=mid, motif="deja_sur_ticket"))
        elif rap.statut == edr_moteur.STATUT_RAPPROCHEE and rap.candidat is not None and rap.candidat.type_objet == "asset":
            aid = rap.candidat.objet_id
            if aid not in asset_ids_a_ajouter:
                asset_ids_a_ajouter.append(aid)
        else:
            if nom_aff.lower() not in {x.lower() for x in libelles_a_ajouter}:
                libelles_a_ajouter.append(nom_aff)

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
        except JournalOccupe:
            session.rollback()
            raise
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            raise JournalOccupe() from exc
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
            refuser_reformes=True,
        )
    except appareils.MaterielInconnu as exc:
        session.rollback()
        raise HTTPException(409, "La liste des appareils vient de changer : rechargez le ticket") from exc
    except Exception:
        session.rollback()
        raise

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
    try:
        sceller(session, traces_a_sceller)
        session.commit()
    except JournalOccupe:
        session.rollback()
        raise
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        raise JournalOccupe() from exc

    return AjoutPropositionsEdrOut(
        ajoutes=int(res_ajout["ajoutes"]),
        deja_presents=total_deja,
        lignes=list(res_ajout["lignes"]),
        ignores=ignores,
    )
