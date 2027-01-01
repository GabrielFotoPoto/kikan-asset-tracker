# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Service metier des preparations d'echange et de restitution en attente de signature (#745).

Invariant : aucune mutation de Asset.statut ni de Besoin.statut avant la signature humaine sur tablette.
Ordre des verrous : User (rang 3), puis PreparationMouvement / Asset / Besoin par id croissant (rang 7).
"""
from datetime import datetime, timedelta
import hashlib
import json

from sqlmodel import Session, select

from . import durees_jetons_assistant
from .arrivees import Refus
from .besoins_regles import OUVERTS
from .detentions import conditions_detention
from .models import (
    Asset,
    AssetStatus,
    Assignment,
    AssignmentAsset,
    Besoin,
    EmployeeStatus,
    ExternalLink,
    Policy,
    PreparationActif,
    PreparationMouvement,
    User,
    utcnow,
)
from .remise_regles import PROFILS_REMISE


def _statut_de(obj) -> str:
    v = getattr(obj, "statut", "")
    return v.value if hasattr(v, "value") else str(v)
from .scope import Scope

DESTINATIONS = ("rendu", "stock", "reforme")
SITUATION_MODIFIEE_MSG = "preparation_situation_modifiee : la situation a changé depuis la préparation"


def _detenus_map(session: Session, user_id: int) -> dict[int, tuple[Asset, list[AssignmentAsset]]]:
    rows = session.exec(
        select(AssignmentAsset, Asset, Assignment)
        .join(Asset, Asset.id == AssignmentAsset.asset_id)
        .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
        .where(Assignment.user_id == user_id, *conditions_detention())
    ).all()
    out: dict[int, tuple[Asset, list[AssignmentAsset]]] = {}
    for link, asset, _ in rows:
        out.setdefault(asset.id, (asset, []))[1].append(link)
    return out


def _verrouiller_user(session: Session, user_id: int) -> User | None:
    return session.exec(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    ).first()


def _verrouiller_assets(session: Session, asset_ids: list[int]) -> dict[int, Asset]:
    if not asset_ids:
        return {}
    rows = session.exec(
        select(Asset)
        .where(Asset.id.in_(sorted(set(asset_ids))))
        .order_by(Asset.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return {a.id: a for a in rows}


def _verrouiller_besoins(session: Session, besoin_ids: list[int]) -> dict[int, Besoin]:
    if not besoin_ids:
        return {}
    rows = session.exec(
        select(Besoin)
        .where(Besoin.id.in_(sorted(set(besoin_ids))))
        .order_by(Besoin.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return {b.id: b for b in rows}


def _verifier_aucun_doublon_actif(session: Session, asset_ids: list[int], now: datetime) -> None:
    if not asset_ids:
        return
    conflit = session.exec(
        select(PreparationActif, PreparationMouvement)
        .join(PreparationMouvement, PreparationMouvement.id == PreparationActif.preparation_id)
        .where(
            PreparationActif.asset_id.in_(sorted(set(asset_ids))),
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > now,
        )
    ).first()
    if conflit is not None:
        _, prep = conflit
        raise Refus(409, f"Un matériel sélectionné figure déjà dans la préparation #{prep.id} en attente de signature")


def _empreinte_situation(
    user: User,
    nouveaux: list[Asset],
    anciens: list[Asset],
    detenus_ids: set[int],
    besoins: list[Besoin],
    policy: Policy | None,
) -> str:
    payload = {
        "user": [user.id, _statut_de(user), user.entite_id],
        "nouveaux": [
            [a.id, _statut_de(a), a.entite_id, a.type, a.marque, a.modele, a.numero_serie, a.identifiant_interne]
            for a in sorted(nouveaux, key=lambda x: x.id)
        ],
        "anciens": [
            [
                a.id,
                _statut_de(a),
                a.entite_id,
                a.type,
                a.marque,
                a.modele,
                a.numero_serie,
                a.identifiant_interne,
                a.id in detenus_ids,
            ]
            for a in sorted(anciens, key=lambda x: x.id)
        ],
        "besoins": [
            [b.id, b.statut, b.user_id, b.type, b.gamme, b.quantite]
            for b in sorted(besoins, key=lambda x: x.id)
        ],
        "charte": [policy.id, policy.statut, policy.sha256] if policy else None,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _resoudre_policy(session: Session, user: User, joindre_charte: bool, policy_id: int | None) -> Policy | None:
    if not joindre_charte:
        return None
    if policy_id is not None:
        policy = session.get(Policy, policy_id)
        if not policy or policy.statut != "active" or not policy.fichier_ref:
            raise Refus(422, "Charte inconnue ou archivée")
        return policy
    from .routers.assignments import resolve_policy
    policy = resolve_policy(session, user.entite_id)
    if not policy:
        raise Refus(422, "Aucune charte ne s'applique à ce salarié")
    return policy


def creer_preparation_echange(
    session: Session,
    scope: Scope,
    user: User,
    *,
    nouveaux_ids: list[int],
    anciens: list[dict],
    besoin_ids: list[int],
    joindre_charte: bool,
    policy_id: int | None,
    note: str | None,
    cree_par: str,
    profil: str = "informatique",
) -> PreparationMouvement:
    if profil not in PROFILS_REMISE:
        raise Refus(403, "Opération réservée au service informatique")
    user = _verrouiller_user(session, user.id)
    if user is None or not scope.allows(user.entite_id):
        raise Refus(404, "Salarié introuvable")
    if _statut_de(user) != EmployeeStatus.actif.value:
        raise Refus(409, "L'échange concerne un salarié en poste (statut actif)")

    nouveaux_uniq = list(dict.fromkeys(nouveaux_ids))
    if not nouveaux_uniq:
        raise Refus(422, "Au moins un nouveau matériel est requis")

    destinations: dict[int, str] = {}
    for item in anciens:
        aid = int(item["asset_id"])
        dest = item.get("destination", "rendu")
        if dest not in DESTINATIONS:
            raise Refus(422, f"Devenir invalide pour le matériel {aid}")
        if destinations.setdefault(aid, dest) != dest:
            raise Refus(422, f"Deux devenirs différents pour le matériel {aid}")
    if not destinations:
        raise Refus(422, "Au moins un ancien matériel est requis")
    if set(nouveaux_uniq) & set(destinations):
        raise Refus(422, "Un même matériel ne peut pas être remis et restitué dans le même échange")

    tous_ids = sorted(set(nouveaux_uniq) | set(destinations))
    locked_assets = _verrouiller_assets(session, tous_ids)
    for aid in tous_ids:
        asset = locked_assets.get(aid)
        if asset is None or not scope.allows(asset.entite_id):
            raise Refus(404, "Matériel introuvable")

    now = utcnow()
    _verifier_aucun_doublon_actif(session, tous_ids, now)

    nouveaux: list[Asset] = []
    for aid in nouveaux_uniq:
        asset = locked_assets[aid]
        if asset.statut == AssetStatus.affecte:
            raise Refus(409, f"Matériel {aid} déjà affecté")
        if asset.statut == AssetStatus.reforme:
            raise Refus(409, f"Matériel {aid} réformé : il ne peut pas être remis")
        if asset.statut == AssetStatus.non_restitue:
            raise Refus(409, f"Matériel {aid} non restitué : il ne peut pas être remis")
        nouveaux.append(asset)

    detenus = _detenus_map(session, user.id)
    anciens_assets: list[Asset] = []
    for aid in destinations:
        if aid not in detenus:
            raise Refus(409, f"Le matériel {aid} n'est pas détenu par ce salarié")
        anciens_assets.append(locked_assets[aid])

    besoins_uniq = list(dict.fromkeys(besoin_ids))
    locked_besoins = _verrouiller_besoins(session, besoins_uniq)
    besoins_list: list[Besoin] = []
    for bid in besoins_uniq:
        b = locked_besoins.get(bid)
        if b is None or b.user_id != user.id:
            raise Refus(422, "Besoin inconnu ou d'un autre salarié")
        if b.statut not in OUVERTS:
            raise Refus(409, f"Le besoin {bid} est déjà clos")
        besoins_list.append(b)

    policy = _resoudre_policy(session, user, joindre_charte, policy_id)
    empreinte = _empreinte_situation(user, nouveaux, anciens_assets, set(detenus), besoins_list, policy)
    validite_h = durees_jetons_assistant.preparation_signature_validite_heures(session)
    prep = PreparationMouvement(
        type="echange",
        statut="a_signer",
        user_id=user.id,
        entite_id=user.entite_id,
        nouveaux_ids_json=nouveaux_uniq,
        anciens_json=[{"asset_id": aid, "destination": destinations[aid]} for aid in destinations],
        besoin_ids_json=besoins_uniq,
        joindre_charte=joindre_charte,
        policy_id=policy.id if policy else None,
        note=(note or "").strip()[:500] or None,
        empreinte_etat=empreinte,
        cree_par=cree_par,
        cree_le=now,
        expire_le=now + timedelta(hours=validite_h),
    )
    session.add(prep)
    session.flush()
    for aid in nouveaux_uniq:
        session.add(PreparationActif(preparation_id=prep.id, asset_id=aid, role="nouveau"))
    for aid, dest in destinations.items():
        session.add(PreparationActif(preparation_id=prep.id, asset_id=aid, role="ancien", destination=dest))
    session.flush()
    return prep


def creer_preparation_restitution(
    session: Session,
    scope: Scope,
    user: User,
    *,
    asset_ids: list[int] | None,
    note: str | None,
    cree_par: str,
    profil: str = "informatique",
) -> PreparationMouvement:
    if profil not in PROFILS_REMISE:
        raise Refus(403, "Opération réservée au service informatique")
    user = _verrouiller_user(session, user.id)
    if user is None or not scope.allows(user.entite_id):
        raise Refus(404, "Salarié introuvable")

    detenus = _detenus_map(session, user.id)
    if asset_ids is not None:
        cibles_ids = list(dict.fromkeys(asset_ids))
        if not cibles_ids:
            raise Refus(422, "Au moins un matériel à restituer est requis")
    else:
        cibles_ids = sorted(detenus.keys())
        if not cibles_ids:
            raise Refus(409, "Aucun matériel à restituer pour ce salarié")

    locked_assets = _verrouiller_assets(session, cibles_ids)
    for aid in cibles_ids:
        asset = locked_assets.get(aid)
        if asset is None or not scope.allows(asset.entite_id):
            raise Refus(404, "Matériel introuvable")
        if aid not in detenus:
            raise Refus(409, f"Le matériel {aid} n'est pas détenu par ce salarié")

    now = utcnow()
    _verifier_aucun_doublon_actif(session, cibles_ids, now)

    anciens_assets = [locked_assets[aid] for aid in cibles_ids]
    empreinte = _empreinte_situation(user, [], anciens_assets, set(detenus), [], None)
    validite_h = durees_jetons_assistant.preparation_signature_validite_heures(session)
    prep = PreparationMouvement(
        type="restitution",
        statut="a_signer",
        user_id=user.id,
        entite_id=user.entite_id,
        nouveaux_ids_json=[],
        anciens_json=[{"asset_id": aid, "destination": "rendu"} for aid in cibles_ids],
        besoin_ids_json=[],
        joindre_charte=False,
        policy_id=None,
        note=(note or "").strip()[:500] or None,
        empreinte_etat=empreinte,
        cree_par=cree_par,
        cree_le=now,
        expire_le=now + timedelta(hours=validite_h),
    )
    session.add(prep)
    session.flush()
    for aid in cibles_ids:
        session.add(PreparationActif(preparation_id=prep.id, asset_id=aid, role="ancien", destination="rendu"))
    session.flush()
    return prep


def verifier_situation_preparation(
    session: Session,
    prep: PreparationMouvement,
    *,
    now: datetime | None = None,
) -> tuple[User, list[Asset], list[Asset], dict[int, tuple[Asset, list[AssignmentAsset]]], list[Besoin], Policy | None]:
    """Verifie sous verrous que la preparation est signable et que la situation n'a pas change."""
    maintenant = now or utcnow()
    if prep.statut != "a_signer":
        raise Refus(409, "Cette préparation a déjà été signée ou annulée")
    if prep.expire_le <= maintenant:
        raise Refus(409, "Cette préparation a expiré")

    user = _verrouiller_user(session, prep.user_id)
    if user is None:
        raise Refus(409, SITUATION_MODIFIEE_MSG)

    nouveaux_ids = list(prep.nouveaux_ids_json or [])
    anciens_ids = [int(item["asset_id"]) for item in (prep.anciens_json or [])]
    tous_ids = sorted(set(nouveaux_ids) | set(anciens_ids))
    locked_assets = _verrouiller_assets(session, tous_ids)
    if len(locked_assets) != len(tous_ids):
        raise Refus(409, SITUATION_MODIFIEE_MSG)

    nouveaux = [locked_assets[aid] for aid in nouveaux_ids]
    anciens = [locked_assets[aid] for aid in anciens_ids]
    detenus = _detenus_map(session, user.id)

    besoin_ids = list(prep.besoin_ids_json or [])
    locked_besoins = _verrouiller_besoins(session, besoin_ids)
    if len(locked_besoins) != len(set(besoin_ids)):
        raise Refus(409, SITUATION_MODIFIEE_MSG)
    besoins = [locked_besoins[bid] for bid in besoin_ids]

    policy = session.get(Policy, prep.policy_id) if prep.policy_id is not None else None
    empreinte_actuelle = _empreinte_situation(user, nouveaux, anciens, set(detenus), besoins, policy)
    if empreinte_actuelle != prep.empreinte_etat:
        raise Refus(409, SITUATION_MODIFIEE_MSG)
    return user, nouveaux, anciens, detenus, besoins, policy


def annuler_preparation(session: Session, scope: Scope, prep_id: int, *, acteur: str) -> PreparationMouvement:
    prep = session.exec(
        select(PreparationMouvement)
        .where(PreparationMouvement.id == prep_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    user = session.get(User, prep.user_id) if prep else None
    if prep is None or user is None or not scope.allows(user.entite_id):
        raise Refus(404, "Préparation introuvable")
    if prep.statut in ("signee", "annulee"):
        raise Refus(409, "Cette préparation est déjà close")
    prep.statut = "annulee"
    prep.traite_le = utcnow()
    prep.traite_par = acteur
    session.add(prep)
    session.flush()
    return prep


def expirer_et_purger(session: Session, maintenant: datetime | None = None) -> dict[str, int]:
    """Expire les preparations echues et purge les preparations expirees/annulees au-dela de la conservation technique."""
    now = maintenant or utcnow()
    expirees = 0
    for prep in session.exec(
        select(PreparationMouvement)
        .where(PreparationMouvement.statut == "a_signer", PreparationMouvement.expire_le <= now)
        .with_for_update(skip_locked=True)
    ).all():
        prep.statut = "expiree"
        prep.traite_le = now
        session.add(prep)
        expirees += 1
    session.flush()

    conservation = timedelta(hours=durees_jetons_assistant.conservation_technique_heures(session))
    limite = now - conservation
    supprimees = 0
    for prep in session.exec(
        select(PreparationMouvement).where(
            PreparationMouvement.statut.in_(("expiree", "annulee")),
            PreparationMouvement.expire_le <= limite,
        )
    ).all():
        if prep.traite_le and prep.traite_le > limite:
            continue
        for pa in session.exec(
            select(PreparationActif).where(PreparationActif.preparation_id == prep.id)
        ).all():
            session.delete(pa)
        for lien in session.exec(
            select(ExternalLink).where(
                ExternalLink.objet == "preparation_mouvement",
                ExternalLink.kikan_id == prep.id,
            )
        ).all():
            session.delete(lien)
        session.delete(prep)
        supprimees += 1
    session.flush()
    return {"expirees": expirees, "supprimees": supprimees}


def supprimer_preparations_salarie(session: Session, user_id: int) -> int:
    """Effacement RGPD en cascade de toutes les preparations d'un salarie."""
    preps = session.exec(select(PreparationMouvement).where(PreparationMouvement.user_id == user_id)).all()
    for prep in preps:
        for pa in session.exec(
            select(PreparationActif).where(PreparationActif.preparation_id == prep.id)
        ).all():
            session.delete(pa)
        for lien in session.exec(
            select(ExternalLink).where(
                ExternalLink.objet == "preparation_mouvement",
                ExternalLink.kikan_id == prep.id,
            )
        ).all():
            session.delete(lien)
        session.delete(prep)
    session.flush()
    return len(preps)


def sous_requete_badge(asset_id_col, now: datetime | None = None):
    """Sous-requete scalaire du type de preparation active sur un actif (sans nom de salarie, en 1 requete SQL)."""
    maintenant = now or utcnow()
    return (
        select(PreparationMouvement.type)
        .join(PreparationActif, PreparationActif.preparation_id == PreparationMouvement.id)
        .where(
            PreparationActif.asset_id == asset_id_col,
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > maintenant,
        )
        .limit(1)
        .scalar_subquery()
    )


def badges_actifs(session: Session, asset_ids: list[int], *, voir_salarie: bool) -> dict[int, dict]:
    """Retourne les preparations actives par asset_id (nom du salarie masque hors role informatique)."""
    if not asset_ids:
        return {}
    now = utcnow()
    rows = session.exec(
        select(PreparationActif, PreparationMouvement, User)
        .join(PreparationMouvement, PreparationMouvement.id == PreparationActif.preparation_id)
        .join(User, User.id == PreparationMouvement.user_id)
        .where(
            PreparationActif.asset_id.in_(asset_ids),
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > now,
        )
    ).all()
    out: dict[int, dict] = {}
    for pa, prep, user in rows:
        info: dict = {"type": prep.type, "role": pa.role}
        if voir_salarie:
            info["preparation_id"] = prep.id
            info["salarie"] = f"{user.prenom} {user.nom}".strip()
        out[pa.asset_id] = info
    return out
