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

"""Remise de materiel (hors signature) et constat de non-restitution : ecritures et lectures communes a l'interface
(routers/assignments.py, routers/lifecycle.py) et a l'API /v1 (remise_api.py, clic d'une confirmation).

Les regles sont celles de remise_regles ; un refus est une exception arrivees.Refus (RefusDeRole pour un refus lie au role),
avec le message de l'ecran. Le salarie est verrouille ici (depart_service.verrouiller), puis le materiel dans l'ordre des
identifiants : une cloture de depart, une restitution ou une autre remise simultanees se suivent. Aucun commit ici :
l'appelant ecrit, ou annule une simulation. Chaque ecriture rend aussi la "situation" lue sous verrou avant d'ecrire (fiche,
materiel, besoins, charte) : l'API /v1 en fait l'empreinte comparee au clic d'une confirmation.
"""
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import HTTPException
from sqlmodel import Session, select

from .arrivees import Refus, lever
from .audit import audit
from .besoins_regles import OUVERTS
from .charte import resolve_policy
from .depart_service import cloturer_si_vide, detenus, statut_de, verrouiller
from .filestore import read_document, sha256_hex
from .models import (MOTIFS_NON_RESTITUTION, Asset, AssetStatus, Assignment, AssignmentAsset, Besoin, Policy, Signature,
                     User)
from .remise_regles import refus_non_restitution, refus_remise, type_document
from .scope import Scope

DONNEE_INVALIDE = 400   # code de l'ecran ; l'API /v1 repond 422 (remise_api)
BESOIN_INVALIDE = "Besoin inconnu ou d'un autre salarié"
MATERIEL_REQUIS = "Au moins un actif est requis"
CHARTE_INVALIDE = "Charte inconnue ou archivée"
MOTIF_INVALIDE = "Motif invalide : doit être parmi " + ", ".join(MOTIFS_NON_RESTITUTION)
NON_DETENU = "Matériel non détenu par ce salarié ou déjà traité"
DOCUMENT_INTROUVABLE = "Document scellé introuvable"
DOCUMENT_ALTERE = "Intégrité du document non vérifiée (empreinte différente)"


def besoin_clos(besoin_id: int) -> str:
    return f"Le besoin {besoin_id} est déjà clos"


@dataclass
class RemiseCreee:
    assignment: Assignment
    besoins_soldes: int
    situation: dict = field(default_factory=dict)


def _controler_besoins(session: Session, user: User, besoin_ids: list[int]) -> list[Besoin]:
    """Besoins a solder, verifies avant de creer quoi que ce soit (le solde les relit ensuite sous verrou)."""
    besoins = []
    for bid in dict.fromkeys(besoin_ids):
        besoin = session.get(Besoin, bid)
        if not besoin or besoin.user_id != user.id:
            raise Refus(DONNEE_INVALIDE, BESOIN_INVALIDE)
        if besoin.statut not in OUVERTS:
            raise Refus(409, besoin_clos(bid))
        besoins.append(besoin)
    return besoins


def _materiel_a_remettre(session: Session, scope: Scope, asset_ids: list[int]) -> list[Asset]:
    """Materiel verrouille dans l'ordre des identifiants (pas d'interblocage) : deux remises simultanees du meme materiel ne
    passent pas toutes les deux, la seconde attend puis voit l'actif deja affecte. Hors perimetre = inexistant (404)."""
    ids = sorted(set(asset_ids))
    verrouilles = {a.id: a for a in session.exec(select(Asset).where(Asset.id.in_(ids)).order_by(Asset.id).with_for_update()
                                                 .execution_options(populate_existing=True)).all()}
    assets = []
    for aid in dict.fromkeys(asset_ids):
        asset = verrouilles.get(aid)
        if not asset or not scope.allows(asset.entite_id):
            raise Refus(404, f"Actif {aid} introuvable")
        if asset.statut == AssetStatus.affecte:
            raise Refus(409, f"Actif {aid} déjà affecté")
        if asset.statut == AssetStatus.reforme:
            raise Refus(409, f"Actif {aid} réformé : il ne peut pas être remis")
        if asset.statut == AssetStatus.non_restitue:
            raise Refus(409, f"Matériel {asset.identifiant_interne or 'selectionne'} non restitué : il ne peut pas être remis")
        assets.append(asset)
    return assets


def _charte(session: Session, user: User, policy_id: int | None, sans_charte: bool) -> int | None:
    """Charte choisie, sinon celle qui s'applique a l'entite du salarie (entite, parentes, puis globale), sauf sans_charte."""
    if policy_id is not None:
        chosen = session.get(Policy, policy_id)
        if not chosen or chosen.statut != "active" or not chosen.fichier_ref:
            raise Refus(DONNEE_INVALIDE, CHARTE_INVALIDE)
        return chosen.id
    if sans_charte:
        return None
    applicable = resolve_policy(session, user.entite_id)
    return applicable.id if applicable else None


def _solder(session: Session, besoin_ids: list[int], user_id: int, assignment_id: int, acteur: str) -> int:
    from .routers.besoins import settle   # import tardif : le solde est aussi celui de l'echange (routeur des besoins)
    try:
        return settle(session, besoin_ids, user_id, assignment_id, acteur)
    except HTTPException as exc:
        raise Refus(exc.status_code, exc.detail) from exc


def creer_remise(session: Session, scope: Scope, user: User, asset_ids: list[int], besoin_ids: list[int], *,
                 profil: str | None, cree_par: str | None, acteur: str, policy_id: int | None = None,
                 sans_charte: bool = False) -> RemiseCreee:
    """Remise "a signer" : le materiel passe affecte, les besoins designes sont soldes ; la signature du salarie se fait
    ensuite dans Kikan (POST /assignments/{id}/sign). Le salarie (deja controle dans le perimetre par l'appelant) est
    verrouille et relu : une cloture de depart simultanee est vue avant la remise."""
    lever(refus_remise(None, profil))
    user = verrouiller(session, user)
    lever(refus_remise(statut_de(user), profil))
    besoins = _controler_besoins(session, user, besoin_ids)
    if not asset_ids:
        raise Refus(DONNEE_INVALIDE, MATERIEL_REQUIS)
    assets = _materiel_a_remettre(session, scope, asset_ids)
    charte = _charte(session, user, policy_id, sans_charte)
    situation = {"salarie_id": user.id, "statut": statut_de(user),
                 "materiel": [[a.id, statut_de(a), a.entite_id] for a in assets],
                 "besoins": [[b.id, b.statut, b.user_id] for b in besoins], "charte": charte}
    assignment = Assignment(user_id=user.id, policy_id=charte, cree_par=cree_par, statut="en_cours")
    session.add(assignment)
    session.flush()   # pas de commit ici : les verrous du materiel sont gardes jusqu'au commit final
    maintenant = datetime.utcnow()
    for asset in assets:
        asset.statut = AssetStatus.affecte
        asset.maj_le = maintenant
        session.add(asset)
        session.add(AssignmentAsset(assignment_id=assignment.id, asset_id=asset.id))
    soldes = _solder(session, besoin_ids, user.id, assignment.id, acteur)
    session.flush()
    return RemiseCreee(assignment, soldes, situation)


def _marquer_non_restitues(session: Session, cibles: list[tuple[Asset, int]], motif: str, maintenant: datetime) -> set[int]:
    """Passe les actifs verrouilles au statut non_restitue et renseigne le constat sur les lignes d'affectation."""
    assignment_ids: set[int] = set()
    for asset, assignment_id in cibles:
        asset.statut = AssetStatus.non_restitue
        asset.maj_le = maintenant
        session.add(asset)
        assignment_ids.add(assignment_id)
        lien = session.get(AssignmentAsset, (assignment_id, asset.id))
        if lien is not None:
            lien.non_restitue_le = maintenant
            lien.motif_non_restitution = motif
            session.add(lien)
    return assignment_ids


def _cloturer_affectations_soldees(session: Session, assignment_ids: set[int]) -> None:
    """Marque restitue les affectations dont plus aucun actif n'est au statut affecte (sans renseigner date_restitution)."""
    for asg_id in assignment_ids:
        liens = session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == asg_id)).all()
        if all(session.get(Asset, l.asset_id).statut != AssetStatus.affecte for l in liens):
            assignment = session.get(Assignment, asg_id)
            if assignment and assignment.statut != "restitue":
                assignment.statut = "restitue"
                session.add(assignment)


def constater_non_restitution(session: Session, user: User, asset_ids: list[int], motif: str, *, profil: str | None,
                              remise_id: int | None = None) -> dict:
    """Constat d'impossibilite de restitution (perte, vol...) de materiel detenu par un salarie en depart ; remise_id : seul le
    materiel de cette remise est vise. Le depart se cloture tout seul si le salarie ne detient plus rien (sorti)."""
    lever(refus_non_restitution(None, profil))
    user = verrouiller(session, user)   # deux constats ou restitutions simultanes se suivent
    precedent = statut_de(user)
    lever(refus_non_restitution(precedent, profil))
    if motif not in MOTIFS_NON_RESTITUTION:
        raise Refus(DONNEE_INVALIDE, MOTIF_INVALIDE)
    tous = detenus(session, user.id)
    situation = {"salarie_id": user.id, "statut": precedent, "remise_id": remise_id,
                 "detenus": sorted([a.id, aid] for a, aid in tous)}
    vises = {a.id: (a, aid) for a, aid in tous if remise_id is None or aid == remise_id}
    if not asset_ids or any(aid not in vises for aid in asset_ids):
        raise Refus(409, NON_DETENU)
    ids = sorted(set(asset_ids))
    verrouilles = {a.id: a for a in session.exec(select(Asset).where(Asset.id.in_(ids)).order_by(Asset.id).with_for_update()).all()}
    maintenant = datetime.utcnow()
    affectations = _marquer_non_restitues(session, [(verrouilles[aid], vises[aid][1]) for aid in ids], motif, maintenant)
    _cloturer_affectations_soldees(session, affectations)
    session.flush()
    cloture = cloturer_si_vide(session, user)
    session.flush()
    return {"actifs": ids, "le": maintenant, "statut": statut_de(user), "statut_precedent": precedent, "cloture": cloture,
            "situation": situation}


# --- Lectures ---

def deja_signee(session: Session, assignment_id: int) -> bool:
    """Une remise ne se signe qu'une fois (les restitutions partagent l'identifiant d'affectation)."""
    sigs = session.exec(select(Signature).where(Signature.assignment_id == assignment_id)).all()
    return any((s.audit_json or {}).get("type") != "restitution" for s in sigs)


def dates_signature(session: Session, assignment_ids: list[int]) -> dict[int, datetime]:
    """Heure de signature de chaque remise (ou echange) signee ; absente tant qu'elle n'est pas signee."""
    signees: dict[int, datetime] = {}
    if not assignment_ids:
        return signees
    for sig in session.exec(select(Signature).where(Signature.assignment_id.in_(assignment_ids))):
        if (sig.audit_json or {}).get("type") != "restitution" and sig.horodatage:
            signees[sig.assignment_id] = min(sig.horodatage, signees.get(sig.assignment_id, sig.horodatage))
    return signees


def documents_par_type(session: Session, assignment_id: int) -> dict[str, Signature]:
    """Premier document scelle de chaque type (remise, restitution, echange) rattache a cette affectation : une affectation
    peut porter deux signatures (remise, puis restitution), le choix est explicite et deterministe."""
    par_type: dict[str, Signature] = {}
    for sig in session.exec(select(Signature).where(Signature.assignment_id == assignment_id).order_by(Signature.id)).all():
        par_type.setdefault(type_document((sig.audit_json or {}).get("type"), sig.ged_reference), sig)
    return par_type


def document_scelle(session: Session, assignment_id: int, type_doc: str) -> tuple[bytes, Signature]:
    """PDF scelle de ce type rattache a l'affectation (deja controlee dans le perimetre par l'appelant), relu sur le stockage
    et controle : une empreinte differente de celle enregistree a la signature est une alteration (500, tracee)."""
    sig = documents_par_type(session, assignment_id).get(type_doc)
    if sig is None or not sig.ged_reference:
        raise Refus(404, DOCUMENT_INTROUVABLE)
    data = read_document(sig.ged_reference)
    if sig.empreinte_doc and sha256_hex(data) != sig.empreinte_doc:
        audit("systeme", "document_altere", target=sig.ged_reference, status=500)
        raise Refus(500, DOCUMENT_ALTERE)
    return data, sig
