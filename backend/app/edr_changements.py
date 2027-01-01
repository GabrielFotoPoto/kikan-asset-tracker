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
"""Calcul en lecture seule des propositions de changements EDR (lot Changements EDR, PR 1/10).

Principes :
- Aucune ecriture dans les fiches de materiel ni dans edr_suivi / edr_decisions.
- Rapprochement calcule sur l'inventaire Kikan complet, puis filtrage par portee d'entite
  avant toute reponse (aucune fuite inter-entites).
- Dernier utilisateur : hors perimetre de cette PR (aucune lecture, colonne ni proposition).
- Mobiles sans numero de serie : proposes a part, etat 'sans_serie', jamais coches d'avance.
- Source injoignable : propositions calculees sur la derniere copie, aucune 'plus_vue' creee
  du seul fait de la panne.
"""
from datetime import datetime, timedelta
import hashlib
import json
import re
from typing import Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import delete, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from . import (
    edr_connecteur_oauth_curseur as adaptateur_edr,
    edr_import,
    edr_moteur,
    edr_socle,
    edr_sync,
    glpi,
)
from .accents import replier
from .audit import audit_scelle, sceller, trace
from .models import (
    Asset,
    AssetStatus,
    AssetType,
    Assignment,
    AssignmentAsset,
    EdrDecision,
    EdrMachine,
    EdrSource,
    EdrSuivi,
    Entite,
    MachineVirtuelle,
    User,
    utcnow,
)
from .ordre_verrous import verrouiller_edr_machines, verrouiller_materiels_vises
from .scope import Scope

GenreChangement = Literal[
    "nouvelle_machine",
    "nom_change",
    "serie_changee",
    "rattachement",
    "serie_double",
    "plus_vue",
    "utilisateur_different",
]
CategorieMachine = Literal["poste", "serveur", "mobile", "a_classer"]
EtatNouvelle = Literal["absente", "sans_serie", "serveur", "vm", "a_classer"]

_MOTS_MOBILE = ("mobile", "android", "ipados", "iphone", "ipad", "phone", "tablet")
_RE_IOS = re.compile(r"\bios\b")
_MOTS_SERVEUR = ("server", "serveur", "esxi", "proxmox", "hyper-v", "hypervisor")
_MOTS_POSTE_TYPE = ("desktop", "workstation", "laptop", "poste", "client")
_MOTS_POSTE_NOM = (
    "windows 11",
    "windows 10",
    "windows 8",
    "windows 7",
    "macos",
    "mac os",
    "os x",
    "ubuntu desktop",
    "workstation",
    "desktop",
    "chromeos",
)

AVERTISSEMENT_INJOIGNABLE = (
    "Source EDR injoignable : propositions calculées sur la dernière copie disponible."
)
MAX_LIGNES_ACCEPTATION = 200
MAX_LIGNES_ACCEPTATION_MARQUE_MODELE = 25
# Marge sous le timeout nginx par defaut (60 s, cf. trace_export.py) : au-dela de 40 s pour
# l'ensemble d'un paquet, on interrompt avant toute ecriture (503) pour eviter qu'un 504 nginx
# laisse croire a un echec alors que le serveur creerait ensuite les fiches.
DUREE_MAX_LECTURE_MARQUE_MODELE_SEC = 40.0
MAX_LIGNES_DECISION = 200
ACCEPTATIONS_PAR_HEURE = 60
DECISIONS_PAR_HEURE = 120

_MSG_ID_HORS_FORMAT = "Identifiant EDR hors format : marque et modèle non complétés."
_MSG_EDR_429_MARQUE = (
    "Limite de débit de l'API EDR atteinte (HTTP 429) : aucune fiche créée dans ce paquet. "
    "Réessayez plus tard ou décochez « Compléter marque et modèle »."
)
_MSG_EDR_INJOIGNABLE_MARQUE = (
    "API EDR injoignable ou en erreur : aucune fiche créée dans ce paquet. "
    "Réessayez ou décochez « Compléter marque et modèle »."
)
_GENRES_DECISION = frozenset({
    "nouvelle_machine",
    "nom_change",
    "serie_changee",
    "rattachement",
    "serie_double",
    "plus_vue",
    "utilisateur_different",
})
_GENRES_CONFLIT = frozenset({"serie_double", "rattachement"})
_GENRES_ACCEPTABLES = frozenset({"nouvelle_machine", "nom_change", "serie_changee", "rattachement", "serie_double"})
_GENRES_UNITAIRES = frozenset({"serie_changee", "rattachement", "serie_double"})


class PropositionChangementEdrOut(BaseModel):
    source_id: int
    machine_edr_id: int
    id_edr: str
    genre: GenreChangement
    empreinte: str
    empreinte_acceptation: str
    nom_hote: str
    numero_serie: Optional[str] = None
    os_nom: Optional[str] = None
    os_type: Optional[str] = None
    os_version: Optional[str] = None
    type_propose: Optional[str] = None
    categorie: CategorieMachine
    etat: Optional[EtatNouvelle] = None
    a_part: bool = False
    groupable: bool = False
    preselectionnable: bool = False
    asset_id: Optional[int] = None
    identifiant_interne_actuel: Optional[str] = None
    candidats_asset_ids: list[int] = Field(default_factory=list)
    avant: Optional[str] = None
    apres: Optional[str] = None
    derniere_vue_le: Optional[str] = None
    jours_absence: Optional[int] = None
    asset_statut: Optional[str] = None
    attributaire_actuel_id: Optional[int] = None
    attributaire_actuel_nom: Optional[str] = None
    utilisateur_reconnu_id: Optional[int] = None
    utilisateur_reconnu_nom: Optional[str] = None
    jours_observation: Optional[int] = None
    masquee: bool = False
    decision: Optional[Literal["ignore", "plus_tard"]] = None
    jusqu_au: Optional[str] = None


class MachineRattacheeEdrOut(BaseModel):
    source_id: int
    machine_edr_id: int
    id_edr: str
    asset_id: int
    mode_rattachement: Literal["suivi", "serie_unique"]


class ChangementsEdrOut(BaseModel):
    source_active: bool
    mode_actif: str
    source_injoignable: bool = False
    avertissement: Optional[str] = None
    derniere_lecture_le: Optional[str] = None
    seuil_obsolescence_jours: int
    total_propositions: int = 0
    nb_masquees: int = 0
    compteurs_par_genre: dict[str, int] = Field(default_factory=dict)
    propositions: list[PropositionChangementEdrOut] = Field(default_factory=list)
    rattachees: list[MachineRattacheeEdrOut] = Field(default_factory=list)


class VuParEdrOut(BaseModel):
    source_active: bool
    vu: bool = False
    source_injoignable: bool = False
    avertissement: Optional[str] = None
    source_nom: Optional[str] = None
    derniere_lecture_le: Optional[str] = None
    nom_hote: Optional[str] = None
    numero_serie: Optional[str] = None
    os_nom: Optional[str] = None
    os_type: Optional[str] = None
    os_version: Optional[str] = None
    derniere_vue_le: Optional[str] = None


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=None).isoformat() + "Z"


def _est_mobile(texte: str) -> bool:
    return any(m in texte for m in _MOTS_MOBILE) or bool(_RE_IOS.search(texte))


def determiner_categorie(os_type: str | None, os_nom: str | None) -> CategorieMachine:
    """Classe une machine (poste, serveur, mobile, a_classer) a partir d'os_type puis os_nom."""
    t = (os_type or "").strip().lower()
    if t:
        if _est_mobile(t):
            return "mobile"
        if any(m in t for m in _MOTS_SERVEUR):
            return "serveur"
        if any(m in t for m in _MOTS_POSTE_TYPE):
            return "poste"
    n = (os_nom or "").strip().lower()
    if n:
        if _est_mobile(n):
            return "mobile"
        if any(m in n for m in _MOTS_SERVEUR):
            return "serveur"
        if any(m in n for m in _MOTS_POSTE_NOM):
            return "poste"
    return "a_classer"


def calculer_empreinte_proposition(
    *,
    genre: str,
    id_edr: str,
    asset_id: int | None,
    avant: str | None,
    apres: str | None,
    etat: str | None,
    candidats_asset_ids: list[int],
    numero_serie_norm: str | None = None,
    categorie: str | None = None,
) -> str:
    """Empreinte SHA-256 deterministe de la valeur proposee (utilisee par Ignorer / Plus tard)."""
    payload: list[object] = [
        genre,
        id_edr.casefold(),
        asset_id,
        avant,
        apres,
        etat,
        sorted(candidats_asset_ids),
    ]
    # L'acceptation d'une nouvelle machine ecrit la serie et applique la regle mobile selon la categorie.
    if genre == "nouvelle_machine":
        payload.extend([numero_serie_norm, categorie])
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode("utf-8")).hexdigest()


def calculer_empreinte_acceptation(
    *,
    empreinte: str,
    numero_serie_norm: str | None = None,
    fiche_etat: object = None,
) -> str:
    """Empreinte SHA-256 d'acceptation (409) : ajoute l'etat de la fiche et la serie de la machine."""
    payload: list[object] = [empreinte, numero_serie_norm, fiche_etat]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode("utf-8")).hexdigest()


def _etat_sources_changements(
    session: Session,
    mode_actif: str,
) -> tuple[list[EdrSource], bool, datetime | None]:
    sources = list(
        session.exec(
            select(EdrSource).where(EdrSource.mode == mode_actif).order_by(EdrSource.id)
        ).all()
    )
    injoignable = any(s.dernier_statut == "erreur" for s in sources)
    lectures = [s.derniere_lecture_le for s in sources if s.derniere_lecture_le is not None]
    derniere_lec = max(lectures) if lectures else None
    if mode_actif == "api":
        brut_api = edr_sync._lire_etat_brut(session)
        if brut_api.get("dernier_statut") == "erreur":
            injoignable = True
        if derniere_lec is None:
            derniere_lec = edr_sync._parser_iso_utc(brut_api.get("derniere_lecture_le"))
    return sources, injoignable, derniere_lec


def _verifier_decision(
    decisions: dict[tuple[int, str, str], EdrDecision],
    source_id: int,
    id_edr: str,
    genre: str,
    empreinte: str,
    maintenant: datetime,
) -> tuple[bool, Literal["ignore", "plus_tard"] | None, str | None]:
    dec = decisions.get((source_id, id_edr.casefold(), genre))
    if dec is None or dec.empreinte != empreinte:
        return False, None, None
    if dec.decision == "ignore":
        return True, "ignore", None
    if dec.decision == "plus_tard" and dec.jusqu_au is not None and dec.jusqu_au > maintenant:
        return True, "plus_tard", _iso_utc(dec.jusqu_au)
    return False, None, None


def calculer_changements(
    session: Session,
    scope: Scope,
    *,
    maintenant: datetime | None = None,
    genre_filtre: GenreChangement | None = None,
    categorie_filtre: CategorieMachine | None = None,
    inclure_masquees: bool = False,
    genres_permis: frozenset[str] | None = None,
) -> ChangementsEdrOut:
    """Calcule en lecture seule les propositions de changements EDR sans modifier aucune table."""
    ref_maintenant = maintenant or utcnow()
    reglages = edr_socle.lire_reglages(session)
    actif = bool(reglages["actif"])
    mode_actif = str(reglages["mode"])
    seuil_jours = int(reglages["seuil_obsolescence_jours"])

    if not actif:
        return ChangementsEdrOut(
            source_active=False,
            mode_actif=mode_actif,
            seuil_obsolescence_jours=seuil_jours,
        )

    sources, source_injoignable, derniere_lecture = _etat_sources_changements(session, mode_actif)
    sources_par_id = {int(s.id): s for s in sources if s.id is not None}
    if not sources_par_id:
        return ChangementsEdrOut(
            source_active=True,
            mode_actif=mode_actif,
            source_injoignable=source_injoignable,
            avertissement=AVERTISSEMENT_INJOIGNABLE if source_injoignable else None,
            derniere_lecture_le=_iso_utc(derniere_lecture),
            seuil_obsolescence_jours=seuil_jours,
        )

    # Inventaire Kikan complet (reformes compris pour serie et suivi ; nom limite aux non reformes)
    assets = list(session.exec(select(Asset)).all())
    assets_par_id: dict[int, Asset] = {}
    assets_par_serie: dict[str, list[Asset]] = {}
    assets_par_nom: dict[str, list[tuple[Asset, str | None]]] = {}
    for a in assets:
        if a.id is None:
            continue
        aid = int(a.id)
        assets_par_id[aid] = a
        sn = edr_moteur.normaliser_numero_serie(a.numero_serie)
        if sn:
            assets_par_serie.setdefault(sn, []).append(a)
        if a.statut != AssetStatus.reforme:
            decomp = edr_moteur._decomposer_nom_hote(a.identifiant_interne)
            if decomp is not None:
                court, dom = decomp
                assets_par_nom.setdefault(court, []).append((a, dom))

    # Machines virtuelles actives pour distinguer les VM probables
    vms = session.exec(
        select(MachineVirtuelle.nom, MachineVirtuelle.uuid_materiel).where(
            col(MachineVirtuelle.disparue_le).is_(None)
        )
    ).all()
    vm_noms: set[str] = set()
    vm_uuids: set[str] = set()
    for vm_nom, vm_uuid in vms:
        d = edr_moteur._decomposer_nom_hote(vm_nom)
        if d is not None:
            vm_noms.add(d[0])
        uu = edr_moteur.normaliser_uuid(vm_uuid)
        if uu:
            vm_uuids.add(uu)

    source_ids = sorted(sources_par_id.keys())
    toutes_machines = list(
        session.exec(
            select(EdrMachine)
            .where(col(EdrMachine.source_id).in_(source_ids))
            .order_by(EdrMachine.source_id, EdrMachine.id)
        ).all()
    )
    machines = [m for m in toutes_machines if m.disparue_le is None]
    machines_disparues = [m for m in toutes_machines if m.disparue_le is not None]
    suivis_rows = session.exec(
        select(EdrSuivi).where(col(EdrSuivi.source_id).in_(source_ids))
    ).all()
    suivis: dict[tuple[int, str], EdrSuivi] = {
        (int(sv.source_id), sv.id_edr.casefold()): sv for sv in suivis_rows
    }
    decisions_rows = session.exec(
        select(EdrDecision).where(col(EdrDecision.source_id).in_(source_ids))
    ).all()
    decisions: dict[tuple[int, str, str], EdrDecision] = {
        (int(d.source_id), d.id_edr.casefold(), d.genre): d for d in decisions_rows
    }

    edr_par_serie: dict[str, list[EdrMachine]] = {}
    for m in machines:
        sn = edr_moteur.normaliser_numero_serie(m.numero_serie)
        if sn:
            edr_par_serie.setdefault(sn, []).append(m)

    types_actifs_par_id: dict[int, str] = {
        int(tid): nom
        for tid, nom in session.exec(
            select(AssetType.id, AssetType.nom).where(AssetType.actif == True)  # noqa: E712
        ).all()
        if tid is not None and nom
    }

    propositions_brutes: list[PropositionChangementEdrOut] = []
    rattachees_brutes: list[MachineRattacheeEdrOut] = []
    seuil_delta = timedelta(days=seuil_jours)

    def _ajouter_proposition(
        m: EdrMachine,
        cat: CategorieMachine,
        genre: GenreChangement,
        *,
        etat: EtatNouvelle | None = None,
        a_part: bool = False,
        groupable: bool = False,
        preselectionnable: bool = False,
        asset_id: int | None = None,
        candidats_asset_ids: list[int] | None = None,
        avant: str | None = None,
        apres: str | None = None,
        jours_absence: int | None = None,
        asset_statut: str | None = None,
        attributaire_actuel_id: int | None = None,
        attributaire_actuel_nom: str | None = None,
        utilisateur_reconnu_id: int | None = None,
        utilisateur_reconnu_nom: str | None = None,
        jours_observation: int | None = None,
        fiche_etat: object = None,
    ) -> None:
        cands = sorted(set(candidats_asset_ids or []))
        serie_norm_m = edr_moteur.normaliser_numero_serie(m.numero_serie)
        emp = calculer_empreinte_proposition(
            genre=genre,
            id_edr=m.id_edr,
            asset_id=asset_id,
            avant=avant,
            apres=apres,
            etat=etat,
            candidats_asset_ids=cands,
            numero_serie_norm=serie_norm_m,
            categorie=cat,
        )
        emp_acc = calculer_empreinte_acceptation(
            empreinte=emp,
            numero_serie_norm=serie_norm_m,
            fiche_etat=fiche_etat,
        )
        masquee, dec_val, jusqu_au = _verifier_decision(
            decisions, int(m.source_id), m.id_edr, genre, emp, ref_maintenant
        )
        identifiant_actuel = (
            assets_par_id[asset_id].identifiant_interne
            if asset_id is not None and asset_id in assets_par_id
            else None
        )
        type_propose = (
            types_actifs_par_id.get(m.type_propose_id)
            if genre == "nouvelle_machine" and m.type_propose_id is not None
            else None
        )
        propositions_brutes.append(
            PropositionChangementEdrOut(
                source_id=int(m.source_id),
                machine_edr_id=int(m.id),
                id_edr=m.id_edr,
                genre=genre,
                empreinte=emp,
                empreinte_acceptation=emp_acc,
                nom_hote=m.nom_hote,
                numero_serie=m.numero_serie,
                os_nom=m.os_nom,
                os_type=m.os_type,
                os_version=m.os_version,
                type_propose=type_propose,
                categorie=cat,
                etat=etat,
                a_part=a_part,
                groupable=groupable,
                preselectionnable=preselectionnable,
                asset_id=asset_id,
                identifiant_interne_actuel=identifiant_actuel,
                candidats_asset_ids=cands,
                avant=avant,
                apres=apres,
                derniere_vue_le=_iso_utc(m.derniere_vue_le),
                jours_absence=jours_absence,
                asset_statut=asset_statut,
                attributaire_actuel_id=attributaire_actuel_id,
                attributaire_actuel_nom=attributaire_actuel_nom,
                utilisateur_reconnu_id=utilisateur_reconnu_id,
                utilisateur_reconnu_nom=utilisateur_reconnu_nom,
                jours_observation=jours_observation,
                masquee=masquee,
                decision=dec_val,
                jusqu_au=jusqu_au,
            )
        )

    suivre_user = bool(reglages.get("suivre_dernier_utilisateur", False))
    seuil_user_delta = timedelta(days=int(reglages.get("seuil_dernier_utilisateur_jours", 7)))
    cons_user_delta = timedelta(days=int(reglages.get("conservation_dernier_utilisateur_jours", 30)))
    attributaire_par_asset: dict[int, int] = {}
    salaries_par_id: dict[int, User] = {}
    if suivre_user:
        for aid_det, uid_det in session.exec(
            select(AssignmentAsset.asset_id, Assignment.user_id)
            .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
            .join(Asset, Asset.id == AssignmentAsset.asset_id)
            .where(
                Assignment.statut == "en_cours",
                Asset.statut == AssetStatus.affecte,
                col(AssignmentAsset.date_retour).is_(None),
            )
        ).all():
            if aid_det is not None and uid_det is not None:
                attributaire_par_asset[int(aid_det)] = int(uid_det)
        user_ids_utiles: set[int] = set(attributaire_par_asset.values())
        for sv_u in suivis.values():
            if sv_u.dernier_utilisateur_id is not None:
                user_ids_utiles.add(int(sv_u.dernier_utilisateur_id))
        if user_ids_utiles:
            for u_obj in session.exec(select(User).where(col(User.id).in_(sorted(user_ids_utiles)))).all():
                if u_obj.id is not None:
                    salaries_par_id[int(u_obj.id)] = u_obj

    def _verifier_utilisateur_different(m: EdrMachine, cat: CategorieMachine, asset: Asset, sv: EdrSuivi | None) -> None:
        if not suivre_user or sv is None or asset.id is None:
            return
        if sv.dernier_utilisateur_id is None:
            return
        prem = sv.dernier_utilisateur_premiere_vue_le
        dern = sv.dernier_utilisateur_derniere_vue_le
        if prem is None or dern is None or dern <= prem:
            return
        duree_obs = dern - prem
        if duree_obs < seuil_user_delta:
            return
        if (ref_maintenant - dern) > cons_user_delta:
            return
        reconnu = salaries_par_id.get(int(sv.dernier_utilisateur_id))
        if reconnu is None or reconnu.statut != "actif":
            return
        if not scope.allows(reconnu.entite_id):
            return
        aid = int(asset.id)
        attr_id = attributaire_par_asset.get(aid)
        if not edr_import._statut_materiel_admissible_dernier_utilisateur(asset.statut, attr_id):
            return
        if attr_id == int(reconnu.id):
            return
        attr_obj = salaries_par_id.get(attr_id) if attr_id is not None else None
        if attr_id is not None and (attr_obj is None or not scope.allows(attr_obj.entite_id)):
            return
        attr_nom = f"{attr_obj.prenom} {attr_obj.nom}".strip() if attr_obj is not None else None
        reconnu_nom = f"{reconnu.prenom} {reconnu.nom}".strip()
        statut_str = asset.statut.value if isinstance(asset.statut, AssetStatus) else str(asset.statut)
        _ajouter_proposition(
            m,
            cat,
            "utilisateur_different",
            groupable=False,
            preselectionnable=False,
            asset_id=aid,
            avant=str(attr_id) if attr_id is not None else "",
            apres=str(reconnu.id),
            asset_statut=statut_str,
            attributaire_actuel_id=attr_id,
            attributaire_actuel_nom=attr_nom,
            utilisateur_reconnu_id=int(reconnu.id),
            utilisateur_reconnu_nom=reconnu_nom,
            jours_observation=duree_obs.days,
        )

    def _verifier_plus_vue(m: EdrMachine, cat: CategorieMachine, asset_id: int) -> None:
        src = sources_par_id[int(m.source_id)]
        # Toujours mesurer l'absence par rapport a la derniere lecture de la source
        # (evite de fausses "Plus vue" en panne, en statut a_confirmer ou sur un CSV ancien).
        date_ref = src.derniere_lecture_le
        if date_ref is None or m.derniere_vue_le is None:
            return
        ecart = date_ref - m.derniere_vue_le
        if ecart > seuil_delta:
            _ajouter_proposition(
                m,
                cat,
                "plus_vue",
                groupable=False,
                preselectionnable=False,
                asset_id=asset_id,
                avant=_iso_utc(m.derniere_vue_le),
                jours_absence=ecart.days,
            )

    for m in machines:
        if m.id is None:
            continue
        cat = determiner_categorie(m.os_type, m.os_nom)
        serie_norm = edr_moteur.normaliser_numero_serie(m.numero_serie)
        sv = suivis.get((int(m.source_id), m.id_edr.casefold()))

        if sv is not None and sv.asset_id is not None and sv.asset_id in assets_par_id:
            asset = assets_par_id[sv.asset_id]
            aid = int(asset.id)
            rattachees_brutes.append(
                MachineRattacheeEdrOut(
                    source_id=int(m.source_id),
                    machine_edr_id=int(m.id),
                    id_edr=m.id_edr,
                    asset_id=aid,
                    mode_rattachement="suivi",
                )
            )
            if asset.statut == AssetStatus.reforme:
                continue
            # Nom change (jamais pour les mobiles : leur nom d'hote peut contenir un nom de personne)
            if cat != "mobile" and sv.nom_reference:
                nom_actuel = edr_moteur.normaliser_nom_hote(m.nom_hote) or m.nom_hote.strip().lower()
                nom_ref = edr_moteur.normaliser_nom_hote(sv.nom_reference) or sv.nom_reference.strip().lower()
                if nom_actuel != nom_ref:
                    _ajouter_proposition(
                        m,
                        cat,
                        "nom_change",
                        groupable=True,
                        preselectionnable=True,
                        asset_id=aid,
                        avant=sv.nom_reference,
                        apres=m.nom_hote,
                        fiche_etat=[asset.identifiant_interne, asset.numero_serie],
                    )
            # Serie apparue ou changee
            asset_serie_norm = edr_moteur.normaliser_numero_serie(asset.numero_serie)
            if serie_norm and serie_norm != asset_serie_norm:
                _ajouter_proposition(
                    m,
                    cat,
                    "serie_changee",
                    groupable=False,
                    preselectionnable=False,
                    asset_id=aid,
                    avant=asset.numero_serie,
                    apres=m.numero_serie,
                    fiche_etat=[asset.identifiant_interne, asset.numero_serie],
                )
            _verifier_plus_vue(m, cat, aid)
            _verifier_utilisateur_different(m, cat, asset, sv)
            continue

        # Conflit : deux machines EDR actives portent la meme serie
        if serie_norm and len(edr_par_serie.get(serie_norm, ())) > 1:
            cands_assets = [a for a in assets_par_serie.get(serie_norm, ()) if a.id is not None]
            cands = [int(a.id) for a in cands_assets]
            _ajouter_proposition(
                m,
                cat,
                "serie_double",
                groupable=False,
                preselectionnable=False,
                candidats_asset_ids=cands,
                apres=m.numero_serie,
                fiche_etat=[(int(a.id), a.identifiant_interne, a.numero_serie) for a in sorted(cands_assets, key=lambda x: int(x.id))],
            )
            continue

        # Rapprochement par serie
        if serie_norm and serie_norm in assets_par_serie:
            cands = assets_par_serie[serie_norm]
            if len(cands) == 1 and cands[0].id is not None:
                asset = cands[0]
                aid = int(asset.id)
                rattachees_brutes.append(
                    MachineRattacheeEdrOut(
                        source_id=int(m.source_id),
                        machine_edr_id=int(m.id),
                        id_edr=m.id_edr,
                        asset_id=aid,
                        mode_rattachement="serie_unique",
                    )
                )
                if asset.statut != AssetStatus.reforme:
                    _verifier_plus_vue(m, cat, aid)
                continue
            cands_assets = [a for a in cands if a.id is not None]
            _ajouter_proposition(
                m,
                cat,
                "serie_double",
                groupable=False,
                preselectionnable=False,
                candidats_asset_ids=[int(a.id) for a in cands_assets],
                apres=m.numero_serie,
                fiche_etat=[(int(a.id), a.identifiant_interne, a.numero_serie) for a in sorted(cands_assets, key=lambda x: int(x.id))],
            )
            continue

        # Rapprochement par nom d'hote seul -> rattachement a confirmer (jamais automatique)
        decomp = edr_moteur._decomposer_nom_hote(m.nom_hote)
        compatibles: list[Asset] = []
        if decomp is not None:
            court_m, domaine_m = decomp
            compatibles = [
                a
                for a, dom_a in assets_par_nom.get(court_m, ())
                if domaine_m is None or dom_a is None or dom_a == domaine_m
            ]
        if compatibles:
            cands_assets = [a for a in compatibles if a.id is not None]
            cands_ids = [int(a.id) for a in cands_assets]
            _ajouter_proposition(
                m,
                cat,
                "rattachement",
                groupable=False,
                preselectionnable=False,
                asset_id=cands_ids[0] if len(cands_ids) == 1 else None,
                candidats_asset_ids=cands_ids,
                apres=m.nom_hote,
                fiche_etat=[(int(a.id), a.identifiant_interne, a.numero_serie) for a in sorted(cands_assets, key=lambda x: int(x.id))],
            )
            continue

        # Absente de Kikan -> Nouvelle machine
        est_vm = (decomp is not None and decomp[0] in vm_noms) or (
            (uu := edr_moteur.normaliser_uuid(m.uuid_materiel)) is not None and uu in vm_uuids
        )
        if cat == "mobile" and serie_norm is None:
            etat: EtatNouvelle = "sans_serie"
            presel = False
            a_part = True
        elif serie_norm is None:
            etat = "sans_serie"
            presel = False
            a_part = False
        elif est_vm:
            etat = "vm"
            presel = False
            a_part = False
        elif cat == "serveur":
            etat = "serveur"
            presel = False
            a_part = False
        elif cat == "a_classer":
            etat = "a_classer"
            presel = False
            a_part = False
        else:
            etat = "absente"
            presel = True
            a_part = False

        _ajouter_proposition(
            m,
            cat,
            "nouvelle_machine",
            etat=etat,
            a_part=a_part,
            groupable=True,
            preselectionnable=presel,
            apres=m.nom_hote,
        )

    # Machines disparues de l'EDR : au plus une "Plus vue" par fiche (la plus recemment vue),
    # si rattachee et sans machine active sur la fiche
    actifs_rattaches_asset_ids = {r.asset_id for r in rattachees_brutes}
    disparues_par_asset: dict[int, EdrMachine] = {}
    for m in machines_disparues:
        if m.id is None:
            continue
        sv = suivis.get((int(m.source_id), m.id_edr.casefold()))
        asset_cible: Asset | None = None
        if sv is not None and sv.asset_id is not None and sv.asset_id in assets_par_id:
            asset_cible = assets_par_id[sv.asset_id]
        else:
            serie_norm = edr_moteur.normaliser_numero_serie(m.numero_serie)
            if serie_norm and serie_norm in assets_par_serie:
                cands = assets_par_serie[serie_norm]
                if len(cands) == 1:
                    asset_cible = cands[0]
        if asset_cible is None or asset_cible.id is None:
            continue
        if asset_cible.statut == AssetStatus.reforme:
            continue
        aid = int(asset_cible.id)
        if aid in actifs_rattaches_asset_ids:
            continue
        prec = disparues_par_asset.get(aid)
        if prec is None or (
            m.derniere_vue_le is not None,
            m.derniere_vue_le or datetime.min,
            int(m.id),
        ) > (
            prec.derniere_vue_le is not None,
            prec.derniere_vue_le or datetime.min,
            int(prec.id),
        ):
            disparues_par_asset[aid] = m

    for aid, m in disparues_par_asset.items():
        cat = determiner_categorie(m.os_type, m.os_nom)
        _verifier_plus_vue(m, cat, aid)

    # Filtrage par portee d'entite AVANT tout total ou reponse
    if scope.globale:
        propositions_scope = propositions_brutes
        rattachees_scope = rattachees_brutes
    else:
        propositions_scope = [
            p
            for p in propositions_brutes
            if (
                p.asset_id is not None
                and p.asset_id in assets_par_id
                and scope.allows(assets_par_id[p.asset_id].entite_id)
            )
            or (
                p.asset_id is None
                and bool(p.candidats_asset_ids)
                and all(
                    cid in assets_par_id and scope.allows(assets_par_id[cid].entite_id)
                    for cid in p.candidats_asset_ids
                )
            )
        ]
        rattachees_scope = [
            r
            for r in rattachees_brutes
            if r.asset_id in assets_par_id and scope.allows(assets_par_id[r.asset_id].entite_id)
        ]

    # Avant tout total : un appelant a liste fermee ne doit pas meme compter les autres genres
    if genres_permis is not None:
        propositions_scope = [p for p in propositions_scope if p.genre in genres_permis]

    nb_masquees = sum(1 for p in propositions_scope if p.masquee)
    visibles = [p for p in propositions_scope if inclure_masquees or not p.masquee]

    if genre_filtre is not None:
        visibles = [p for p in visibles if p.genre == genre_filtre]
    if categorie_filtre is not None:
        visibles = [p for p in visibles if p.categorie == categorie_filtre]

    compteurs: dict[str, int] = {}
    for p in visibles:
        compteurs[p.genre] = compteurs.get(p.genre, 0) + 1

    return ChangementsEdrOut(
        source_active=True,
        mode_actif=mode_actif,
        source_injoignable=source_injoignable,
        avertissement=AVERTISSEMENT_INJOIGNABLE if source_injoignable else None,
        derniere_lecture_le=_iso_utc(derniere_lecture),
        seuil_obsolescence_jours=seuil_jours,
        total_propositions=len(visibles),
        nb_masquees=nb_masquees,
        compteurs_par_genre=compteurs,
        propositions=visibles,
        rattachees=rattachees_scope,
    )


def vu_par_edr(session: Session, asset_id: int, scope: Scope) -> VuParEdrOut:
    """Renvoie l'encart en lecture seule 'Vu par l'EDR' pour une fiche de materiel (404 hors portee)."""
    asset = session.get(Asset, asset_id)
    if asset is None or not scope.allows(asset.entite_id):
        raise HTTPException(404, "Not Found")

    reglages = edr_socle.lire_reglages(session)
    if not bool(reglages["actif"]):
        return VuParEdrOut(source_active=False, vu=False)

    mode_actif = str(reglages["mode"])
    sources, source_injoignable, derniere_lecture = _etat_sources_changements(session, mode_actif)
    sources_par_id = {int(s.id): s for s in sources if s.id is not None}
    if not sources_par_id:
        return VuParEdrOut(
            source_active=True,
            vu=False,
            source_injoignable=source_injoignable,
            avertissement=AVERTISSEMENT_INJOIGNABLE if source_injoignable else None,
            derniere_lecture_le=_iso_utc(derniere_lecture),
        )

    source_ids = sorted(sources_par_id.keys())
    machine: EdrMachine | None = None

    # 1. Recherche via edr_suivi
    suivi = session.exec(
        select(EdrSuivi)
        .where(EdrSuivi.asset_id == asset.id, col(EdrSuivi.source_id).in_(source_ids))
        .order_by(EdrSuivi.id)
    ).first()
    if suivi is not None:
        machine = session.exec(
            select(EdrMachine).where(
                EdrMachine.source_id == suivi.source_id,
                EdrMachine.id_edr == suivi.id_edr,
                col(EdrMachine.disparue_le).is_(None),
            )
        ).first()

    # 2. Repli : correspondance unique par numero de serie (cote fiches et cote machines)
    if machine is None:
        serie_norm = edr_moteur.normaliser_numero_serie(asset.numero_serie)
        if serie_norm:
            autre_fiche = any(
                edr_moteur.normaliser_numero_serie(sn) == serie_norm
                for sn in session.exec(
                    select(Asset.numero_serie).where(
                        col(Asset.id) != asset.id,
                        col(Asset.numero_serie).is_not(None),
                    )
                ).all()
            )
            if not autre_fiche:
                candidates = [
                    m
                    for m in session.exec(
                        select(EdrMachine).where(
                            col(EdrMachine.source_id).in_(source_ids),
                            col(EdrMachine.disparue_le).is_(None),
                            col(EdrMachine.numero_serie).is_not(None),
                        )
                    ).all()
                    if edr_moteur.normaliser_numero_serie(m.numero_serie) == serie_norm
                ]
                if len(candidates) == 1:
                    machine = candidates[0]

    if machine is None:
        return VuParEdrOut(
            source_active=True,
            vu=False,
            source_injoignable=source_injoignable,
            avertissement=AVERTISSEMENT_INJOIGNABLE if source_injoignable else None,
            derniere_lecture_le=_iso_utc(derniere_lecture),
        )

    src = sources_par_id[int(machine.source_id)]
    return VuParEdrOut(
        source_active=True,
        vu=True,
        source_injoignable=source_injoignable or src.dernier_statut == "erreur",
        avertissement=AVERTISSEMENT_INJOIGNABLE if (source_injoignable or src.dernier_statut == "erreur") else None,
        source_nom=src.nom,
        derniere_lecture_le=_iso_utc(src.derniere_lecture_le or derniere_lecture),
        nom_hote=machine.nom_hote,
        numero_serie=machine.numero_serie,
        os_nom=machine.os_nom,
        os_type=machine.os_type,
        os_version=machine.os_version,
        derniere_vue_le=_iso_utc(machine.derniere_vue_le),
    )


# --- Gestes (PR 2/10 : Accepter nouvelles machines, Ignorer, Plus tard, Retablir) ---

class LigneAcceptationEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: StrictInt = Field(ge=1, le=2_147_483_647)
    id_edr: str = Field(min_length=1, max_length=120)
    genre: str = Field(min_length=1, max_length=32)
    empreinte: str = Field(min_length=64, max_length=64)
    type: Optional[str] = Field(default=None, max_length=100)
    entite_id: Optional[StrictInt] = Field(default=None, ge=1, le=2_147_483_647)
    asset_id: Optional[StrictInt] = Field(default=None, ge=1, le=2_147_483_647)


class AccepterChangementsEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lignes: list[LigneAcceptationEdrIn] = Field(min_length=1)
    type_defaut: Optional[str] = Field(default=None, max_length=100)
    entite_id_defaut: Optional[StrictInt] = Field(default=None, ge=1, le=2_147_483_647)
    completer_marque_modele: bool = False


class ResultatAcceptationEdrOut(BaseModel):
    source_id: int
    id_edr: str
    genre: str
    statut: Literal["cree", "applique", "conflit"]
    asset_id: Optional[int] = None
    identifiant_interne: Optional[str] = None
    marque: Optional[str] = None
    modele: Optional[str] = None
    message: Optional[str] = None
    proposition_actuelle: Optional[PropositionChangementEdrOut] = None


class BilanAcceptationEdrOut(BaseModel):
    nb_crees: int
    nb_appliques: int = 0
    nb_conflits: int
    resultats: list[ResultatAcceptationEdrOut]


class LigneDecisionEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: StrictInt = Field(ge=1, le=2_147_483_647)
    id_edr: str = Field(min_length=1, max_length=120)
    genre: str = Field(min_length=1, max_length=32)
    empreinte: str = Field(min_length=64, max_length=64)


class DecisionChangementsEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lignes: list[LigneDecisionEdrIn] = Field(min_length=1)
    jours: Optional[StrictInt] = Field(
        default=None,
        ge=edr_socle.DELAI_PLUS_TARD_MIN,
        le=edr_socle.DELAI_PLUS_TARD_MAX,
    )


class DecisionEdrOut(BaseModel):
    id: int
    source_id: int
    id_edr: str
    genre: str
    empreinte: str
    decision: Literal["ignore", "plus_tard"]
    jusqu_au: Optional[str] = None
    decide_le: str
    active: bool
    asset_id: Optional[int] = None


class RetablirDecisionsEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[StrictInt] = Field(min_length=1)


class RetablirDecisionsEdrOut(BaseModel):
    nb_retablies: int


_MAX_DETAIL_AUDIT_DECISIONS = 500


def _detail_audit_decisions(
    prefixe: str,
    paires: list[tuple[int, int | None]],
    *,
    delai_jours: int | None = None,
) -> str:
    """Resume borne d'une action sur des decisions EDR (identifiants techniques uniquement, sans nom d'hote)."""
    entete = f"{prefixe} : {len(paires)}"
    if delai_jours is not None:
        entete += f" ; delai_jours : {delai_jours}"
    items = [
        f"decision={dec_id}(asset={aid})" if aid is not None else f"decision={dec_id}"
        for dec_id, aid in paires
    ]
    if not items:
        return entete
    base = entete + " ; "
    retenus: list[str] = []
    longueur = len(base)
    for idx, item in enumerate(items):
        restants = len(items) - idx - 1
        suffixe = f" (+{restants} autres)" if restants > 0 else ""
        ajout = (", " if retenus else "") + item
        if longueur + len(ajout) + len(suffixe) > _MAX_DETAIL_AUDIT_DECISIONS:
            restants_total = len(items) - idx
            if retenus:
                return base + ", ".join(retenus) + f" (+{restants_total} autres)"
            return (base + item)[: _MAX_DETAIL_AUDIT_DECISIONS - 3] + "..."
        retenus.append(item)
        longueur += len(ajout)
    return base + ", ".join(retenus)


def _detail_audit_creation_materiel(asset: Asset) -> str:
    """Trace technique avant/apres d'une creation depuis l'EDR (sans nom de personne ni nom d'hote mobile)."""
    morceaux = [
        "genre=nouvelle_machine",
        f"type: None -> {asset.type}",
        f"entite_id: None -> {asset.entite_id}",
    ]
    if asset.marque:
        morceaux.append(f"marque: None -> {asset.marque}")
    if asset.modele:
        morceaux.append(f"modele: None -> {asset.modele}")
    if asset.numero_serie:
        morceaux.append(f"numero_serie: None -> {asset.numero_serie}")
    if asset.identifiant_interne:
        morceaux.append(f"identifiant_interne: None -> {asset.identifiant_interne}")
    return " ; ".join(morceaux)


def _lire_marque_modele_edr(
    reglages: dict,
    ids_endpoints: list[str],
    *,
    ssl_context=None,
    connecteur=None,
) -> dict[str, adaptateur_edr.MarqueModeleEdr]:
    """Appelle GET /nebula/v1/endpoints/{id}/assets hors verrou SQL avec toutes les protections ClientHttpEdr."""
    url_api, cid, csec, acc = edr_sync._verifier_prerequis_config(reglages)
    conn = connecteur or adaptateur_edr.ConnecteurOAuthCurseur()
    client = edr_sync.ClientHttpEdr(
        url_api,
        liste_blanche=conn.liste_blanche,
        motifs_liste_blanche=conn.motifs_liste_blanche,
        duree_max_sec=DUREE_MAX_LECTURE_MARQUE_MODELE_SEC,
        ssl_context=ssl_context,
    )
    return conn.lire_marque_modele(
        client,
        client_id=cid,
        client_secret=csec,
        account_id=acc,
        ids_endpoints=ids_endpoints,
    )


_CONTRAINTES_UNICITE_ASSET: dict[str, str] = {
    "uq_assets_numero_serie_lower": "Numéro de série déjà utilisé par une fiche existante.",
    "uq_assets_identifiant_interne_lower": "Identifiant interne déjà utilisé par une fiche existante.",
}


def _message_conflit_unicite_asset(exc: IntegrityError) -> str | None:
    """Motif de conflit pour les seules contraintes d'unicite serie / identifiant interne d'Asset ; None sinon."""
    orig = exc.orig
    pgcode = getattr(orig, "pgcode", None)
    if pgcode is not None:
        if pgcode != "23505":
            return None
        contrainte = getattr(getattr(orig, "diag", None), "constraint_name", None)
        return _CONTRAINTES_UNICITE_ASSET.get(contrainte) if contrainte else None
    msg = str(orig or exc).lower()
    if "unique constraint failed" in msg:
        for nom, texte in _CONTRAINTES_UNICITE_ASSET.items():
            if nom in msg:
                return texte
        if "assets.numero_serie" in msg:
            return _CONTRAINTES_UNICITE_ASSET["uq_assets_numero_serie_lower"]
        if "assets.identifiant_interne" in msg:
            return _CONTRAINTES_UNICITE_ASSET["uq_assets_identifiant_interne_lower"]
    return None


def _upsert_suivi_edr(
    session: Session,
    machine: EdrMachine,
    *,
    asset_id: int,
    categorie: str,
    ref_now: datetime,
    forcer_nom_ref: bool = False,
    forcer_serie_ref: bool = False,
) -> None:
    """Cree ou met a jour edr_suivi dans la meme transaction (jamais de nom_reference sur un mobile)."""
    nom_ref = None if categorie == "mobile" else machine.nom_hote
    suivi = session.exec(
        select(EdrSuivi).where(
            EdrSuivi.source_id == machine.source_id,
            func.lower(EdrSuivi.id_edr) == machine.id_edr.casefold(),
        )
    ).first()
    if suivi is None:
        suivi = EdrSuivi(
            source_id=int(machine.source_id),
            id_edr=machine.id_edr,
            asset_id=asset_id,
            nom_reference=nom_ref,
            serie_reference=machine.numero_serie,
            rattache_le=ref_now,
            derniere_vue_edr_le=machine.derniere_vue_le,
            cree_le=ref_now,
            maj_le=ref_now,
        )
    else:
        nouveau_rattachement = suivi.asset_id is None or suivi.asset_id != asset_id
        suivi.asset_id = asset_id
        if nouveau_rattachement:
            suivi.nom_reference = nom_ref
            suivi.serie_reference = machine.numero_serie
            suivi.rattache_le = ref_now
        else:
            if categorie == "mobile":
                suivi.nom_reference = None
            elif forcer_nom_ref or (not suivi.nom_reference and nom_ref):
                suivi.nom_reference = nom_ref
            if forcer_serie_ref or (not suivi.serie_reference and machine.numero_serie):
                suivi.serie_reference = machine.numero_serie
        suivi.derniere_vue_edr_le = machine.derniere_vue_le
        suivi.maj_le = ref_now
    session.add(suivi)


def _supprimer_decision_genre(session: Session, machine: EdrMachine, genre: str) -> None:
    session.exec(
        delete(EdrDecision).where(
            EdrDecision.source_id == machine.source_id,
            func.lower(EdrDecision.id_edr) == machine.id_edr.casefold(),
            EdrDecision.genre == genre,
        )
    )


def _proposition_actuelle_pour_ligne(
    source_id: int,
    id_edr_fold: str,
    genre: str,
    props_par_cle: dict[tuple[int, str, str], PropositionChangementEdrOut],
    props_par_machine: dict[tuple[int, str], list[PropositionChangementEdrOut]],
) -> PropositionChangementEdrOut | None:
    """Retourne la proposition actuelle du meme genre si elle existe, sinon l'unique proposition de la machine."""
    exacte = props_par_cle.get((source_id, id_edr_fold, genre))
    if exacte is not None:
        return exacte
    autres = props_par_machine.get((source_id, id_edr_fold), [])
    return autres[0] if len(autres) == 1 else None


def accepter_changements(
    session: Session,
    demande: AccepterChangementsEdrIn,
    scope: Scope,
    *,
    acteur: str,
    account_id: int,
    ip: str | None = None,
    maintenant: datetime | None = None,
) -> tuple[int, BilanAcceptationEdrOut]:
    """Accepte des changements EDR sous verrou, avec recalcul d'empreinte et bilan ligne par ligne.

    Genres acceptables :
    - 'nouvelle_machine' et 'nom_change' : a l'unite ou en lot (200 lignes au plus).
    - 'serie_changee', 'rattachement', 'serie_double' : a l'unite seulement (lot > 1 -> 422).
    Tout autre genre ou conflit au recalcul en lot renvoie 422 sans rien ecrire.
    Une fiche ou valeur modifiee depuis l'affichage renvoie 409 (rien d'ecrit pour la ligne).
    """
    ref_now = maintenant or utcnow()
    if len(demande.lignes) > MAX_LIGNES_ACCEPTATION:
        raise HTTPException(422, f"{MAX_LIGNES_ACCEPTATION} lignes au plus par acceptation.")
    if demande.completer_marque_modele and len(demande.lignes) > MAX_LIGNES_ACCEPTATION_MARQUE_MODELE:
        raise HTTPException(
            422,
            f"{MAX_LIGNES_ACCEPTATION_MARQUE_MODELE} lignes au plus avec le complément marque et modèle.",
        )
    if not edr_socle.source_active(session):
        raise HTTPException(422, "Source EDR désactivée.")
    if demande.completer_marque_modele and edr_socle.mode_source(session) != "api":
        raise HTTPException(422, "Le complément marque et modèle nécessite le mode API EDR.")

    en_lot = len(demande.lignes) > 1
    vues_cles: set[tuple[int, str, str]] = set()
    parametres_lignes: list[tuple[LigneAcceptationEdrIn, str | None, int | None]] = []
    types_actifs: dict[str, str] | None = None
    cache_entites: dict[int, bool] = {}

    for ligne in demande.lignes:
        if ligne.genre not in _GENRES_ACCEPTABLES:
            raise HTTPException(422, "Ce genre de proposition ne peut pas être accepté.")
        if demande.completer_marque_modele and ligne.genre != "nouvelle_machine":
            raise HTTPException(422, "Le complément marque et modèle s'applique uniquement aux nouvelles machines.")
        if en_lot and ligne.genre in _GENRES_UNITAIRES:
            raise HTTPException(422, "Une série, un rattachement ou un conflit doit être accepté un par un.")
        cle = (int(ligne.source_id), ligne.id_edr.casefold(), ligne.genre)
        if cle in vues_cles:
            raise HTTPException(422, "Ligne en double dans la demande d'acceptation.")
        vues_cles.add(cle)

        type_canon: str | None = None
        eid: int | None = None
        if ligne.genre == "nouvelle_machine":
            if not scope.globale:
                raise HTTPException(404, "Not Found")
            if types_actifs is None:
                types_actifs = {
                    replier(t.nom): t.nom
                    for t in session.exec(select(AssetType).where(AssetType.actif == True)).all()  # noqa: E712
                    if t.nom
                }
            type_brut = (ligne.type or demande.type_defaut or "").strip()
            if not type_brut:
                raise HTTPException(422, "Type de matériel requis.")
            type_canon = types_actifs.get(replier(type_brut))
            if type_canon is None:
                raise HTTPException(422, "Type de matériel inconnu ou inactif.")

            entite_id = ligne.entite_id if ligne.entite_id is not None else demande.entite_id_defaut
            if entite_id is None:
                raise HTTPException(422, "Entité requise.")
            eid = int(entite_id)
            if eid not in cache_entites:
                ent = session.get(Entite, eid)
                if ent is None:
                    raise HTTPException(422, "Entité inconnue.")
                if not scope.allows(eid):
                    raise HTTPException(404, "Not Found")
                cache_entites[eid] = True
        elif ligne.genre == "serie_double" and ligne.asset_id is None:
            raise HTTPException(422, "Choisissez la fiche à rattacher pour résoudre le conflit.")

        if ligne.asset_id is not None and not scope.globale:
            fiche_demandee = session.get(Asset, int(ligne.asset_id))
            if fiche_demandee is None or not scope.allows(fiche_demandee.entite_id):
                raise HTTPException(404, "Not Found")

        parametres_lignes.append((ligne, type_canon, eid))

    # Complement marque/modele (PR 5/10) : effectue AVANT tout verrou SQL, droits/portee deja verifies.
    # Calcul en lecture seule prealable : seuls les UUID qui correspondent a une nouvelle_machine
    # actuelle avec empreinte_acceptation valide declenchent un appel EDR (0 appel si 422 C15).
    infos_marque_modele: dict[str, adaptateur_edr.MarqueModeleEdr] = {}
    if demande.completer_marque_modele:
        calc_pre = calculer_changements(session, Scope(globale=True), maintenant=ref_now, inclure_masquees=True)
        props_pre_par_cle: dict[tuple[int, str, str], PropositionChangementEdrOut] = {}
        props_pre_par_machine: dict[tuple[int, str], list[PropositionChangementEdrOut]] = {}
        for p in calc_pre.propositions:
            props_pre_par_cle[(p.source_id, p.id_edr.casefold(), p.genre)] = p
            props_pre_par_machine.setdefault((p.source_id, p.id_edr.casefold()), []).append(p)

        if en_lot:
            for ligne, _, _ in parametres_lignes:
                cle_m = (int(ligne.source_id), ligne.id_edr.casefold())
                if any(p.genre in _GENRES_CONFLIT for p in props_pre_par_machine.get(cle_m, [])):
                    raise HTTPException(422, "Un conflit ne peut pas être accepté en lot.")

        ids_valides: list[str] = []
        for ligne, _, _ in parametres_lignes:
            prop_pre = props_pre_par_cle.get((int(ligne.source_id), ligne.id_edr.casefold(), "nouvelle_machine"))
            if prop_pre is None or prop_pre.empreinte_acceptation != ligne.empreinte:
                continue
            if adaptateur_edr.est_id_endpoint_valide(ligne.id_edr):
                if ligne.id_edr not in ids_valides:
                    ids_valides.append(ligne.id_edr)
            else:
                infos_marque_modele[ligne.id_edr] = adaptateur_edr.MarqueModeleEdr(
                    avertissement=_MSG_ID_HORS_FORMAT
                )
        if ids_valides:
            reglages_edr = edr_socle.lire_reglages(session)
            # Fermer la transaction SQL de lecture avant tout appel reseau.
            session.rollback()
            try:
                lus = _lire_marque_modele_edr(reglages_edr, ids_valides)
            except edr_sync.LimiteDebitEdrError as exc:
                raise HTTPException(429, _MSG_EDR_429_MARQUE) from exc
            except edr_sync.ErreurEdrApi as exc:
                raise HTTPException(503, _MSG_EDR_INJOIGNABLE_MARQUE) from exc
            infos_marque_modele.update(lus)

    # Verrous dans l'ordre de ordre_verrous.py : rang 1 (4_100_881) -> rang 7 (edr_machines, puis assets)
    source_ids = sorted({int(ligne.source_id) for ligne, _, _ in parametres_lignes})
    edr_socle.verrouiller_brique(session)
    verrouiller_edr_machines(session, col(EdrMachine.source_id).in_(source_ids))
    if demande.completer_marque_modele:
        session.expire_all()
        # Reverifier sous verrou les prerequis apres les appels reseau (etat potentiellement modifie).
        if not edr_socle.source_active(session):
            session.rollback()
            raise HTTPException(422, "Source EDR désactivée.")
        if edr_socle.mode_source(session) != "api":
            session.rollback()
            raise HTTPException(422, "Le complément marque et modèle nécessite le mode API EDR.")
        types_actifs_verif = {
            replier(t.nom)
            for t in session.exec(select(AssetType).where(AssetType.actif == True)).all()  # noqa: E712
            if t.nom
        }
        entites_verifiees: set[int] = set()
        for _, type_canon, eid in parametres_lignes:
            if type_canon is not None and replier(type_canon) not in types_actifs_verif:
                session.rollback()
                raise HTTPException(422, "Type de matériel inconnu ou inactif.")
            if eid is not None and eid not in entites_verifiees:
                ent = session.get(Entite, eid)
                if ent is None:
                    session.rollback()
                    raise HTTPException(422, "Entité inconnue.")
                if not scope.allows(eid):
                    session.rollback()
                    raise HTTPException(404, "Not Found")
                entites_verifiees.add(eid)

    def _calculer_propositions_autorisees() -> tuple[
        dict[tuple[int, str, str], PropositionChangementEdrOut],
        dict[tuple[int, str], list[PropositionChangementEdrOut]],
    ]:
        if scope.globale:
            calc = calculer_changements(session, Scope(globale=True), maintenant=ref_now, inclure_masquees=True)
            par_cle: dict[tuple[int, str, str], PropositionChangementEdrOut] = {}
            par_machine: dict[tuple[int, str], list[PropositionChangementEdrOut]] = {}
            for p in calc.propositions:
                par_cle[(p.source_id, p.id_edr.casefold(), p.genre)] = p
                par_machine.setdefault((p.source_id, p.id_edr.casefold()), []).append(p)
            return par_cle, par_machine

        # Controle de portee pour un compte non global : aucune fuite hors entite (404 neutre)
        calc_scope = calculer_changements(session, scope, maintenant=ref_now, inclure_masquees=True)
        par_cle_s = {(p.source_id, p.id_edr.casefold(), p.genre): p for p in calc_scope.propositions}
        par_machine_s: dict[tuple[int, str], list[PropositionChangementEdrOut]] = {}
        for p in calc_scope.propositions:
            par_machine_s.setdefault((p.source_id, p.id_edr.casefold()), []).append(p)
        for ligne, _, _ in parametres_lignes:
            src_id = int(ligne.source_id)
            id_fold = ligne.id_edr.casefold()
            if (src_id, id_fold, ligne.genre) not in par_cle_s and (src_id, id_fold) not in par_machine_s:
                session.rollback()
                raise HTTPException(404, "Not Found")
        return par_cle_s, par_machine_s

    props_par_cle, props_par_machine = _calculer_propositions_autorisees()

    # Verrouiller les fiches existantes visees par identifiant croissant (rang 7, ordre_verrous.py),
    # puis expirer le cache ORM et recalculer sous verrou (C12 : aucune ecriture sur etat perime).
    asset_ids_vises: set[int] = set()
    for ligne, _, _ in parametres_lignes:
        if ligne.asset_id is not None:
            asset_ids_vises.add(int(ligne.asset_id))
        prop_cible = props_par_cle.get((int(ligne.source_id), ligne.id_edr.casefold(), ligne.genre))
        if prop_cible is not None:
            if prop_cible.asset_id is not None:
                asset_ids_vises.add(int(prop_cible.asset_id))
            for cid in prop_cible.candidats_asset_ids:
                asset_ids_vises.add(int(cid))
    if asset_ids_vises:
        verrouiller_materiels_vises(session, col(Asset.id).in_(sorted(asset_ids_vises)))
        session.expire_all()
        props_par_cle, props_par_machine = _calculer_propositions_autorisees()

    # Passe de controle C15 : en lot (> 1), si une ligne correspond au recalcul a un conflit (serie_double, rattachement),
    # refus global 422 sans rien ecrire.
    if en_lot:
        for ligne, _, _ in parametres_lignes:
            cle_m = (int(ligne.source_id), ligne.id_edr.casefold())
            if any(p.genre in _GENRES_CONFLIT for p in props_par_machine.get(cle_m, [])):
                session.rollback()
                raise HTTPException(422, "Un conflit ne peut pas être accepté en lot.")

    resultats: list[ResultatAcceptationEdrOut] = []
    traces_a_sceller: list[dict] = []
    nb_crees = 0
    nb_appliques = 0
    nb_conflits = 0

    def _ajouter_conflit(
        ligne: LigneAcceptationEdrIn,
        message: str,
        prop_actuelle: PropositionChangementEdrOut | None,
    ) -> None:
        nonlocal nb_conflits
        nb_conflits += 1
        resultats.append(
            ResultatAcceptationEdrOut(
                source_id=int(ligne.source_id),
                id_edr=ligne.id_edr,
                genre=ligne.genre,
                statut="conflit",
                message=message,
                proposition_actuelle=prop_actuelle,
            )
        )

    try:
        for ligne, type_canon, eid in parametres_lignes:
            src_id = int(ligne.source_id)
            id_fold = ligne.id_edr.casefold()
            prop = props_par_cle.get((src_id, id_fold, ligne.genre))
            if prop is None or prop.empreinte_acceptation != ligne.empreinte:
                prop_act = _proposition_actuelle_pour_ligne(
                    src_id, id_fold, ligne.genre, props_par_cle, props_par_machine
                )
                _ajouter_conflit(ligne, "La proposition ou la fiche a changé depuis l'affichage.", prop_act)
                continue

            machine = session.get(EdrMachine, prop.machine_edr_id)
            if machine is None or machine.disparue_le is not None:
                _ajouter_conflit(ligne, "Machine EDR introuvable ou disparue.", None)
                continue

            if ligne.genre == "nouvelle_machine":
                serie_norm = edr_moteur.normaliser_numero_serie(machine.numero_serie)
                if serie_norm and len(serie_norm) > 100:
                    _ajouter_conflit(ligne, "Numéro de série trop long (100 caractères maximum).", prop)
                    continue
                serie_val = serie_norm or None
                if serie_val:
                    deja_prise = session.exec(
                        select(Asset.id).where(func.lower(Asset.numero_serie) == serie_val.lower())
                    ).first()
                    if deja_prise is not None:
                        _ajouter_conflit(ligne, "Numéro de série déjà utilisé par une fiche existante.", prop)
                        continue

                # Regle 7 : le nom d'hote d'un mobile n'est jamais recopie dans identifiant_interne ni nom_reference.
                if prop.categorie == "mobile":
                    identifiant_interne = None
                else:
                    nom_court = (machine.nom_hote or "").strip()[:100] or None
                    identifiant_interne = glpi.interne_libre(session, nom_court)

                info_mm = infos_marque_modele.get(ligne.id_edr) if demande.completer_marque_modele else None
                marque_val = info_mm.marque if info_mm else None
                modele_val = info_mm.modele if info_mm else None
                avert_mm = info_mm.avertissement if info_mm else None

                try:
                    with session.begin_nested():
                        asset = Asset(
                            type=type_canon,
                            marque=marque_val,
                            modele=modele_val,
                            numero_serie=serie_val,
                            identifiant_interne=identifiant_interne,
                            statut=AssetStatus.stock,
                            entite_id=eid,
                            cree_le=ref_now,
                            maj_le=ref_now,
                        )
                        session.add(asset)
                        session.flush()
                        _upsert_suivi_edr(
                            session,
                            machine,
                            asset_id=int(asset.id),
                            categorie=prop.categorie,
                            ref_now=ref_now,
                        )
                        _supprimer_decision_genre(session, machine, "nouvelle_machine")
                except IntegrityError as exc:
                    msg_conflit = _message_conflit_unicite_asset(exc)
                    if msg_conflit is None:
                        raise
                    _ajouter_conflit(ligne, msg_conflit, prop)
                    continue

                nb_crees += 1
                traces_a_sceller.append(
                    trace(
                        acteur,
                        "edr_changement_accepte",
                        target=f"assets/{asset.id}",
                        ip=ip,
                        detail=_detail_audit_creation_materiel(asset),
                    )
                )
                resultats.append(
                    ResultatAcceptationEdrOut(
                        source_id=src_id,
                        id_edr=ligne.id_edr,
                        genre=ligne.genre,
                        statut="cree",
                        asset_id=int(asset.id),
                        identifiant_interne=asset.identifiant_interne,
                        marque=asset.marque,
                        modele=asset.modele,
                        message=avert_mm,
                    )
                )
                continue

            if ligne.genre == "nom_change":
                if prop.categorie == "mobile" or determiner_categorie(machine.os_type, machine.os_nom) == "mobile":
                    _ajouter_conflit(ligne, "Le nom d'hôte d'un mobile ne peut pas être appliqué.", None)
                    continue
                if prop.asset_id is None:
                    _ajouter_conflit(ligne, "Fiche de matériel introuvable.", prop)
                    continue
                asset = session.get(Asset, int(prop.asset_id))
                if asset is None or not scope.allows(asset.entite_id):
                    session.rollback()
                    raise HTTPException(404, "Not Found")
                if asset.statut == AssetStatus.reforme:
                    _ajouter_conflit(ligne, "La fiche a été réformée depuis l'affichage.", None)
                    continue

                nom_court = (machine.nom_hote or "").strip()[:100] or None
                if not nom_court:
                    _ajouter_conflit(ligne, "Nom d'hôte absent.", prop)
                    continue
                if (asset.identifiant_interne or "").casefold() == nom_court.casefold():
                    nouveau_nom = nom_court
                else:
                    nouveau_nom = glpi.interne_libre(session, nom_court)
                if not nouveau_nom:
                    _ajouter_conflit(ligne, "Aucun identifiant interne libre disponible.", prop)
                    continue

                ancien_nom = asset.identifiant_interne
                try:
                    with session.begin_nested():
                        asset.identifiant_interne = nouveau_nom
                        asset.maj_le = ref_now
                        session.add(asset)
                        session.flush()
                        _upsert_suivi_edr(
                            session,
                            machine,
                            asset_id=int(asset.id),
                            categorie=prop.categorie,
                            ref_now=ref_now,
                            forcer_nom_ref=True,
                        )
                        _supprimer_decision_genre(session, machine, "nom_change")
                except IntegrityError as exc:
                    msg_conflit = _message_conflit_unicite_asset(exc)
                    if msg_conflit is None:
                        raise
                    _ajouter_conflit(ligne, msg_conflit, prop)
                    continue

                nb_appliques += 1
                traces_a_sceller.append(
                    trace(
                        acteur,
                        "edr_changement_accepte",
                        target=f"assets/{asset.id}",
                        ip=ip,
                        detail=f"genre=nom_change ; identifiant_interne: {ancien_nom} -> {nouveau_nom}",
                    )
                )
                resultats.append(
                    ResultatAcceptationEdrOut(
                        source_id=src_id,
                        id_edr=ligne.id_edr,
                        genre=ligne.genre,
                        statut="applique",
                        asset_id=int(asset.id),
                        identifiant_interne=nouveau_nom,
                    )
                )
                continue

            if ligne.genre == "serie_changee":
                if prop.asset_id is None:
                    _ajouter_conflit(ligne, "Fiche de matériel introuvable.", prop)
                    continue
                asset = session.get(Asset, int(prop.asset_id))
                if asset is None or not scope.allows(asset.entite_id):
                    session.rollback()
                    raise HTTPException(404, "Not Found")
                if asset.statut == AssetStatus.reforme:
                    _ajouter_conflit(ligne, "La fiche a été réformée depuis l'affichage.", None)
                    continue

                serie_norm = edr_moteur.normaliser_numero_serie(machine.numero_serie)
                if not serie_norm:
                    _ajouter_conflit(ligne, "Numéro de série absent.", prop)
                    continue
                if len(serie_norm) > 100:
                    _ajouter_conflit(ligne, "Numéro de série trop long (100 caractères maximum).", prop)
                    continue
                deja_prise = session.exec(
                    select(Asset.id).where(
                        col(Asset.id) != asset.id,
                        func.lower(Asset.numero_serie) == serie_norm.lower(),
                    )
                ).first()
                if deja_prise is not None:
                    _ajouter_conflit(ligne, "Numéro de série déjà utilisé par une fiche existante.", prop)
                    continue

                ancienne_serie = asset.numero_serie
                try:
                    with session.begin_nested():
                        asset.numero_serie = serie_norm
                        asset.maj_le = ref_now
                        session.add(asset)
                        session.flush()
                        _upsert_suivi_edr(
                            session,
                            machine,
                            asset_id=int(asset.id),
                            categorie=prop.categorie,
                            ref_now=ref_now,
                            forcer_serie_ref=True,
                        )
                        _supprimer_decision_genre(session, machine, "serie_changee")
                except IntegrityError as exc:
                    msg_conflit = _message_conflit_unicite_asset(exc)
                    if msg_conflit is None:
                        raise
                    _ajouter_conflit(ligne, msg_conflit, prop)
                    continue

                nb_appliques += 1
                traces_a_sceller.append(
                    trace(
                        acteur,
                        "edr_changement_accepte",
                        target=f"assets/{asset.id}",
                        ip=ip,
                        detail=f"genre=serie_changee ; numero_serie: {ancienne_serie} -> {serie_norm}",
                    )
                )
                resultats.append(
                    ResultatAcceptationEdrOut(
                        source_id=src_id,
                        id_edr=ligne.id_edr,
                        genre=ligne.genre,
                        statut="applique",
                        asset_id=int(asset.id),
                        identifiant_interne=asset.identifiant_interne,
                    )
                )
                continue

            if ligne.genre in ("rattachement", "serie_double"):
                cands = list(prop.candidats_asset_ids)
                if ligne.genre == "serie_double":
                    if not cands:
                        session.rollback()
                        raise HTTPException(422, "Aucune fiche candidate pour résoudre ce conflit.")
                    if ligne.asset_id is None:
                        session.rollback()
                        raise HTTPException(422, "Choisissez la fiche à rattacher pour résoudre le conflit.")
                    if int(ligne.asset_id) not in cands:
                        session.rollback()
                        raise HTTPException(422, "La fiche choisie ne fait pas partie des candidats.")
                    cible_id = int(ligne.asset_id)
                else:
                    if len(cands) == 1:
                        if ligne.asset_id is not None and int(ligne.asset_id) != cands[0]:
                            session.rollback()
                            raise HTTPException(422, "La fiche choisie ne fait pas partie des candidats.")
                        cible_id = cands[0]
                    elif len(cands) > 1:
                        if ligne.asset_id is None:
                            session.rollback()
                            raise HTTPException(422, "Choisissez la fiche à rattacher.")
                        if int(ligne.asset_id) not in cands:
                            session.rollback()
                            raise HTTPException(422, "La fiche choisie ne fait pas partie des candidats.")
                        cible_id = int(ligne.asset_id)
                    else:
                        _ajouter_conflit(ligne, "Aucune fiche candidate pour ce rattachement.", prop)
                        continue

                asset = session.get(Asset, cible_id)
                if asset is None or not scope.allows(asset.entite_id):
                    session.rollback()
                    raise HTTPException(404, "Not Found")
                if ligne.genre == "rattachement" and asset.statut == AssetStatus.reforme:
                    _ajouter_conflit(ligne, "La fiche a été réformée depuis l'affichage.", None)
                    continue

                # Aucun champ de la fiche Asset n'est modifie : seul le lien edr_suivi est enregistre.
                with session.begin_nested():
                    _upsert_suivi_edr(
                        session,
                        machine,
                        asset_id=int(asset.id),
                        categorie=prop.categorie,
                        ref_now=ref_now,
                        forcer_nom_ref=True,
                        forcer_serie_ref=True,
                    )
                    _supprimer_decision_genre(session, machine, ligne.genre)

                nb_appliques += 1
                traces_a_sceller.append(
                    trace(
                        acteur,
                        "edr_changement_accepte",
                        target=f"assets/{asset.id}",
                        ip=ip,
                        detail=f"genre={ligne.genre} ; edr_suivi.asset_id: None -> {asset.id}",
                    )
                )
                resultats.append(
                    ResultatAcceptationEdrOut(
                        source_id=src_id,
                        id_edr=ligne.id_edr,
                        genre=ligne.genre,
                        statut="applique",
                        asset_id=int(asset.id),
                        identifiant_interne=asset.identifiant_interne,
                    )
                )
                continue

        if traces_a_sceller:
            sceller(session, traces_a_sceller)
            session.commit()
        else:
            session.rollback()
    except Exception:
        session.rollback()
        raise

    code = 409 if nb_conflits > 0 else 200
    return code, BilanAcceptationEdrOut(
        nb_crees=nb_crees,
        nb_appliques=nb_appliques,
        nb_conflits=nb_conflits,
        resultats=resultats,
    )


def enregistrer_decisions(
    session: Session,
    demande: DecisionChangementsEdrIn,
    type_decision: Literal["ignore", "plus_tard"],
    scope: Scope,
    *,
    acteur: str,
    account_id: int,
    ip: str | None = None,
    maintenant: datetime | None = None,
) -> list[DecisionEdrOut]:
    """Enregistre des decisions 'ignore' ou 'plus_tard' (compares par empreinte) sous verrou."""
    ref_now = maintenant or utcnow()
    if len(demande.lignes) > MAX_LIGNES_DECISION:
        raise HTTPException(422, f"{MAX_LIGNES_DECISION} lignes au plus par demande.")
    if not edr_socle.source_active(session):
        raise HTTPException(422, "Source EDR désactivée.")

    vues_cles: set[tuple[int, str, str]] = set()
    for ligne in demande.lignes:
        if ligne.genre not in _GENRES_DECISION:
            raise HTTPException(422, "Genre de proposition inconnu.")
        cle = (int(ligne.source_id), ligne.id_edr.casefold(), ligne.genre)
        if cle in vues_cles:
            raise HTTPException(422, "Ligne en double dans la demande.")
        vues_cles.add(cle)

    delai_jours = demande.jours if demande.jours is not None else edr_socle.delai_plus_tard_jours(session)
    jusqu_au = ref_now + timedelta(days=delai_jours) if type_decision == "plus_tard" else None

    source_ids = sorted({int(ligne.source_id) for ligne in demande.lignes})
    edr_import._verrouiller_brique(session)
    verrouiller_edr_machines(session, col(EdrMachine.source_id).in_(source_ids))

    actuel_scope = calculer_changements(session, scope, maintenant=ref_now, inclure_masquees=True)
    props_scope = {
        (p.source_id, p.id_edr.casefold(), p.genre): p for p in actuel_scope.propositions
    }
    enregistrees: list[tuple[EdrDecision, int | None]] = []

    try:
        for ligne in demande.lignes:
            cle = (int(ligne.source_id), ligne.id_edr.casefold(), ligne.genre)
            prop = props_scope.get(cle)
            if prop is None:
                session.rollback()
                raise HTTPException(404, "Not Found")
            if prop.empreinte != ligne.empreinte:
                session.rollback()
                raise HTTPException(409, "La proposition a changé depuis l'affichage : rechargez la liste.")

            machine = session.get(EdrMachine, prop.machine_edr_id)
            vue_edr = machine.derniere_vue_le if machine is not None else ref_now

            dec = session.exec(
                select(EdrDecision).where(
                    EdrDecision.source_id == int(ligne.source_id),
                    func.lower(EdrDecision.id_edr) == ligne.id_edr.casefold(),
                    EdrDecision.genre == ligne.genre,
                )
            ).first()
            if dec is None:
                dec = EdrDecision(
                    source_id=int(ligne.source_id),
                    id_edr=prop.id_edr,
                    genre=ligne.genre,
                    empreinte=prop.empreinte,
                    decision=type_decision,
                    jusqu_au=jusqu_au,
                    auteur_account_id=account_id,
                    derniere_vue_edr_le=vue_edr,
                    decide_le=ref_now,
                )
            else:
                dec.empreinte = prop.empreinte
                dec.decision = type_decision
                dec.jusqu_au = jusqu_au
                dec.auteur_account_id = account_id
                dec.derniere_vue_edr_le = vue_edr
                dec.decide_le = ref_now
            session.add(dec)
            session.flush()
            enregistrees.append((dec, prop.asset_id))

        action = "edr_changement_ignore" if type_decision == "ignore" else "edr_changement_plus_tard"
        detail = _detail_audit_decisions(
            "lignes",
            [(int(dec.id), aid) for dec, aid in enregistrees],
            delai_jours=delai_jours if type_decision == "plus_tard" else None,
        )
        audit_scelle(session, acteur, action, ip=ip, detail=detail)
        session.commit()
    except Exception:
        session.rollback()
        raise

    return [
        DecisionEdrOut(
            id=int(dec.id),
            source_id=int(dec.source_id),
            id_edr=dec.id_edr,
            genre=dec.genre,
            empreinte=dec.empreinte,
            decision=dec.decision,
            jusqu_au=_iso_utc(dec.jusqu_au),
            decide_le=_iso_utc(dec.decide_le) or "",
            active=True,
            asset_id=aid,
        )
        for dec, aid in enregistrees
    ]


def _asset_par_decision(session: Session, source_ids: list[int]) -> tuple[dict[tuple[int, str], int], dict[int, int | None]]:
    suivis = session.exec(select(EdrSuivi).where(col(EdrSuivi.source_id).in_(source_ids))).all()
    asset_par_cle: dict[tuple[int, str], int] = {
        (int(sv.source_id), sv.id_edr.casefold()): int(sv.asset_id)
        for sv in suivis
        if sv.asset_id is not None
    }
    entite_par_asset: dict[int, int | None] = {}
    if asset_par_cle:
        aids = sorted(set(asset_par_cle.values()))
        for aid, eid in session.exec(select(Asset.id, Asset.entite_id).where(col(Asset.id).in_(aids))).all():
            if aid is not None:
                entite_par_asset[int(aid)] = eid
    return asset_par_cle, entite_par_asset


def _assets_par_propositions(
    session: Session,
    scope: Scope,
    *,
    maintenant: datetime | None = None,
) -> dict[tuple[int, str, str], int]:
    """Repli sans suivi : retrouve la fiche via les propositions recalculees dans la portee du compte."""
    changements = calculer_changements(session, scope, maintenant=maintenant, inclure_masquees=True)
    return {
        (int(p.source_id), p.id_edr.casefold(), p.genre): int(p.asset_id)
        for p in changements.propositions
        if p.asset_id is not None
    }


def _resoudre_asset_decision(
    dec: EdrDecision,
    scope: Scope,
    asset_par_cle: dict[tuple[int, str], int],
    entite_par_asset: dict[int, int | None],
    props_assets: dict[tuple[int, str, str], int],
) -> tuple[bool, int | None]:
    """Renvoie (autorise, asset_id) pour une decision, avec repli sur les propositions recalculees si pas de suivi."""
    aid = asset_par_cle.get((int(dec.source_id), dec.id_edr.casefold()))
    if aid is not None:
        if not scope.globale and (aid not in entite_par_asset or not scope.allows(entite_par_asset[aid])):
            return False, None
        return True, aid
    aid_prop = props_assets.get((int(dec.source_id), dec.id_edr.casefold(), dec.genre))
    if not scope.globale and aid_prop is None:
        return False, None
    return True, aid_prop


def lister_decisions(
    session: Session,
    scope: Scope,
    *,
    maintenant: datetime | None = None,
) -> list[DecisionEdrOut]:
    """Liste les decisions 'ignore' et 'plus_tard' consultables, filtrees par portee d'entite."""
    ref_now = maintenant or utcnow()
    reglages = edr_socle.lire_reglages(session)
    if not bool(reglages["actif"]):
        return []
    sources, _injoignable, _lec = _etat_sources_changements(session, str(reglages["mode"]))
    source_ids = [int(s.id) for s in sources if s.id is not None]
    if not source_ids:
        return []

    decs = list(
        session.exec(
            select(EdrDecision)
            .where(col(EdrDecision.source_id).in_(source_ids))
            .order_by(EdrDecision.decide_le.desc(), EdrDecision.id.desc())
        ).all()
    )
    if not decs:
        return []

    asset_par_cle, entite_par_asset = _asset_par_decision(session, source_ids)
    sans_suivi = any((int(d.source_id), d.id_edr.casefold()) not in asset_par_cle for d in decs)
    props_assets = _assets_par_propositions(session, scope, maintenant=ref_now) if sans_suivi else {}
    sortie: list[DecisionEdrOut] = []
    for dec in decs:
        if dec.id is None:
            continue
        autorise, aid = _resoudre_asset_decision(dec, scope, asset_par_cle, entite_par_asset, props_assets)
        if not autorise:
            continue
        active = dec.decision == "ignore" or (dec.jusqu_au is not None and dec.jusqu_au > ref_now)
        sortie.append(
            DecisionEdrOut(
                id=int(dec.id),
                source_id=int(dec.source_id),
                id_edr=dec.id_edr,
                genre=dec.genre,
                empreinte=dec.empreinte,
                decision=dec.decision,
                jusqu_au=_iso_utc(dec.jusqu_au),
                decide_le=_iso_utc(dec.decide_le) or "",
                active=active,
                asset_id=aid,
            )
        )
    return sortie


def retablir_decisions(
    session: Session,
    ids: list[int],
    scope: Scope,
    *,
    acteur: str,
    ip: str | None = None,
) -> int:
    """Supprime les decisions designees (404 neutre si introuvable ou hors portee d'entite)."""
    if not ids or len(ids) > MAX_LIGNES_DECISION:
        raise HTTPException(422, f"Entre 1 et {MAX_LIGNES_DECISION} décisions attendues.")
    uniques = sorted({int(i) for i in ids})

    edr_socle.verrouiller_brique(session)

    decs = list(
        session.exec(
            select(EdrDecision)
            .where(col(EdrDecision.id).in_(uniques))
            .order_by(EdrDecision.id)
            .with_for_update()
        ).all()
    )
    if len(decs) != len(uniques):
        session.rollback()
        raise HTTPException(404, "Not Found")

    source_ids = sorted({int(d.source_id) for d in decs})
    asset_par_cle, entite_par_asset = _asset_par_decision(session, source_ids)
    sans_suivi = any((int(d.source_id), d.id_edr.casefold()) not in asset_par_cle for d in decs)
    props_assets = _assets_par_propositions(session, scope) if sans_suivi else {}

    paires_retablies: list[tuple[int, int | None]] = []
    for dec in decs:
        autorise, aid = _resoudre_asset_decision(dec, scope, asset_par_cle, entite_par_asset, props_assets)
        if not autorise:
            session.rollback()
            raise HTTPException(404, "Not Found")
        paires_retablies.append((int(dec.id), aid))
    try:
        sup = int(session.exec(delete(EdrDecision).where(col(EdrDecision.id).in_(uniques))).rowcount or 0)
        audit_scelle(
            session,
            acteur,
            "edr_changement_retabli",
            ip=ip,
            detail=_detail_audit_decisions("decisions retablies", paires_retablies),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return sup
